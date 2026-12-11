"""Runs one agent design over the classes a pinned judge run left unexplained, and records what it said.

  python run.py <design> <judge_run_id> [--max-tool-calls 12] [--concurrency 4] [--limit N] [--proposals yes|no]
                  [--endpoint databricks-claude-sonnet-5-5]

design: native or langchain (the Genie design runs from src/agents/genie.py). One design per run: the designs are
measured one at a time, never side by side.

Writes:
  agent_verdicts  one row per class: the verdict and payload, its problems if it failed the checks, the tool calls
                  (name, arguments, seconds), model calls and tokens, seconds
  proposals       a VALUE_MAP_PROPOSAL or KB_PROPOSAL that passed the checks, status PROPOSED, for a person
                  (src/review); not with --proposals no (a smoke test)
"""

import argparse
import hashlib
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import requests

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
sys.path.insert(0, HERE)

import designs  # noqa: E402
from data import IN_JOB, Sql, catalogue, class_context, leftover_classes, workspace  # noqa: E402
from tools import ClassTools  # noqa: E402
from verdict import Reference, problems  # noqa: E402

ENDPOINT = "databricks-claude-sonnet-5-5"
EMBEDDING = "databricks-gte-large-en"

DDL = """
CREATE TABLE IF NOT EXISTS {S}.agent_verdicts (
  run_id STRING, design STRING, judge_run_id STRING, class_id STRING, class_label STRING,
  verdict STRING COMMENT 'KB_MATCH, VALUE_MAP_PROPOSAL, KB_PROPOSAL, UNEXPLAINED; INVALID if it failed the checks; FAILED if none came',
  answer STRING COMMENT 'the answer as JSON: verdict, payload, confidence, rationale, lines_examined',
  problems STRING, error STRING, tool_calls INT, tool_log STRING, model_calls INT, input_tokens BIGINT,
  output_tokens BIGINT, seconds DOUBLE, model STRING, started_at TIMESTAMP
) COMMENT 'What each agent design said about each class the judge left unexplained.'"""

INSERT = """
INSERT INTO {S}.agent_verdicts VALUES (:run_id, :design, :judge_run_id, :class_id, :class_label, :verdict, :answer,
  :problems, :error, CAST(:tool_calls AS INT), :tool_log, CAST(:model_calls AS INT), CAST(:input_tokens AS BIGINT),
  CAST(:output_tokens AS BIGINT), CAST(:seconds AS DOUBLE), :model, CAST(:started_at AS TIMESTAMP))"""

PROPOSE = """
MERGE INTO {S}.proposals t
USING (SELECT :proposal_id AS proposal_id, current_timestamp() AS proposed_at, :proposed_by AS proposed_by,
              :source_run_id AS source_run_id, :class_id AS class_id, :class_label AS class_label, :kind AS kind,
              :map_type AS map_type, :carrier_id AS carrier_id, :carrier_value AS carrier_value,
              :standard_value AS standard_value, :title AS title, :explanation AS explanation,
              :scope_carrier AS scope_carrier, :scope_item AS scope_item,
              :scope_field_or_category AS scope_field_or_category, :action AS action, :rationale AS rationale,
              CAST(NULL AS DOUBLE) AS confidence, 'PROPOSED' AS status, CAST(NULL AS STRING) AS reviewed_by,
              CAST(NULL AS TIMESTAMP) AS reviewed_at, CAST(NULL AS STRING) AS review_note,
              :source_location AS source_location, :source_role AS source_role,
              :source_supplied AS source_supplied, CAST(NULL AS STRING) AS source_adapter,
              CAST(NULL AS STRING) AS source_select, CAST(NULL AS STRING) AS source_problems) n
ON t.proposal_id = n.proposal_id
WHEN NOT MATCHED THEN INSERT *"""


def proposal_params(design, run_id, cls, answer):
    """The proposals row of a VALUE_MAP_PROPOSAL or KB_PROPOSAL; the id hashes its content as 01_proposals.sql does,
    so the same mapping proposed by the judge and an agent is one proposal."""
    p = answer["payload"]
    base = {k: None for k in ("map_type", "carrier_id", "carrier_value", "standard_value", "title", "explanation",
                              "scope_carrier", "scope_item", "scope_field_or_category", "action",
                              "source_location", "source_role", "source_supplied")}
    if answer["verdict"] == "VALUE_MAP_PROPOSAL":
        base.update(kind="VALUE_MAP", map_type=p["map_type"], carrier_id=cls["evidence"].get("carrier_id"),
                    carrier_value=p["carrier_value"], standard_value=p["standard_value"])
        content = ["VALUE_MAP", base["map_type"], base["carrier_id"], base["carrier_value"], base["standard_value"]]
    else:
        base.update(kind="KB_ENTRY", carrier_id=p.get("scope_carrier"), title=p["title"],
                    explanation=p["explanation"], scope_carrier=p.get("scope_carrier"),
                    scope_item=p.get("scope_item"), scope_field_or_category=p.get("scope_field_or_category"),
                    action=p["action"])
        content = ["KB_ENTRY", design, base["scope_carrier"], base["scope_item"], base["scope_field_or_category"],
                   base["title"]]
    pid = "P-" + hashlib.sha256("|".join(x for x in content if x).encode()).hexdigest()[:10]
    return {**base, "proposal_id": pid, "proposed_by": design.upper(), "source_run_id": run_id,
            "class_id": cls["class_id"], "class_label": cls["class_label"], "rationale": answer.get("rationale")}


def source_params(design, run_id, cls, answer):
    """One SOURCE proposal per outside table the answer cites (Pages are evidence, not proposed). The id hashes the
    table and role only, so a table cited by several classes or runs is one proposal (DESIGN.md 7)."""
    out = []
    for x in answer.get("sources") or []:
        if x.get("role") == "DOCUMENT":
            continue
        loc = x["location"].strip().strip("`").lower()
        pid = "P-" + hashlib.sha256(f"SOURCE|{loc}|{x['role']}".encode()).hexdigest()[:10]
        base = {k: None for k in ("map_type", "carrier_id", "carrier_value", "standard_value", "title",
                                  "explanation", "scope_carrier", "scope_item", "scope_field_or_category", "action")}
        out.append({**base, "proposal_id": pid, "proposed_by": design.upper(), "source_run_id": run_id,
                    "class_id": cls["class_id"], "class_label": cls["class_label"], "kind": "SOURCE",
                    "rationale": answer.get("rationale"), "source_location": loc, "source_role": x["role"],
                    "source_supplied": x.get("supplied")})
    return out


GENIE_ONE_NOTE = """

# One more tool: ask_genie_one

`ask_genie_one` asks Genie One, the company's data assistant, a question in plain words. Unlike your other tools it can
reach data and documents outside the audit's own tables: other teams' and companies' tables and documents filed in
the domain. It is slow and spends one call like any other tool.

Use it for missing data, not for permission. When the audit's own data lacks something the class needs (a bill of
lading or container that is not in the bookings, a container event that is missing, billed values the contract and
the knowledge base cannot account for), ask it once before you answer UNEXPLAINED, with a concrete question that
names the carrier, containers, bills of lading or invoice and says what is missing. Do not ask it whether a charge is
allowed: a charge with no contract term and no approved entry is a finding in itself, whatever is or is not on file
elsewhere. Do not use it for what your other tools can answer.

Its answer is evidence, not a verdict. Check it against what you saw; when it supplies the missing data and the
data explains every line, base the verdict on it like any other evidence, and cite in `rationale` what it found and
where. Then list each table or Page it came from in `sources` (ask Genie One for the table's full name
catalog.schema.table if its answer does not give it): role CONTAINER_EVENTS for container milestones,
OTHER_BOOKINGS for another company's or team's bookings, DOCUMENT for a Page or file. A person decides whether the
audit uses that table from then on.
"""


def ask_genie_one(w, question: str) -> str:
    """One question to Genie One (a new conversation), its final answer as text."""
    url = f"{w.config.host.rstrip('/')}/api/2.0/data-rooms/tools/onechat/responses"
    body = {"input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": question}]}],
            "enable_viz": False}
    for attempt in range(5):
        with requests.post(url, json=body, headers={**w.config.authenticate(), "Accept": "text/event-stream"},
                           stream=True, timeout=(30, 900)) as r:
            if r.status_code == 429:
                time.sleep(min(240, 30 * 2 ** attempt))
                continue
            r.raise_for_status()
            for line in r.iter_lines(decode_unicode=True):
                if not line or not line.startswith("data:") or line[5:].strip() == "[DONE]":
                    continue
                ev = json.loads(line[5:])
                if ev.get("type") in ("response.done", "response.completed", "response.failed"):
                    out = [o for o in (ev.get("response") or {}).get("output") or [] if o.get("type") == "message"]
                    final = [o for o in out if (o.get("metadata") or {}).get("ui_type") == "FINAL_RESPONSE"] or out
                    text = "\n\n".join(c.get("text", "") for o in final for c in o.get("content") or [])
                    return text or f"Genie One gave no answer (status {(ev.get('response') or {}).get('status')})."
            return "Genie One's answer stream ended without a final response."
    return "Genie One is rate limited; no answer."


def task_value(run_id):
    """In a job: the run id for the next task (the research step reads {{tasks.agent.values.run_id}})."""
    if not IN_JOB or not run_id:
        return
    try:
        from databricks.sdk.runtime import dbutils
        dbutils.jobs.taskValues.set(key="run_id", value=run_id)
    except Exception as error:  # noqa: BLE001 - a missing value only skips the research step
        print(f"could not set the task value: {error}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("design", choices=["native", "langchain", "genie"])
    ap.add_argument("judge_run_id")
    ap.add_argument("--max-tool-calls", type=int, default=12)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="only the N largest classes (a smoke test)")
    ap.add_argument("--proposals", choices=["yes", "no"], default="yes")
    ap.add_argument("--genie-one", choices=["yes", "no"], default="no",
                    help="native/langchain: an eighth tool, ask_genie_one (the hybrid design)")
    ap.add_argument("--endpoint", default=ENDPOINT, help="native/langchain: the chat model endpoint")
    ap.add_argument("--class-id", default="", help="only this class (empty: every class left open)")
    ap.add_argument("--second-opinion", choices=["yes", "no"], default="no",
                    help="genie only: run id AGENT-GENIE-2ND-..., asked from the review app")
    ap.add_argument("--after-run", default="",
                    help="research: only the classes this agent run answered UNEXPLAINED, with ask_genie_one")
    ap.add_argument("--research", choices=["yes", "no"], default="yes",
                    help="with --after-run: no = skip (the job's research task, switched off)")
    a = ap.parse_args()
    if a.after_run and a.research == "no":
        print("research switched off; nothing to do")
        return
    if a.design == "genie":  # the Genie Agent, over its API (genie.py)
        import genie
        task_value(genie.run(a.judge_run_id, a.limit, a.class_id or None, a.proposals,
                             second_opinion=a.second_opinion == "yes"))
        return

    w = workspace()
    sql = Sql(w)
    research = bool(a.after_run)
    hybrid = a.genie_one == "yes" or research
    design = a.design + ("+genie_one" if hybrid else "")
    run_id = (f"AGENT-{a.design.upper()}{'-RS' if research else '-G1' if hybrid else ''}"
              f"-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}")
    system = open(os.path.join(HERE, "prompt.md"), encoding="utf-8").read()
    if hybrid:
        system += GENIE_ONE_NOTE
    classes = leftover_classes(sql, a.judge_run_id)
    if research:  # the background step (DESIGN.md 8): only what the first pass could not explain
        first = sql.rows("SELECT class_id, design, verdict FROM {S}.agent_verdicts WHERE run_id = :r", r=a.after_run)
        if not first or any(r["design"] != a.design for r in first):
            print(f"research skipped: {a.after_run} is not a {a.design} run")
            return
        open_ids = {r["class_id"] for r in first if r["verdict"] == "UNEXPLAINED"}
        classes = [c for c in classes if c["class_id"] in open_ids]
        if not classes:
            print(f"research: {a.after_run} left nothing UNEXPLAINED")
            return
    if a.class_id:
        classes = [c for c in classes if c["class_id"] == a.class_id]
    if a.limit:
        classes = classes[:a.limit]
    cat = catalogue(sql)
    kb = sql.rows("SELECT k.*, to_json(r.vector) AS vector FROM {S}.knowledge_base k "
                  "JOIN {S}.reference_vectors r ON r.source = 'KB' AND r.ref_key = k.entry_key")
    for e in kb:
        e["vector"] = json.loads(e["vector"])
    types = [r["standard_value"] for r in sql.rows(
        "SELECT DISTINCT standard_value FROM {S}.value_map WHERE map_type = 'CONTAINER_TYPE'")]
    ref = Reference(kb, [c["item"] for c in cat], types)

    def embed(text):
        return w.serving_endpoints.query(name=EMBEDDING, input=[text]).data[0].embedding

    if a.design == "native":
        client = w.serving_endpoints.get_open_ai_client()
    else:
        token = w.config.authenticate()["Authorization"].split(" ", 1)[1]
        model = designs.langchain_model(a.endpoint, f"{w.config.host.rstrip('/')}/serving-endpoints", token)

    print(f"{run_id}: {len(classes)} classes from {a.judge_run_id}, budget {a.max_tool_calls} calls each, {a.endpoint}"
          + (", with ask_genie_one" if hybrid else ""))
    sql.rows(DDL)

    def one(cls):
        started, t0 = datetime.now(timezone.utc), time.monotonic()
        tools = ClassTools(sql, cls, a.judge_run_id, a.max_tool_calls, embed, kb,
                           genie_one=(lambda q: ask_genie_one(w, q)) if hybrid else None)
        context = class_context(cls, cat)
        nudged = []

        def check(answer):
            found = problems(answer, ref)
            # hybrid: the "ask Genie One once before UNEXPLAINED" rule, enforced once; a second UNEXPLAINED stands
            if (hybrid and not nudged and isinstance(answer, dict) and answer.get("verdict") == "UNEXPLAINED"
                    and tools.remaining > 0 and not any(c["tool"] == "ask_genie_one" for c in tools.log)):
                nudged.append(True)
                found = [*found, "UNEXPLAINED without asking ask_genie_one: ask it once, with a concrete question about "
                                 "what the audit's own data is missing, then answer again."]
            return found
        try:
            if a.design == "native":
                out = designs.native(client, a.endpoint, system, context, tools, check)
            else:
                out = designs.langchain(model, system, context, tools, check)
        except Exception as error:  # one class's failure is recorded, the run goes on
            out = designs.Outcome(error=f"{type(error).__name__}: {str(error)[:300]}")
        verdict = ("FAILED" if out.answer is None else "INVALID" if out.problems else out.answer["verdict"])
        sql.rows(INSERT, run_id=run_id, design=design, judge_run_id=a.judge_run_id, class_id=cls["class_id"],
                 class_label=cls["class_label"], verdict=verdict,
                 answer=json.dumps(out.answer, ensure_ascii=False) if out.answer else None,
                 problems=json.dumps(out.problems) if out.problems else None, error=out.error,
                 tool_calls=len(tools.log), tool_log=json.dumps(tools.log, ensure_ascii=False),
                 model_calls=out.model_calls, input_tokens=out.input_tokens, output_tokens=out.output_tokens,
                 seconds=round(time.monotonic() - t0, 1), model=a.endpoint, started_at=started.isoformat())
        if verdict in ("VALUE_MAP_PROPOSAL", "KB_PROPOSAL") and a.proposals == "yes":
            sql.rows(PROPOSE, **proposal_params(design, run_id, cls, out.answer))
        if verdict in ("KB_MATCH", "VALUE_MAP_PROPOSAL", "KB_PROPOSAL", "UNEXPLAINED") and a.proposals == "yes":
            for params in source_params(design, run_id, cls, out.answer):
                sql.rows(PROPOSE, **params)
        print(f"  {verdict:18} {len(tools.log):2} tools {out.model_calls:2} calls "
              f"{time.monotonic() - t0:5.0f}s  {cls['class_label']}", flush=True)
        return verdict

    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=a.concurrency) as pool:
        verdicts = list(pool.map(one, classes))
    task_value(run_id)
    print(f"{run_id} done in {time.monotonic() - t0:.0f}s: "
          + ", ".join(f"{v} {verdicts.count(v)}" for v in sorted(set(verdicts))))


if __name__ == "__main__":
    main()
