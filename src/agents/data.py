"""The agents' reads, over the SQL warehouse (statement execution with named parameters), and the class context.

Every design reads the same: the classes a pinned judge run left unexplained, each with its class_evidence row
(src/judge/03_class_evidence.sql) and the judge's verdicts. Values are synthetic test data.
"""

import json
import os
import time
from typing import Any, Optional

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.sql import StatementParameterListItem

SCHEMA = "poc_workspace.sbx_cihan_giray_oner_logistics"
# Set LOGISTICS_WAREHOUSE_ID and DATABRICKS_CONFIG_PROFILE to run elsewhere (SETUP.md); the defaults are the original workspace's.
WAREHOUSE = os.environ.get("LOGISTICS_WAREHOUSE_ID", "75c91e4a5d3122e2")
PROFILE = os.environ.get("DATABRICKS_CONFIG_PROFILE", "westeurope-poc")
IN_JOB = bool(os.environ.get("DATABRICKS_RUNTIME_VERSION"))
#: A judge verdict that settles a class; any other leaves it to the agents.
SETTLED = ("KB_MATCH", "VALUE_MAP_PROPOSAL")


def workspace() -> WorkspaceClient:
    return WorkspaceClient() if IN_JOB else WorkspaceClient(profile=PROFILE)


class Sql:
    """Runs one statement on the warehouse and returns its rows as dicts of strings (None for NULL)."""

    def __init__(self, w: WorkspaceClient, warehouse: str = WAREHOUSE):
        self.w, self.warehouse = w, warehouse

    def rows(self, statement: str, **params: Optional[str]) -> list[dict[str, Any]]:
        r = self.w.statement_execution.execute_statement(
            warehouse_id=self.warehouse, statement=statement.replace("{S}", SCHEMA), wait_timeout="50s",
            parameters=[StatementParameterListItem(name=k, value=None if v is None else str(v),
                                                   type="INT" if isinstance(v, int) else None)
                        for k, v in params.items()] or None)
        while r.status.state.value in ("PENDING", "RUNNING"):
            time.sleep(2)
            r = self.w.statement_execution.get_statement(r.statement_id)
        if r.status.state.value != "SUCCEEDED":
            raise RuntimeError(f"{r.status.state.value}: {r.status.error.message if r.status.error else ''}")
        cols = [c.name for c in r.manifest.schema.columns] if r.manifest and r.manifest.schema else []
        return [dict(zip(cols, row)) for row in (r.result.data_array or [])] if r.result else []


def leftover_classes(sql: Sql, judge_run_id: str) -> list[dict[str, Any]]:
    """The classes the judge run left unexplained, largest first: class_evidence as JSON plus the judge's verdicts."""
    rows = sql.rows(f"""
        WITH j AS (
          SELECT class_id,
                 to_json(collect_list(named_struct('judge_kind', judge_kind, 'verdict', verdict, 'choice', choice,
                                                   'confidence', confidence))) AS judge,
                 max(CASE WHEN verdict IN {SETTLED} THEN 1 ELSE 0 END) AS settled
          FROM {{S}}.judge_verdicts WHERE run_id = :run GROUP BY class_id)
        SELECT e.class_id, e.class_label, e.finding_count, to_json(struct(e.*)) AS evidence, j.judge
        FROM {{S}}.class_evidence e JOIN j USING (class_id)
        WHERE j.settled = 0
        ORDER BY e.finding_count DESC, e.class_id""", run=judge_run_id)
    if not rows:
        raise ValueError(f"judge run {judge_run_id} has no unexplained classes (or does not exist)")
    for r in rows:
        r["evidence"], r["judge"] = json.loads(r["evidence"]), json.loads(r["judge"])
    return rows


def catalogue(sql: Sql) -> list[dict[str, Any]]:
    return sql.rows("SELECT item, name, definition FROM {S}.charge_catalogue ORDER BY item")


def class_context(cls: dict[str, Any], catalogue_rows: list[dict[str, Any]]) -> str:
    """The user message: one <class_context> element, each section as JSON."""
    e = cls["evidence"]
    keep = ("class_id", "class_label", "scope_level", "category", "carrier_id", "item", "field_name",
            "expected_value", "billed_value", "wording", "finding_count", "amount_at_stake", "carriers", "items",
            "paired_expected_items", "matched_count")
    kb = [{k: c.get(k) for k in ("ref_key", "title", "explanation", "criterion", "scope_carrier", "scope_item",
                                 "scope_field_or_category")} for c in e.get("kb_candidates") or []]
    codes = [{k: c.get(k) for k in ("ref_key", "name", "definition", "paired")} for c in e.get("code_candidates") or []]
    sections = [("CLASS", {k: e.get(k) for k in keep}), ("JUDGE", cls["judge"]), ("KB CANDIDATES", kb)]
    if codes:
        sections += [("CODE CANDIDATES", codes), ("CODE EVIDENCE", e.get("code_evidence"))]
    sections += [("CATALOGUE", catalogue_rows), ("SAMPLE", e.get("samples") or [])]
    body = "\n".join(f"{name}:\n{json.dumps(value, ensure_ascii=False)}" for name, value in sections)
    return f"<class_context>\n{body}\n</class_context>"
