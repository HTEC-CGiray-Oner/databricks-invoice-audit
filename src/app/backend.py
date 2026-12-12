"""Data access for the review app: reads and writes over the SQL warehouse as the signed-in reviewer.

Every statement runs with the reviewer's own token (on-behalf-of user, scope `sql`), so Unity Catalog checks the
reviewer's privileges and current_user() in the tables is the person who decided. Starting the audit job is the one
call made as the app's service principal (it holds CAN_MANAGE_RUN on that job only).
Locally (no forwarded token) both fall back to the CLI profile.
"""
import os
import time
from datetime import datetime, timezone
from typing import Any, Optional

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementParameterListItem

SCHEMA = os.getenv("LOGISTICS_SCHEMA", "poc_workspace.sbx_cihan_giray_oner_logistics")
WAREHOUSE = os.getenv("DATABRICKS_WAREHOUSE_ID", "75c91e4a5d3122e2")
AUDIT_JOB_ID = os.getenv("AUDIT_JOB_ID")
AGENTS_JOB_ID = os.getenv("AGENTS_JOB_ID")
SECOND = "AGENT-GENIE-2ND-%"  # run ids of second opinions asked from this app
RESEARCH = "AGENT-NATIVE-RS-%"  # run ids of the background research step (Genie One, DESIGN.md 8)
DEPLOYED = bool(os.getenv("DATABRICKS_APP_NAME"))
LOCAL_PROFILE = os.getenv("DATABRICKS_CONFIG_PROFILE", "westeurope-poc")
SETTLED = ("KB_MATCH", "VALUE_MAP_PROPOSAL")  # a judge verdict that settles a class (src/agents/data.py)


def user_client(token: Optional[str]) -> WorkspaceClient:
    if token:
        return WorkspaceClient(host=os.environ["DATABRICKS_HOST"], token=token, auth_type="pat")
    return WorkspaceClient(profile=LOCAL_PROFILE)


def app_client() -> WorkspaceClient:
    return WorkspaceClient() if DEPLOYED else WorkspaceClient(profile=LOCAL_PROFILE)


class Db:
    def __init__(self, w: WorkspaceClient):
        self.w = w

    def run(self, statement: str, **params: Optional[str]):
        r = self.w.statement_execution.execute_statement(
            warehouse_id=WAREHOUSE, statement=statement.replace("{S}", SCHEMA), wait_timeout="50s",
            parameters=[StatementParameterListItem(name=k, value=None if v is None else str(v))
                        for k, v in params.items()] or None)
        while r.status.state.value in ("PENDING", "RUNNING"):
            time.sleep(1)
            r = self.w.statement_execution.get_statement(r.statement_id)
        if r.status.state.value != "SUCCEEDED":
            raise RuntimeError(r.status.error.message if r.status.error else r.status.state.value)
        return r

    def rows(self, statement: str, **params: Optional[str]) -> list[dict[str, Any]]:
        r = self.run(statement, **params)
        cols = [c.name for c in r.manifest.schema.columns] if r.manifest and r.manifest.schema else []
        return [dict(zip(cols, row)) for row in (r.result.data_array or [])] if r.result else []

    def affected(self, statement: str, **params: Optional[str]) -> int:
        """Rows changed by an UPDATE / INSERT (its result's first column)."""
        rows = self.rows(statement, **params)
        return int(next(iter(rows[0].values()))) if rows else 0

    # ---- reads -------------------------------------------------------------------------------------------------
    def runs(self):
        return self.rows("""
            SELECT design, run_id, judge_run_id, count(*) AS classes, min(started_at) AS started,
                   count_if(verdict IN ('INVALID', 'FAILED')) AS failed
            FROM {S}.agent_verdicts GROUP BY design, run_id, judge_run_id ORDER BY started DESC""")

    def classes(self, judge_run: str, agent_run: str):
        return self.rows(f"""
            WITH j AS (
              SELECT class_id,
                     max_by(named_struct('verdict', verdict, 'choice', choice, 'confidence', confidence,
                                         'rationale', rationale),
                            CASE WHEN verdict IN {SETTLED} THEN 1 ELSE 0 END) AS jv
              FROM {{S}}.judge_verdicts WHERE run_id = :judge GROUP BY class_id),
            a AS (SELECT class_id, verdict, answer FROM {{S}}.agent_verdicts WHERE run_id = :agent),
            g AS (SELECT class_id, max_by(struct(run_id, verdict, answer), started_at) AS second
                  FROM {{S}}.agent_verdicts WHERE judge_run_id = :judge AND run_id LIKE :second GROUP BY class_id),
            r AS (SELECT class_id, max_by(struct(verdict, answer), started_at) AS rs
                  FROM {{S}}.agent_verdicts
                  WHERE judge_run_id = :judge AND run_id LIKE :research
                    AND started_at >= (SELECT min(started_at) FROM {{S}}.agent_verdicts WHERE run_id = :agent)
                  GROUP BY class_id),
            p AS (SELECT class_id, array_join(collect_list(concat(status, ' ', proposal_id)), ', ') AS proposals
                  FROM {{S}}.proposals
                  WHERE proposed_by = 'JUDGE' OR source_run_id = :agent
                     OR source_run_id IN (SELECT run_id FROM {{S}}.agent_verdicts
                                          WHERE judge_run_id = :judge
                                            AND (run_id LIKE :second OR run_id LIKE :research))
                  GROUP BY class_id)
            SELECT e.class_id, e.class_label, e.carrier_id, e.finding_count, e.amount_at_stake,
                   CASE WHEN j.jv.verdict IN {SETTLED} THEN 'judge' ELSE 'agent' END AS decided_by,
                   j.jv.verdict AS judge_verdict, j.jv.choice AS judge_choice, j.jv.confidence AS judge_confidence,
                   j.jv.rationale AS judge_rationale, a.verdict AS agent_verdict, a.answer AS agent_answer,
                   g.second.verdict AS second_verdict, g.second.answer AS second_answer,
                   r.rs.verdict AS research_verdict, r.rs.answer AS research_answer, p.proposals
            FROM {{S}}.class_evidence e JOIN j USING (class_id) LEFT JOIN a USING (class_id)
            LEFT JOIN g USING (class_id) LEFT JOIN r USING (class_id) LEFT JOIN p USING (class_id)
            ORDER BY decided_by DESC, e.finding_count DESC, e.class_label""",
            judge=judge_run, agent=agent_run, second=SECOND, research=RESEARCH)

    def lines(self, class_id: str):
        return self.rows("""
            SELECT invoice_no, line_seq, bl_number, container_no, item, wording, expected_value, billed_value,
                   expected_amount, billed_amount, amount_at_stake
            FROM {S}.gold_differences WHERE class_id = :c ORDER BY invoice_no, line_seq LIMIT 50""", c=class_id)

    def open_proposals(self, judge_run: str, agent_run: str):
        return self.rows("""
            SELECT p.*, e.finding_count, e.amount_at_stake
            FROM {S}.proposals p LEFT JOIN {S}.class_evidence e USING (class_id)
            WHERE p.status = 'PROPOSED'
              AND p.class_id IN (SELECT class_id FROM {S}.judge_verdicts WHERE run_id = :judge)
              -- the judge's proposals by class (a proposal keeps the run that first made it), the agent's by run
              AND (p.proposed_by = 'JUDGE' OR p.source_run_id = :agent
                   OR p.source_run_id IN (SELECT run_id FROM {S}.agent_verdicts
                                          WHERE judge_run_id = :judge
                                            AND (run_id LIKE :second OR run_id LIKE :research)))
            ORDER BY e.finding_count DESC NULLS LAST, p.class_id, p.proposal_id""",
            judge=judge_run, agent=agent_run, second=SECOND, research=RESEARCH)

    def decided(self):
        return self.rows("""
            SELECT reviewed_at, reviewed_by, status, proposed_by, kind, class_label,
                   coalesce(title, concat(carrier_value, ' -> ', standard_value)) AS proposal, review_note
            FROM {S}.proposals WHERE status <> 'PROPOSED' ORDER BY reviewed_at DESC LIMIT 100""")

    def knowledge_base(self):
        return self.rows("""
            SELECT entry_key, status, action, title, scope_carrier, scope_item, scope_field_or_category, explanation
            FROM {S}.knowledge_base ORDER BY entry_key""")

    def value_map(self):
        return self.rows("SELECT map_type, carrier_id, carrier_value, standard_value FROM {S}.value_map "
                         "ORDER BY map_type, carrier_id, carrier_value")

    def charge_items(self):
        return [r["item"] for r in self.rows("SELECT item FROM {S}.charge_catalogue ORDER BY item")]

    # ---- the decision (same effect as src/review/02_review_proposal.sql, plus edits) ------------------------------
    def decide(self, p: dict, approve: bool, note: str, edits: dict, supersede: bool) -> str:
        """Records the decision on proposal p, writes it to value_map / knowledge_base, returns what happened.
        edits: the fields as the reviewer left them (the proposal row keeps the agent's original text)."""
        status = "APPROVED" if approve else "REJECTED"
        changed = {k: v for k, v in edits.items() if (v or None) != (p.get(k) or None)}
        note = "; ".join(x for x in [note.strip(), "edited: " + ", ".join(sorted(changed)) if changed else ""] if x)
        if p["kind"] == "SOURCE" and approve and (not p.get("source_select") or p.get("source_problems")):
            return "This source has no checked adapter (run src/review/sources.py adapt); it cannot be approved."
        if not self.affected("""
                UPDATE {S}.proposals SET status = :status, reviewed_by = current_user(),
                       reviewed_at = current_timestamp(), review_note = nullif(:note, '')
                WHERE proposal_id = :pid AND status = 'PROPOSED'""", status=status, note=note, pid=p["proposal_id"]):
            return "Someone else decided on this proposal in the meantime; nothing was written."
        done = f"{p['proposal_id']} {status.lower()}"
        e = {**p, **edits}
        if p["kind"] == "VALUE_MAP" and approve:
            n = self.affected("""
                INSERT INTO {S}.value_map (map_type, carrier_id, carrier_value, standard_value)
                SELECT :map_type, :carrier_id, :carrier_value, :standard_value
                WHERE NOT EXISTS (SELECT 1 FROM {S}.value_map WHERE map_type = :map_type
                                  AND carrier_id = :carrier_id AND carrier_value = :carrier_value)""",
                map_type=e["map_type"], carrier_id=e["carrier_id"], carrier_value=e["carrier_value"],
                standard_value=e["standard_value"])
            done += (f"; value map: {e['carrier_id']} {e['carrier_value']} -> {e['standard_value']}" if n
                     else "; the value map already had this wording")
        elif p["kind"] == "KB_ENTRY":
            n = self.affected("""
                INSERT INTO {S}.knowledge_base
                  (entry_key, title, explanation, status, scope_carrier, scope_item, scope_field_or_category,
                   criterion, action)
                SELECT (SELECT concat('KB-O', lpad(CAST(max(CAST(substr(entry_key, 5) AS INT)) + 1 AS STRING), 2, '0'))
                        FROM {S}.knowledge_base),
                       :title, :explanation, :status, nullif(:sc, ''), nullif(:si, ''), nullif(:sf, ''),
                       '{"kind": "note"}', :action
                WHERE NOT EXISTS (SELECT 1 FROM {S}.knowledge_base WHERE title = :title)""",
                title=e["title"], explanation=e["explanation"], status=status, sc=e.get("scope_carrier"),
                si=e.get("scope_item"), sf=e.get("scope_field_or_category"), action=e["action"])
            key = self.rows("SELECT entry_key FROM {S}.knowledge_base WHERE title = :t", t=e["title"])
            key = key[0]["entry_key"] if key else "?"
            self.run("UPDATE {S}.proposals SET review_note = concat_ws('; ', review_note, :k) WHERE proposal_id = :pid",
                     k=f"knowledge base {key}", pid=p["proposal_id"])
            done += f"; knowledge base {key} ({status})" if n else f"; the knowledge base already had this title ({key})"
        elif p["kind"] == "SOURCE" and approve:
            n = self.affected("""
                INSERT INTO {S}.approved_sources
                SELECT :pid, :loc, :role, :adapter, :sel, :sup, 'APPROVED', current_user(), current_timestamp()
                WHERE NOT EXISTS (SELECT 1 FROM {S}.approved_sources
                                  WHERE location = :loc AND role = :role AND status = 'APPROVED')""",
                pid=p["proposal_id"], loc=p["source_location"], role=p["source_role"], adapter=p["source_adapter"],
                sel=p["source_select"], sup=p.get("source_supplied"))
            done += (f"; source {p['source_location']} approved as {p['source_role']} (used from the next audit run)"
                     if n else "; this source was already approved")
        if approve and supersede and p["kind"] != "SOURCE":
            n = self.affected("""
                UPDATE {S}.proposals SET status = 'SUPERSEDED', reviewed_by = current_user(),
                       reviewed_at = current_timestamp(), review_note = concat('superseded by ', :pid)
                WHERE class_id = :c AND status = 'PROPOSED' AND proposal_id <> :pid AND kind <> 'SOURCE'""",
                pid=p["proposal_id"], c=p["class_id"])
            if n:
                done += f"; {n} other open proposal(s) for this class superseded"
        return done


# ---- the audit job (as the app's service principal) --------------------------------------------------------------
def start_audit() -> int:
    return app_client().jobs.run_now(job_id=int(AUDIT_JOB_ID)).run_id


def ask_second_opinion(judge_run: str, class_id: str) -> int:
    """Genie Agent on one class the agent left open, as a run of logistics_agents_job; its verdict and any proposal
    land in agent_verdicts / proposals like every design's."""
    return app_client().jobs.run_now(job_id=int(AGENTS_JOB_ID), job_parameters={
        "design": "genie", "judge_run_id": judge_run, "class_id": class_id, "second_opinion": "yes",
        "proposals": "yes", "limit": "0"}).run_id


def audit_runs(limit: int = 3):
    out = []
    for r in app_client().jobs.list_runs(job_id=int(AUDIT_JOB_ID), limit=limit):
        s = r.state
        started = datetime.fromtimestamp(r.start_time / 1000, tz=timezone.utc) if r.start_time else None
        out.append({"run_id": str(r.run_id), "started": started, "state": s.life_cycle_state.value if s else None,
                    "result": s.result_state.value if s and s.result_state else None, "url": r.run_page_url})
    return out
