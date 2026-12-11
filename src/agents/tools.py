"""The agents' read-only tools, the same for every design. One ClassTools serves one class and counts its calls
against the budget; every result is JSON-ready and carries `calls_left`. The calls are logged (name, arguments,
seconds, rows), the results are not."""

import json
import math
import time
from typing import Any, Callable, Optional

from data import Sql

PAGE = 10
INVOICE_PAGE = 25
KB_HITS = 5

SPECS: list[dict[str, Any]] = [
    {"name": "list_class_lines",
     "description": "The class's lines beyond SAMPLE, 10 per page, each with its invoice, date, section, container, "
                    "values, amounts and the container's dates.",
     "parameters": {"type": "object", "properties": {"offset": {"type": "integer", "description": "0, 10, 20, ..."}},
                    "required": []}},
    {"name": "get_container",
     "description": "One container: its booking, its events, the charges the shipper expects on it (and on its bill "
                    "of lading), and every billed line for it on every invoice.",
     "parameters": {"type": "object", "properties": {"container_no": {"type": "string"}},
                    "required": ["container_no"]}},
    {"name": "invoice_lines",
     "description": "An invoice's billed lines in printed order, with the section each line is printed in; "
                    "optionally one charge item; 25 per page.",
     "parameters": {"type": "object", "properties": {"invoice_no": {"type": "string"},
                                                     "item": {"type": ["string", "null"]},
                                                     "offset": {"type": "integer"}},
                    "required": ["invoice_no"]}},
    {"name": "contract_terms",
     "description": "The approved contract terms of a carrier (rates, free days, tiers, basis, validity periods), "
                    "optionally of one charge item.",
     "parameters": {"type": "object", "properties": {"carrier_id": {"type": "string"},
                                                     "item": {"type": ["string", "null"]}},
                    "required": ["carrier_id"]}},
    {"name": "search_kb",
     "description": "Every knowledge base entry, APPROVED or REJECTED, ranked by meaning against your sentence; the "
                    "5 nearest with their status and scope.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"name": "search_value_map",
     "description": "Value map rows whose carrier wording or standard code contains the text (any case), "
                    "optionally of one carrier.",
     "parameters": {"type": "object", "properties": {"text": {"type": "string"},
                                                     "carrier_id": {"type": ["string", "null"]}},
                    "required": ["text"]}},
    {"name": "related_classes",
     "description": "The other classes of the same carrier or the same charge item, with what the judge said.",
     "parameters": {"type": "object", "properties": {}, "required": []}},
]


#: The hybrid design's eighth tool (run.py --genie-one yes): Genie One reaches beyond the audit's tables.
GENIE_ONE_SPEC: dict[str, Any] = {
    "name": "ask_genie_one",
    "description": "Ask Genie One, the company's data assistant, one question in plain words. It can search data and "
                   "documents outside the audit's own tables (other teams' and companies' tables, documents filed in "
                   "the domain). Slow (about a minute). Its answer is evidence to check, not a verdict.",
    "parameters": {"type": "object", "properties": {"question": {"type": "string"}}, "required": ["question"]}}
GENIE_ONE_CHARS = 6000


class ClassTools:
    def __init__(self, sql: Sql, cls: dict[str, Any], judge_run_id: str, max_tool_calls: int,
                 embed: Callable[[str], list[float]], kb_vectors: list[dict[str, Any]],
                 genie_one: Optional[Callable[[str], str]] = None):
        self.genie_one = genie_one
        self.specs = SPECS + ([GENIE_ONE_SPEC] if genie_one else [])
        self.sql, self.cls, self.judge_run_id = sql, cls, judge_run_id
        self.max_tool_calls = max_tool_calls
        self.remaining = max_tool_calls
        self.embed, self.kb_vectors = embed, kb_vectors
        self.log: list[dict[str, Any]] = []

    # ------------------------------------------------------------------------------------------------ dispatch
    def call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        started = time.monotonic()
        if self.remaining <= 0:
            result: dict[str, Any] = {"status": "BUDGET_EXHAUSTED",
                                      "message": "No calls left: answer with submit_verdict."}
        else:
            fn = getattr(self, f"_{name}", None)
            if fn is None or name not in {s["name"] for s in self.specs}:
                result = {"status": "UNKNOWN_TOOL", "message": f"No tool {name!r}."}
            else:
                self.remaining -= 1
                try:
                    result = {"status": "OK", **fn(**{k: v for k, v in arguments.items() if v is not None})}
                except TypeError as error:
                    result = {"status": "INVALID_ARGUMENT", "message": str(error)}
                except Exception as error:  # a failed read is the model's to handle, not the run's
                    result = {"status": "ERROR", "message": str(error)[:300]}
        result["calls_left"] = max(self.remaining, 0)
        self.log.append({"tool": name, "arguments": arguments, "status": result["status"],
                         "seconds": round(time.monotonic() - started, 2),
                         "rows": sum(len(v) for v in result.values() if isinstance(v, list))})
        return result

    # ------------------------------------------------------------------------------------------------ tools
    def _ask_genie_one(self, question: str) -> dict[str, Any]:
        text = self.genie_one(question)
        return {"answer": text[:GENIE_ONE_CHARS], "truncated": len(text) > GENIE_ONE_CHARS}

    def _list_class_lines(self, offset: int = 0) -> dict[str, Any]:
        rows = self.sql.rows("""
            WITH ev AS (
              SELECT container_no,
                     min(CASE WHEN event_type = 'DISCHARGE' THEN event_date END) AS discharged,
                     min(CASE WHEN event_type = 'GATE_OUT_FULL' THEN event_date END) AS gate_out_full,
                     min(CASE WHEN event_type = 'EMPTY_RETURN' THEN event_date END) AS empty_returned
              FROM {S}.container_events_all GROUP BY container_no)
            SELECT d.finding_id, d.invoice_no, b.invoice_date, b.section, d.line_seq, d.bl_number, d.container_no,
                   d.wording, d.item, d.field_name, d.expected_value, d.billed_value, d.billed_amount,
                   d.expected_amount, b.currency, ev.discharged, ev.gate_out_full, ev.empty_returned
            FROM {S}.gold_differences d
            LEFT JOIN {S}.gold_billed_charges b ON b.invoice_no = d.invoice_no AND b.line_seq = d.line_seq
                                                AND b.file_name = d.file_name
            LEFT JOIN ev ON ev.container_no = d.container_no
            WHERE d.class_id = :class_id
            ORDER BY d.finding_id
            LIMIT 10 OFFSET :offset""", class_id=self.cls["class_id"], offset=int(offset))
        return {"total": self.cls["finding_count"], "offset": int(offset), "lines": rows}

    def _get_container(self, container_no: str) -> dict[str, Any]:
        booking = self.sql.rows("SELECT * FROM {S}.bookings WHERE container_no = :c", c=container_no)
        events = self.sql.rows("SELECT event_type, event_date, location, source FROM {S}.container_events_all "
                               "WHERE container_no = :c ORDER BY event_date", c=container_no)
        if not booking:  # another company's or team's booking, from an approved source (DESIGN.md 7)
            booking = [{**r, "not_ours": True} for r in self.sql.rows(
                "SELECT * FROM {S}.other_bookings WHERE container_no = :c", c=container_no)]
        bl = booking[0]["bl_number"] if booking else None
        expected = self.sql.rows("""
            SELECT key_type, item, container_type, days, rate, amount, currency, charge_end_date
            FROM {S}.gold_expected_charges
            WHERE container_no = :c OR (key_type <> 'CONTAINER' AND bl_number = :bl) ORDER BY item""",
                                 c=container_no, bl=bl)
        billed = self.sql.rows("""
            SELECT invoice_no, invoice_date, section, line_seq, wording, item, container_no AS printed_container,
                   container_type, days, rate, amount, currency, dup_rank, near_key
            FROM {S}.gold_billed_charges
            WHERE matched_container = :c OR container_no = :c ORDER BY invoice_no, line_seq""", c=container_no)
        return {"booking": booking, "events": events, "expected": expected, "billed": billed}

    def _invoice_lines(self, invoice_no: str, item: Optional[str] = None, offset: int = 0) -> dict[str, Any]:
        rows = self.sql.rows("""
            SELECT line_seq, section, wording, item, bl_number, container_no, container_type, from_date, to_date,
                   days, rate, amount, currency, dup_rank
            FROM {S}.gold_billed_charges
            WHERE invoice_no = :inv AND (:item IS NULL OR item = :item)
            ORDER BY line_seq LIMIT 25 OFFSET :offset""", inv=invoice_no, item=item, offset=int(offset))
        total = self.sql.rows("SELECT count(*) AS n, max(invoice_date) AS invoice_date FROM {S}.gold_billed_charges "
                              "WHERE invoice_no = :inv AND (:item IS NULL OR item = :item)", inv=invoice_no, item=item)
        return {"total": total[0]["n"], "invoice_date": total[0]["invoice_date"], "offset": int(offset), "lines": rows}

    def _contract_terms(self, carrier_id: str, item: Optional[str] = None) -> dict[str, Any]:
        rows = self.sql.rows("""
            SELECT item, container_type, basis, free_days, rate, tier, currency, valid_from, valid_to
            FROM {S}.contract_terms WHERE carrier_id = :c AND (:item IS NULL OR item = :item)
            ORDER BY item, container_type, valid_from""", c=carrier_id, item=item)
        return {"terms": rows}

    def _search_kb(self, query: str) -> dict[str, Any]:
        q = self.embed(query)
        nq = math.sqrt(sum(x * x for x in q))
        scored = []
        for e in self.kb_vectors:
            v = e["vector"]
            sim = sum(a * b for a, b in zip(q, v)) / (nq * math.sqrt(sum(x * x for x in v)))
            scored.append((sim, e))
        hits = sorted(scored, key=lambda t: (-t[0], t[1]["entry_key"]))[:KB_HITS]
        keys = ("entry_key", "status", "title", "explanation", "criterion", "scope_carrier", "scope_item",
                "scope_field_or_category", "action")
        return {"entries": [{**{k: e.get(k) for k in keys}, "similarity": round(s, 3)} for s, e in hits]}

    def _search_value_map(self, text: str, carrier_id: Optional[str] = None) -> dict[str, Any]:
        rows = self.sql.rows("""
            SELECT map_type, carrier_id, carrier_value, standard_value FROM {S}.value_map
            WHERE (upper(carrier_value) LIKE concat('%', upper(:t), '%') OR upper(standard_value) = upper(:t))
              AND (:c IS NULL OR carrier_id IN (:c, '*'))
            ORDER BY map_type, carrier_id, carrier_value""", t=text, c=carrier_id)
        return {"rows": rows}

    def _related_classes(self) -> dict[str, Any]:
        rows = self.sql.rows("""
            SELECT c.class_label, c.finding_count, c.amount_at_stake,
                   to_json(collect_list(concat(v.judge_kind, ' ', v.verdict, coalesce(concat(' ', v.choice), ''))))
                     AS judge
            FROM {S}.gold_difference_classes c
            LEFT JOIN {S}.judge_verdicts v ON v.class_id = c.class_id AND v.run_id = :run
            WHERE c.class_id <> :id AND (c.carrier_id = :carrier OR array_contains(c.items, :item))
            GROUP BY c.class_label, c.finding_count, c.amount_at_stake
            ORDER BY c.finding_count DESC""", run=self.judge_run_id, id=self.cls["class_id"],
                             carrier=self.cls["evidence"].get("carrier_id"), item=self.cls["evidence"].get("item"))
        for r in rows:
            r["judge"] = json.loads(r["judge"]) if r["judge"] else []
        return {"classes": rows}
