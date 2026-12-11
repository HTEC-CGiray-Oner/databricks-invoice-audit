"""Outside sources an agent found through Genie One, kept after a person approves them (DESIGN.md, section 7).

  python sources.py adapt   SOURCE proposals without an adapter: one model call maps the table's columns to the
                            role's shape; the code checks it and stores it (or its problems) on the proposal
  python sources.py sync    rebuilds container_events_all and other_bookings from approved_sources (the first task
                            of logistics_audit_job); with nothing approved they hold the shipper's own data only

Approving a SOURCE proposal (src/review/02_review_proposal.sql or the review app) copies it into approved_sources;
a proposal whose adapter has problems cannot be approved. Revoke: status REVOKED, then sync.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
sys.path.insert(0, os.path.join(HERE, "..", "agents"))
sys.path.insert(0, os.path.join(os.getcwd(), "..", "agents"))

from data import Sql, workspace  # noqa: E402

MODEL = "databricks-claude-sonnet-5-5"
TABLE = re.compile(r"^[A-Za-z0-9_]+\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+$")

#: per role: the columns the adapted rows have, and the values a column may take (others are dropped)
ROLES = {
    "CONTAINER_EVENTS": {"columns": ["container_no", "event_type", "event_date", "location"],
                         "allowed": {"event_type": ["DISCHARGE", "GATE_OUT_FULL", "EMPTY_RETURN"]},
                         "means": "container milestones: DISCHARGE (off the vessel), GATE_OUT_FULL (full container "
                                  "leaves the terminal), EMPTY_RETURN (empty container handed back at a depot)"},
    "OTHER_BOOKINGS": {"columns": ["bl_number", "container_no", "carrier_id", "owner"], "allowed": {},
                       "means": "bookings of another company or team: bill of lading, container, carrier code and "
                                "the company the shipment belongs to (owner)"},
}

DDL = """
CREATE TABLE IF NOT EXISTS {S}.approved_sources (
  source_id STRING COMMENT 'the SOURCE proposal it came from',
  location STRING COMMENT 'catalog.schema.table',
  role STRING COMMENT 'CONTAINER_EVENTS or OTHER_BOOKINGS',
  adapter STRING COMMENT 'JSON: columns {target: source column}, values {target: {source value: target value}}',
  select_sql STRING COMMENT 'the adapted rows, generated from the adapter and checked',
  supplied STRING, status STRING COMMENT 'APPROVED or REVOKED', approved_by STRING, approved_at TIMESTAMP
) COMMENT 'Outside tables a person approved as a source for the audit, each with its adapter (DESIGN.md 7).'"""

PROPOSAL_COLUMNS = """
ALTER TABLE {S}.proposals ADD COLUMNS (
  source_location STRING COMMENT 'SOURCE: catalog.schema.table',
  source_role STRING COMMENT 'SOURCE: CONTAINER_EVENTS or OTHER_BOOKINGS',
  source_supplied STRING COMMENT 'SOURCE: what it supplied, in the agent''s words',
  source_adapter STRING COMMENT 'SOURCE: the proposed adapter (JSON), from sources.py adapt',
  source_select STRING COMMENT 'SOURCE: the adapted rows as SQL',
  source_problems STRING COMMENT 'SOURCE: why the adapter cannot be approved; empty if it can')"""


def ensure(sql):
    sql.rows(DDL)
    have = {r["col_name"] for r in sql.rows("DESCRIBE TABLE {S}.proposals")}
    if "source_location" not in have:
        sql.rows(PROPOSAL_COLUMNS)


def q(name):
    return "`" + name.replace("`", "") + "`"


def lit(value):
    return "'" + str(value).replace("\\", "\\\\").replace("'", "\\'") + "'"


def select_sql(location, role, adapter):
    """The adapted rows as SQL, or raises ValueError. Only names that exist and literals, never free SQL."""
    spec = ROLES[role]
    cols, values = adapter.get("columns") or {}, adapter.get("values") or {}
    parts = []
    for target in spec["columns"]:
        src = cols.get(target)
        if not src:
            raise ValueError(f"no column for {target}")
        expr = q(src)
        if values.get(target):
            expr = "CASE CAST({} AS STRING) {} ELSE CAST({} AS STRING) END".format(
                expr, " ".join(f"WHEN {lit(k)} THEN {lit(v)}" for k, v in values[target].items()), expr)
        cast = "DATE" if target.endswith("_date") else "STRING"
        parts.append(f"CAST({expr} AS {cast}) AS {target}")
    where = " AND ".join(f"{t} IN ({', '.join(lit(v) for v in allowed)})" for t, allowed in spec["allowed"].items())
    inner = f"SELECT {', '.join(parts)}, {lit(location)} AS source FROM {location}"
    return f"SELECT * FROM ({inner})" + (f" WHERE {where}" if where else "")


def check(sql, location, role, adapter):
    """Problems with an adapter (empty: it can be approved), and its SQL."""
    if role not in ROLES:
        return [f"role {role!r} cannot be adapted (only {', '.join(ROLES)})"], None
    if not TABLE.match(location or ""):
        return [f"{location!r} is not catalog.schema.table"], None
    have = {r["col_name"] for r in sql.rows(f"DESCRIBE TABLE {location}") if r["col_name"] and
            not r["col_name"].startswith("#")}
    out = [f"column {c!r} is not in {location}" for c in (adapter.get("columns") or {}).values() if c not in have]
    for target, mapping in (adapter.get("values") or {}).items():
        allowed = ROLES[role]["allowed"].get(target)
        out += [f"{target} value {v!r} is not one of {allowed}" for v in mapping.values() if allowed and v not in allowed]
    if out:
        return out, None
    try:
        text = select_sql(location, role, adapter)
        rows = sql.rows(f"SELECT count(*) AS n FROM ({text})")
    except Exception as error:  # noqa: BLE001 - any failure is a problem to show the reviewer
        return [f"the adapted rows do not run: {str(error)[:300]}"], None
    if int(rows[0]["n"]) == 0:
        return ["the adapter keeps no rows"], text
    return [], text


def propose_adapter(sql, location, role):
    cols = [f"{r['col_name']} {r['data_type']}" for r in sql.rows(f"DESCRIBE TABLE {location}")
            if r["col_name"] and not r["col_name"].startswith("#")]
    sample = sql.rows(f"SELECT * FROM {location} LIMIT 5")
    spec = ROLES[role]
    prompt = (
        f"Map an outside table to the audit's shape '{role}': {spec['means']}.\n"
        f"Target columns: {', '.join(spec['columns'])}.\n"
        + "".join(f"Allowed {t} values: {', '.join(v)}.\n" for t, v in spec["allowed"].items())
        + f"\nTable {location}, columns: {', '.join(cols)}\nSample rows: {json.dumps(sample, default=str)}\n\n"
        "Answer with one JSON object only: {\"columns\": {target column: source column}, \"values\": {target "
        "column: {source value: allowed value}}}. Map a source value only when it means the allowed value; leave "
        "out the ones that mean none of them. Use only source columns listed above.")
    r = sql.rows("SELECT ai_query(:m, :p) AS a", m=MODEL, p=prompt)[0]["a"]
    m = re.search(r"\{.*\}", r or "", re.S)
    return json.loads(m.group(0)) if m else {}


def adapt():
    w = workspace()
    sql = Sql(w)
    ensure(sql)
    for p in sql.rows("SELECT proposal_id, source_location, source_role FROM {S}.proposals "
                      "WHERE kind = 'SOURCE' AND status = 'PROPOSED' AND source_adapter IS NULL"):
        loc, role = p["source_location"], p["source_role"]
        adapter, problems, text = {}, [], None
        if role not in ROLES:
            problems = [f"role {role!r} cannot be adapted (only {', '.join(ROLES)})"]
        elif not TABLE.match(loc or ""):
            problems = [f"{loc!r} is not catalog.schema.table"]
        else:
            try:
                adapter = propose_adapter(sql, loc, role)
                problems, text = check(sql, loc, role, adapter)
            except Exception as error:  # noqa: BLE001
                problems = [f"could not read {loc}: {str(error)[:300]}"]
        sql.rows("UPDATE {S}.proposals SET source_adapter = :a, source_select = :s, source_problems = :pr "
                 "WHERE proposal_id = :id", a=json.dumps(adapter), s=text,
                 pr="; ".join(problems) if problems else None, id=p["proposal_id"])
        print(f"{p['proposal_id']} {loc} {role}: {json.dumps(adapter)}"
              + (f"\n   problems: {'; '.join(problems)}" if problems else "\n   ok"))


def sync():
    w = workspace()
    sql = Sql(w)
    ensure(sql)
    approved = sql.rows("SELECT location, role, select_sql FROM {S}.approved_sources WHERE status = 'APPROVED' "
                        "ORDER BY approved_at")
    events = [a["select_sql"] for a in approved if a["role"] == "CONTAINER_EVENTS"]
    books = [a["select_sql"] for a in approved if a["role"] == "OTHER_BOOKINGS"]
    ext = " UNION ALL ".join(f"SELECT * FROM ({s})" for s in events)
    sql.rows(f"""
        CREATE OR REPLACE VIEW {{S}}.container_events_all
        COMMENT 'The shipper''s container_events plus, from each approved CONTAINER_EVENTS source, only the events the
        shipper has no record of (its own data wins; a source fills gaps). source: where each row came from.'
        AS
        SELECT container_no, event_type, event_date, location, 'container_events' AS source
        FROM {{S}}.container_events
        {"" if not ext else f'''UNION ALL
        SELECT container_no, event_type, event_date, location, source FROM ({ext}) x
        WHERE NOT EXISTS (SELECT 1 FROM {{S}}.container_events o
                          WHERE o.container_no = x.container_no AND o.event_type = x.event_type)
        QUALIFY row_number() OVER (PARTITION BY container_no, event_type ORDER BY event_date, source) = 1'''}""")
    empty = ("SELECT CAST(NULL AS STRING) AS bl_number, CAST(NULL AS STRING) AS container_no, "
             "CAST(NULL AS STRING) AS carrier_id, CAST(NULL AS STRING) AS owner, CAST(NULL AS STRING) AS source "
             "WHERE false")
    sql.rows(f"""
        CREATE OR REPLACE VIEW {{S}}.other_bookings
        COMMENT 'Bookings of other companies or teams, from approved OTHER_BOOKINGS sources: who a bill of lading or
        container belongs to when it is not in the shipper''s own bookings.'
        AS {" UNION ALL ".join(f"SELECT * FROM ({s})" for s in books) or empty}""")
    print(f"synced: {len(events)} event source(s), {len(books)} booking source(s)")


if __name__ == "__main__":
    {"adapt": adapt, "sync": sync}[sys.argv[1] if len(sys.argv) > 1 else "sync"]()
