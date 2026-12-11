"""The Genie Agent of the agent comparison: config as code, reviewed before it is created.

  python genie_space.py build                  -> genie_space.json (review it; nothing is sent)
  python genie_space.py validate               -> EXPLAINs every example SQL on the warehouse (read-only)
  python genie_space.py create                 -> creates the Agent, saves its id to genie_space_id.txt
  python genie_space.py update                 -> pushes genie_space.json to the existing Agent
  python genie_space.py tag                    -> tags the Agent into the Ocean Freight Audit domain
  python genie_space.py functions              -> creates or replaces the trusted functions (genie_functions.sql)

Sources: the same data the Native and LangChain agents' tools read (class_evidence, the differences, billed and
expected charges, bookings, events, contract terms, knowledge base, value map, catalogue), plus since 2026-12-03 the
native agent's seven tools as trusted UC functions (genie_functions.sql; related_classes reads the judge run the
question names, as the native tool does). Never agents' outputs (agent_verdicts, proposals). Table and column
meaning comes from Unity Catalog comments (src/setup/04_semantics.sql). Instructions: the agents' prompt
(prompt.md) translated from tools to tables and functions.
Example SQL teaches query shapes, not answers: no class id, container, invoice or entry of the answer key in it.
"""
import hashlib
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
sys.path.insert(0, HERE)
from data import PROFILE, SCHEMA, WAREHOUSE, Sql, workspace  # noqa: E402

OUT, ID_FILE = os.path.join(HERE, "genie_space.json"), os.path.join(HERE, "genie_space_id.txt")
DOMAIN_TAG = "Ocean Freight Audit"
TITLE = "Ocean Freight Audit: Difference Causes"
DESCRIPTION = ("Explains why an ocean carrier's invoice lines differ from the charges the shipper expects from its "
               "bookings, container events and contract terms: which approved knowledge base entry explains a class "
               "of differences, which carrier wording or code means one of the shipper's codes, which needs a new "
               "rule, and which a person must check.")


def hid(text):
    """A stable 32-hex id, so rebuilding gives the same ids and a clean diff."""
    return hashlib.md5(text.encode()).hexdigest()


def cols(exclude=(), match=(), syn=None, desc=None):
    """exclude: hidden; match: entity matching + format assistance; syn: column -> terms; desc: column -> text."""
    out = {c: {"column_name": c, "exclude": True} for c in exclude}
    for c in match:
        out[c] = {"column_name": c, "enable_format_assistance": True, "enable_entity_matching": True}
    for c, terms in (syn or {}).items():
        out.setdefault(c, {"column_name": c})["synonyms"] = terms
    for c, text in (desc or {}).items():
        out.setdefault(c, {"column_name": c})["description"] = [text]
    return sorted(out.values(), key=lambda c: c["column_name"])


ITEM = {"item": ["charge item", "charge code", "charge"]}
TABLES = {
    "class_evidence": cols(exclude=["search_text"],
                           match=["scope_level", "category", "carrier_id", "item", "field_name"],
                           syn={**ITEM, "class_id": ["difference class", "class"],
                                "finding_count": ["lines affected", "number of differences"],
                                "amount_at_stake": ["money at stake", "overcharge"],
                                "matched_count": ["matched lines"],
                                "kb_candidates": ["candidate entries", "entries that could apply"]}),
    "gold_differences": cols(exclude=["finding_id", "file_name", "class_label"],
                             match=["scope_level", "category", "carrier_id", "item", "field_name"],
                             syn={**ITEM, "billed_value": ["invoiced value", "carrier value"],
                                  "expected_value": ["our value", "shipper value"]}),
    "gold_billed_charges": cols(exclude=["path", "line_id", "parse_method", "file_name", "match_key",
                                         "service_contract"],
                                match=["carrier_id", "item", "section", "currency"],
                                syn={**ITEM, "section": ["invoice section", "correction section"],
                                     "dup_rank": ["repeat number", "copy number"],
                                     "matched_container": ["our container"]}),
    "gold_expected_charges": cols(exclude=["match_key"], match=["carrier_id", "item", "key_type", "currency"],
                                  syn={**ITEM, "charge_end_date": ["last day the charge accrued"]}),
    "bookings": cols(match=["carrier_id", "container_type", "port_of_discharge"],
                     syn={"bl_number": ["bill of lading", "B/L"]}),
    "container_events": cols(match=["event_type", "location"],
                             syn={"event_type": ["event", "discharge", "gate-out", "empty return"]}),
    "contract_terms": cols(exclude=["approved_by", "approved_at", "file_name"],
                           match=["carrier_id", "item", "container_type", "basis", "currency"],
                           syn={**ITEM, "free_days": ["free time"], "valid_from": ["valid from"],
                                "valid_to": ["valid until"]}),
    "knowledge_base": cols(match=["status", "scope_carrier", "scope_item", "scope_field_or_category", "action"],
                           syn={"entry_key": ["KB entry", "known cause key"], "title": ["known cause"],
                                "criterion": ["rule"]}),
    "value_map": cols(match=["map_type", "carrier_id", "standard_value"],
                      syn={"carrier_value": ["carrier wording", "carrier code"],
                           "standard_value": ["our code", "charge item", "container type"]}),
    "charge_catalogue": cols(match=["item"], syn={**ITEM, "definition": ["meaning"]}),
}


def join(left, right, condition, rt):
    return {"id": hid(f"j:{left}:{right}"),
            "left": {"identifier": f"{SCHEMA}.{left}", "alias": left},
            "right": {"identifier": f"{SCHEMA}.{right}", "alias": right},
            "sql": [condition, f"--rt=FROM_RELATIONSHIP_TYPE_{rt}--"]}


JOINS = [
    join("class_evidence", "gold_differences", "`class_evidence`.`class_id` = `gold_differences`.`class_id`",
         "ONE_TO_MANY"),
    join("gold_differences", "gold_billed_charges",
         "`gold_differences`.`invoice_no` = `gold_billed_charges`.`invoice_no` "
         "AND `gold_differences`.`line_seq` = `gold_billed_charges`.`line_seq`", "MANY_TO_ONE"),
    join("gold_billed_charges", "bookings", "`gold_billed_charges`.`matched_container` = `bookings`.`container_no`",
         "MANY_TO_ONE"),
    join("gold_expected_charges", "bookings", "`gold_expected_charges`.`container_no` = `bookings`.`container_no`",
         "MANY_TO_ONE"),
    join("bookings", "container_events", "`bookings`.`container_no` = `container_events`.`container_no`",
         "ONE_TO_MANY"),
    join("gold_billed_charges", "contract_terms", "`gold_billed_charges`.`carrier_id` = `contract_terms`.`carrier_id` "
         "AND `gold_billed_charges`.`item` = `contract_terms`.`item`", "MANY_TO_MANY"),
    join("value_map", "charge_catalogue", "`value_map`.`standard_value` = `charge_catalogue`.`item`", "MANY_TO_ONE"),
]

INSTRUCTIONS = open(os.path.join(HERE, "genie_instructions.md"), encoding="utf-8").read().strip()


def param(name, description, default):
    return {"name": name, "type_hint": "STRING", "description": [description], "default_value": {"values": [default]}}


S = SCHEMA
# Trusted functions (genie_functions.sql): the native agent's seven tools as Unity Catalog table functions.
FUNCTIONS = ["class_lines", "container_story", "invoice_lines", "carrier_terms", "kb_search", "value_map_search",
             "related_classes"]
EXAMPLES = [
    ("What is the evidence for one difference class?",
     f"SELECT *\nFROM {S}.class_evidence\nWHERE class_evidence.class_id = :class_id",
     "Trusted query: run it first for every question about one class, with the class_id the question gives.",
     [param("class_id", "The class's class_id, as the question gives it.", "")]),
    ("Which lines belong to a difference class?",
     f"SELECT *\nFROM {S}.class_lines(:class_id)",
     "Trusted function: every line of the class with its invoice, section, container, values and container dates.",
     [param("class_id", "The class's class_id, as the question gives it.", "")]),
    ("What happened to one container: booking, events, expected and billed charges?",
     f"SELECT *\nFROM {S}.container_story(:container_no)",
     "Trusted function for one container's booking, events, expected charges and every billed line.",
     [param("container_no", "An 11-character container number from the class's lines.", "")]),
    ("Which contract terms applied to a carrier's charge on a date?",
     f"SELECT *\nFROM {S}.carrier_terms(:carrier_id, :item)",
     "Every validity period of a carrier's terms for one charge item; compare valid_from / valid_to with the "
     "container's discharge date.",
     [param("carrier_id", "The carrier: ANATOLIA, RHEIN or BLUEMERIDIAN.", "ANATOLIA"),
      param("item", "A charge item of the catalogue, e.g. BOF, BAF, THC, DEM, DET.", "BOF")]),
    ("How are the lines of an invoice laid out, section by section?",
     f"SELECT *\nFROM {S}.invoice_lines(:invoice_no, NULL)",
     "Trusted function: an invoice's lines in printed order with the section each is printed in.",
     [param("invoice_no", "An invoice number from the class's lines.", "")]),
    ("Which knowledge base entries are closest in meaning to a description of the difference?",
     f"SELECT *\nFROM {S}.kb_search(:description)",
     "Trusted function: the 5 nearest entries, APPROVED and REJECTED, with status and scope.",
     [param("description", "One sentence describing what the class's lines show.", "")]),
    ("Which other classes share this class's carrier or charge, and what did the judge say about them?",
     f"SELECT *\nFROM {S}.related_classes(:class_id, :judge_run_id)",
     "Trusted function: related classes with the judge's verdicts from the run the question names.",
     [param("class_id", "The class's class_id, as the question gives it.", ""),
      param("judge_run_id", "The judge run the question names.", "")]),
]

SAMPLE_QUESTIONS = [
    "Why does this class of invoice lines differ from what we expected?",
    "Which approved knowledge base entry explains this difference?",
    "Which of our charge items does this carrier wording mean?",
]


def example(e):
    q, s, g = e[:3]
    x = {"id": hid("x:" + q), "question": [q], "sql": [s], "usage_guidance": [g]}
    if len(e) > 3:
        x["parameters"] = e[3]
    return x


def build():
    space = {
        "version": 2,
        "config": {"sample_questions": sorted(({"id": hid("q:" + q), "question": [q]} for q in SAMPLE_QUESTIONS),
                                              key=lambda x: x["id"])},
        "data_sources": {"tables": [{"identifier": f"{S}.{t}", "column_configs": c} for t, c in sorted(TABLES.items())]},
        "instructions": {
            "text_instructions": [{"id": hid("instructions"), "content": INSTRUCTIONS.split("\n")}],
            "example_question_sqls": sorted((example(e) for e in EXAMPLES), key=lambda x: x["id"]),
            "join_specs": sorted(JOINS, key=lambda x: x["id"]),
            "sql_functions": sorted(({"id": hid("f:" + f), "identifier": f"{S}.{f}"} for f in FUNCTIONS),
                                    key=lambda x: x["id"]),
        },
    }
    json.dump({"title": TITLE, "description": DESCRIPTION, "serialized_space": space}, open(OUT, "w"), indent=1)
    print(OUT, "|", len(TABLES), "tables |", len(JOINS), "joins |", len(EXAMPLES), "example SQLs |",
          sum(len(c) for c in TABLES.values()), "column configs |", len(INSTRUCTIONS), "chars of instructions")


def validate():
    sql = Sql(workspace())
    for e in EXAMPLES:
        q, s = e[:2]
        for p in e[3] if len(e) > 3 else []:  # EXPLAIN with a real value bound in
            s = s.replace(":" + p["name"], "'" + (p["default_value"]["values"][0] or "X") + "'")
        sql.rows("EXPLAIN " + s)
        print("OK  ", q)


def functions():
    """Creates or replaces the trusted functions of genie_functions.sql, one statement at a time."""
    import re
    sql = Sql(workspace())
    text = open(os.path.join(HERE, "genie_functions.sql"), encoding="utf-8").read()
    text = "\n".join(line for line in text.splitlines() if not line.strip().startswith("--"))
    for statement in (s.strip() for s in re.split(r";\s*\n", text + "\n") if s.strip()):
        sql.rows(statement)
        print("OK  ", statement.split("(")[0].split(".")[-1])


def _space():
    d = json.load(open(OUT))
    return d, json.dumps(d["serialized_space"])


def create():
    w = workspace()
    d, serialized = _space()
    folder = f"/Workspace/Users/{w.current_user.me().user_name}/genie_agents"
    w.workspace.mkdirs(folder)
    s = w.genie.create_space(warehouse_id=WAREHOUSE, serialized_space=serialized, title=d["title"],
                             description=d["description"], parent_path=folder)
    open(ID_FILE, "w").write(s.space_id)
    print("created", s.space_id)


def update():
    d, serialized = _space()
    space_id = open(ID_FILE).read().strip()
    workspace().genie.update_space(space_id, serialized_space=serialized, title=d["title"],
                                   description=d["description"])
    print("updated", space_id)


def tag():
    space_id = open(ID_FILE).read().strip()
    subprocess.run(["databricks", "workspace-entity-tag-assignments", "create-tag-assignment", "geniespaces",
                    space_id, DOMAIN_TAG, "-p", PROFILE], check=True)
    print("tagged", space_id, "with", DOMAIN_TAG)


if __name__ == "__main__":
    {"build": build, "validate": validate, "create": create, "update": update, "tag": tag,
     "functions": functions}[sys.argv[1]]()
