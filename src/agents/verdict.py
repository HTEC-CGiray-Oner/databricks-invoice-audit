"""The answer every design gives, its tool spec (submit_verdict) and the host's checks on it.

The checks only refuse what cannot be recorded or reviewed (an unknown verdict, an entry that is not APPROVED, a code
the shipper does not have, a missing field); they never judge whether the verdict is right."""

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

VERDICTS = ("KB_MATCH", "VALUE_MAP_PROPOSAL", "KB_PROPOSAL", "UNEXPLAINED")
SOURCE_ROLES = ("CONTAINER_EVENTS", "OTHER_BOOKINGS", "DOCUMENT")
SUBMIT = "submit_verdict"
SUBMIT_SPEC: dict[str, Any] = {
    "name": SUBMIT,
    "description": "Your answer: one verdict for the whole class. Call it once, when done.",
    "parameters": {
        "type": "object",
        "properties": {
            "verdict": {"type": "string", "enum": list(VERDICTS)},
            "payload": {"type": "object", "description":
                        "KB_MATCH: {kb_entry_id}. VALUE_MAP_PROPOSAL: {map_type, carrier_value, standard_value}. "
                        "KB_PROPOSAL: {title, explanation, scope_carrier, scope_item, scope_field_or_category, action}. "
                        "UNEXPLAINED: {what_was_checked}."},
            "confidence": {"type": "string", "enum": ["HIGH", "MEDIUM", "LOW"]},
            "rationale": {"type": "string"},
            "lines_examined": {"type": "array", "items": {"type": "string"}},
            "sources": {"type": "array", "description":
                        "Only when the answer rests on data or documents found outside the audit's own tables "
                        "(through ask_genie_one): one item per table or Page.",
                        "items": {"type": "object", "properties": {
                            "location": {"type": "string",
                                         "description": "catalog.schema.table, or the Page title"},
                            "role": {"type": "string", "enum": list(SOURCE_ROLES)},
                            "supplied": {"type": "string", "description": "what it supplied, in a few words"}},
                            "required": ["location", "role", "supplied"]}},
        },
        "required": ["verdict", "payload", "confidence", "rationale", "lines_examined"],
    },
}


class Verdict(BaseModel):
    """The same answer as a model, for LangChain's structured output."""
    verdict: Literal["KB_MATCH", "VALUE_MAP_PROPOSAL", "KB_PROPOSAL", "UNEXPLAINED"]
    payload: dict[str, Any] = Field(description=SUBMIT_SPEC["parameters"]["properties"]["payload"]["description"])
    confidence: Literal["HIGH", "MEDIUM", "LOW"]
    rationale: str
    lines_examined: list[str]
    sources: list[dict[str, Any]] = Field(default_factory=list,
                                          description=SUBMIT_SPEC["parameters"]["properties"]["sources"]["description"])


class Reference:
    """What the checks look up: approved entries, charge items and container types."""

    def __init__(self, kb: list[dict[str, Any]], items: list[str], container_types: list[str]):
        self.approved = {e["entry_key"] for e in kb if e["status"] == "APPROVED"}
        self.items, self.container_types = set(items), set(container_types)


def problems(answer: Optional[dict[str, Any]], ref: Reference) -> list[str]:
    if not isinstance(answer, dict):
        return ["The answer must be one object with verdict, payload, confidence, rationale and lines_examined."]
    out = []
    v, p = answer.get("verdict"), answer.get("payload")
    if v not in VERDICTS:
        return [f"verdict must be one of {', '.join(VERDICTS)}."]
    if not isinstance(p, dict):
        return ["payload must be an object."]
    if answer.get("confidence") not in ("HIGH", "MEDIUM", "LOW"):
        out.append("confidence must be HIGH, MEDIUM or LOW.")
    if not (answer.get("rationale") or "").strip():
        out.append("rationale is empty.")
    if v == "KB_MATCH" and p.get("kb_entry_id") not in ref.approved:
        out.append(f"kb_entry_id {p.get('kb_entry_id')!r} is not an APPROVED entry.")
    if v == "VALUE_MAP_PROPOSAL":
        if p.get("map_type") not in ("CHARGE", "CONTAINER_TYPE"):
            out.append("map_type must be CHARGE or CONTAINER_TYPE.")
        elif p.get("standard_value") not in (ref.items if p["map_type"] == "CHARGE" else ref.container_types):
            out.append(f"standard_value {p.get('standard_value')!r} is not one of the shipper's "
                       f"{'charge items' if p['map_type'] == 'CHARGE' else 'container types'}.")
        if not (p.get("carrier_value") or "").strip():
            out.append("carrier_value is empty.")
    if v == "KB_PROPOSAL":
        for k in ("title", "explanation"):
            if not (p.get(k) or "").strip():
                out.append(f"{k} is empty.")
        if p.get("action") not in ("ACCEPT", "DISPUTE"):
            out.append("action must be ACCEPT or DISPUTE.")
        if p.get("scope_item") and p["scope_item"] not in ref.items:
            out.append(f"scope_item {p['scope_item']!r} is not a charge item.")
    sources = answer.get("sources") or []
    if not isinstance(sources, list) or not all(isinstance(x, dict) for x in sources):
        out.append("sources must be a list of objects.")
    else:
        for x in sources:
            if x.get("role") not in SOURCE_ROLES:
                out.append(f"source role must be one of {', '.join(SOURCE_ROLES)}.")
            if not (x.get("location") or "").strip():
                out.append("a source has no location.")
            elif x.get("role") != "DOCUMENT" and len(x["location"].split(".")) != 3:
                out.append(f"source {x['location']!r}: a table is named catalog.schema.table.")
    if v == "UNEXPLAINED" and not (p.get("what_was_checked") or "").strip():
        out.append("what_was_checked is empty.")
    return out
