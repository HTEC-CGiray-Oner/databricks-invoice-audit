"""The Genie One design: asks Genie One (`databricks genie ask`) about each class a pinned judge run left unexplained,
with exactly the text the Genie Agent gets: its instructions (genie_instructions.md) followed by its class question
(genie.QUESTION). One new session per class, one class at a time. Records into agent_verdicts (design genie_one)
with the same checks as genie.py; proposals only with --proposals yes.

  python genie_one.py <judge_run_id> [--class-id ID] [--proposals yes|no] [--profile westeurope-poc]

Genie One keeps a conversation history and recalls it: delete earlier conversations about these classes first.
tool_log holds each tool call's name and the trusted functions its SQL used (not the results).
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from data import Sql, catalogue, leftover_classes, workspace  # noqa: E402
from genie import QUESTION, TRUSTED  # noqa: E402
from run import DDL, INSERT, PROPOSE, proposal_params  # noqa: E402
from verdict import Reference, problems  # noqa: E402


def ask(text, session, profile):
    r = subprocess.run(["databricks", "genie", "ask", "-s", session, "--output", "json", "-p", profile, text],
                       capture_output=True, text=True, encoding="utf-8", timeout=1800)
    try:
        return json.loads(r.stdout), None
    except json.JSONDecodeError:
        return None, (r.stderr or r.stdout)[-500:]


def last_verdict(text):
    """The last JSON object in the text that has a verdict (fenced, one line or spread over several)."""
    dec = json.JSONDecoder()
    for i in reversed([m.start() for m in re.finditer(r"\{", text)]):
        try:
            obj, _ = dec.raw_decode(text, i)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "verdict" in obj:
            return obj
    return None


def run(judge_run_id, class_id=None, proposals="no", profile="westeurope-poc", after_run=None):
    w = workspace()
    sql = Sql(w)
    instructions = open(os.path.join(HERE, "genie_instructions.md"), encoding="utf-8").read().strip()
    run_id = f"AGENT-GENIEONE-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
    classes = leftover_classes(sql, judge_run_id)
    if class_id:
        classes = [c for c in classes if c["class_id"] == class_id]
    if after_run:  # the variant: Genie One decides on what a native run left UNEXPLAINED
        open_ids = {r["class_id"] for r in sql.rows("SELECT class_id FROM {S}.agent_verdicts "
                                                    "WHERE run_id = :r AND verdict = 'UNEXPLAINED'", r=after_run)}
        classes = [c for c in classes if c["class_id"] in open_ids]
        run_id = run_id.replace("AGENT-GENIEONE-", "AGENT-GENIEONE-AFTER-")
    if not classes:
        raise SystemExit(f"no class to ask about (class_id {class_id!r} is not left open by {judge_run_id})")
    cat = catalogue(sql)
    kb = sql.rows("SELECT entry_key, status FROM {S}.knowledge_base")
    types = [r["standard_value"] for r in sql.rows(
        "SELECT DISTINCT standard_value FROM {S}.value_map WHERE map_type = 'CONTAINER_TYPE'")]
    ref = Reference(kb, [c["item"] for c in cat], types)
    sql.rows(DDL)
    print(f"{run_id}: {len(classes)} classes from {judge_run_id}, Genie One", flush=True)
    t_all, verdicts = time.monotonic(), []
    for n, cls in enumerate(classes, 1):
        started, t0 = datetime.now(timezone.utc), time.monotonic()
        judge = "; ".join(f"{j['judge_kind']} {j['verdict']}" + (f" {j['choice']}" if j.get("choice") else "")
                          + (f" at {j['confidence']}" if j.get("confidence") is not None else "") for j in cls["judge"])
        question = QUESTION.format(class_id=cls["class_id"], class_label=cls["class_label"], judge_run_id=judge_run_id,
                                   finding_count=cls["finding_count"], judge=judge)
        response, error = ask(instructions + "\n\n" + question, f"{run_id}-{n:02d}", profile)
        text = (response or {}).get("text") or ""
        calls = [{"tool": t.get("name"), "sql_chars": len(t.get("sql") or ""),
                  "functions": [f for f in TRUSTED if re.search(rf"\b{f}\s*\(", t.get("sql") or "")]}
                 for t in (response or {}).get("tool_calls") or []]
        answer = last_verdict(text)
        found = problems(answer, ref) if answer is not None else []
        verdict = ("FAILED" if answer is None else "INVALID" if found else answer["verdict"])
        sql.rows(INSERT, run_id=run_id, design="genie_one", judge_run_id=judge_run_id, class_id=cls["class_id"],
                 class_label=cls["class_label"], verdict=verdict,
                 answer=json.dumps(answer, ensure_ascii=False) if answer else None,
                 problems=json.dumps(found) if found else None,
                 error=error or (None if answer else f"no JSON verdict in the answer: {text[-300:]}"),
                 tool_calls=len(calls), tool_log=json.dumps(calls, ensure_ascii=False), model_calls=None,
                 input_tokens=None, output_tokens=None, seconds=round(time.monotonic() - t0, 1),
                 model="genie-one", started_at=started.isoformat())
        if verdict in ("VALUE_MAP_PROPOSAL", "KB_PROPOSAL") and proposals == "yes":
            sql.rows(PROPOSE, **proposal_params("genie_one", run_id, cls, answer))
        verdicts.append(verdict)
        print(f"  {verdict:18} {len(calls):2} tools {time.monotonic() - t0:5.0f}s  {cls['class_label']}", flush=True)
    print(f"{run_id} done in {time.monotonic() - t_all:.0f}s: "
          + ", ".join(f"{v} {verdicts.count(v)}" for v in sorted(set(verdicts))))
    return run_id


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("judge_run_id")
    ap.add_argument("--class-id", help="only this class")
    ap.add_argument("--proposals", choices=["yes", "no"], default="no")
    ap.add_argument("--profile", default=os.environ.get("DATABRICKS_CONFIG_PROFILE", "westeurope-poc"))
    ap.add_argument("--after-run", help="only the classes this native run answered UNEXPLAINED (the variant)")
    a = ap.parse_args()
    run(a.judge_run_id, a.class_id, a.proposals, a.profile, a.after_run)


if __name__ == "__main__":
    main()
