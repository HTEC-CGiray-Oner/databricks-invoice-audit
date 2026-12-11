"""The Genie design: asks the Genie Agent (genie_space_id.txt) about each class a pinned judge run left unexplained,
in Agent mode (POST /api/2.0/genie/agents/{id}/responses, server-sent events), one new conversation per class and
one message each. Records into agent_verdicts (design genie) and proposals like run.py, with the same checks.

  python genie.py <judge_run_id> [--limit N] [--class-id ID] [--proposals yes|no] [--mode STANDARD|FLASH]
                  [--second-opinion]
Also run by logistics_agents_job (design=genie, through run.py), e.g. when the review app asks for a second opinion
on one class: run ids AGENT-GENIE-2ND-..., so they never mix with a measured run.

Genie gives no token counts and no retry turn: an answer that fails the checks is recorded INVALID with its problems.
tool_log holds the SQL queries' titles (not their results).
"""
import argparse
import hashlib  # noqa: F401  (proposal ids come from run.proposal_params)
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

import requests

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
sys.path.insert(0, HERE)
from data import Sql, catalogue, leftover_classes, workspace  # noqa: E402
from run import DDL, INSERT, PROPOSE, proposal_params  # noqa: E402
from verdict import Reference, problems  # noqa: E402

#: The trusted functions (genie_functions.sql); tool_log notes which ones each SQL call used.
TRUSTED = ("class_lines", "container_story", "invoice_lines", "carrier_terms", "kb_search", "value_map_search",
           "related_classes")

QUESTION = """Class {class_id} ({class_label}): {finding_count} lines. The judge (run {judge_run_id}) left it unexplained; it said: {judge}.
Research this class and give one verdict for it, ending with the verdict as one JSON object on its own line."""


def ask(w, space, text, mode):
    url = f"{w.config.host.rstrip('/')}/api/2.0/genie/agents/{space}/responses"
    body = {"input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}],
            "execution_mode": mode}
    for attempt in range(6):
        with requests.post(url, json=body, headers={**w.config.authenticate(), "Accept": "text/event-stream"},
                           stream=True, timeout=(30, 1900)) as r:
            if r.status_code == 429:
                time.sleep(min(300, 30 * 2 ** attempt))
                continue
            if r.status_code != 200:
                return None, f"{r.status_code} {r.text[:300]}"
            final, error = None, None
            for line in r.iter_lines(decode_unicode=True):
                if not line or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                ev = json.loads(payload)
                if ev.get("type") == "response.completed":
                    final = ev.get("response") or {}
                elif ev.get("type") in ("response.failed", "response.incomplete"):
                    final, error = ev.get("response") or {}, json.dumps((ev.get("response") or {}).get("error") or ev)[:500]
            return final, error
    return None, "rate limited six times"


def parse(response):
    """The answer text, the SQL calls, and the last JSON object in the text."""
    text, calls = [], []
    for item in (response or {}).get("output") or []:
        if item.get("type") == "function_call":
            args = json.loads(item.get("arguments") or "{}")
            q = args.get("sql") or args.get("query") or ""
            calls.append({"tool": "sql", "title": args.get("title"), "sql_chars": len(q),
                          "functions": [f for f in TRUSTED if re.search(rf"\b{f}\s*\(", q)]})
        elif item.get("type") == "message":
            text += [c.get("text", "") for c in item.get("content") or [] if c.get("text")]
    full = "\n\n".join(text)
    answer, dec = None, json.JSONDecoder()
    for i in reversed([m.start() for m in re.finditer(r"\{", full)]):  # the last object with a verdict, fenced,
        try:                                                              # one-line or spread over several lines
            obj, _ = dec.raw_decode(full, i)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "verdict" in obj:
            answer = obj
            break
    return full, calls, answer


def run(judge_run_id, limit=0, class_id=None, proposals="yes", mode="STANDARD", second_opinion=False):
    w = workspace()
    sql = Sql(w)
    space = open(os.path.join(HERE, "genie_space_id.txt")).read().strip()
    run_id = f"AGENT-GENIE-{'2ND-' if second_opinion else ''}{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
    classes = leftover_classes(sql, judge_run_id)
    if class_id:
        classes = [c for c in classes if c["class_id"] == class_id]
    if limit:
        classes = classes[:limit]
    if not classes:
        raise SystemExit(f"no class to ask about (class_id {class_id!r} is not left open by {judge_run_id})")
    cat = catalogue(sql)
    kb = sql.rows("SELECT entry_key, status FROM {S}.knowledge_base")
    types = [r["standard_value"] for r in sql.rows(
        "SELECT DISTINCT standard_value FROM {S}.value_map WHERE map_type = 'CONTAINER_TYPE'")]
    ref = Reference(kb, [c["item"] for c in cat], types)
    sql.rows(DDL)
    print(f"{run_id}: {len(classes)} classes from {judge_run_id}, Genie Agent {space}, {mode}")
    t_all, verdicts = time.monotonic(), []
    for cls in classes:  # one at a time: Genie's own concurrency limits, and one conversation per class
        started, t0 = datetime.now(timezone.utc), time.monotonic()
        judge = "; ".join(f"{j['judge_kind']} {j['verdict']}" + (f" {j['choice']}" if j.get("choice") else "")
                          + (f" at {j['confidence']}" if j.get("confidence") is not None else "") for j in cls["judge"])
        question = QUESTION.format(class_id=cls["class_id"], class_label=cls["class_label"], judge_run_id=judge_run_id,
                                   finding_count=cls["finding_count"], judge=judge)
        response, error = ask(w, space, question, mode)
        text, calls, answer = parse(response)
        found = problems(answer, ref) if answer is not None else []
        verdict = ("FAILED" if answer is None else "INVALID" if found else answer["verdict"])
        sql.rows(INSERT, run_id=run_id, design="genie", judge_run_id=judge_run_id, class_id=cls["class_id"],
                 class_label=cls["class_label"], verdict=verdict,
                 answer=json.dumps(answer, ensure_ascii=False) if answer else None,
                 problems=json.dumps(found) if found else None,
                 error=error or (None if answer else f"no JSON verdict in the answer: {text[-300:]}"),
                 tool_calls=len(calls), tool_log=json.dumps(calls, ensure_ascii=False), model_calls=None,
                 input_tokens=None, output_tokens=None, seconds=round(time.monotonic() - t0, 1),
                 model=f"genie-agent-mode-{mode.lower()}", started_at=started.isoformat())
        if verdict in ("VALUE_MAP_PROPOSAL", "KB_PROPOSAL") and proposals == "yes":
            sql.rows(PROPOSE, **proposal_params("genie", run_id, cls, answer))
        verdicts.append(verdict)
        print(f"  {verdict:18} {len(calls):2} queries {time.monotonic() - t0:5.0f}s  {cls['class_label']}", flush=True)
    print(f"{run_id} done in {time.monotonic() - t_all:.0f}s: "
          + ", ".join(f"{v} {verdicts.count(v)}" for v in sorted(set(verdicts))))
    return run_id


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("judge_run_id")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--class-id", help="only this class (a smoke test or a second opinion)")
    ap.add_argument("--proposals", choices=["yes", "no"], default="yes")
    ap.add_argument("--mode", choices=["STANDARD", "FLASH"], default="STANDARD")
    ap.add_argument("--second-opinion", action="store_true", help="run id AGENT-GENIE-2ND-...")
    a = ap.parse_args()
    run(a.judge_run_id, a.limit, a.class_id, a.proposals, a.mode, a.second_opinion)


if __name__ == "__main__":
    main()
