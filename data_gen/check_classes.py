"""Checkpoint: do the pipeline's classes (gold_difference_classes) equal the planted ones (out/answer_key.json)?
Every planted cause must match exactly one class, and no class may be unplanned. Read-only.
Usage (from data_gen/, after generate.py and a pipeline run):  python check_classes.py
"""
import json
import os

from databricks.sdk import WorkspaceClient

HERE = os.path.dirname(os.path.abspath(__file__))
w = WorkspaceClient(profile=os.environ.get("DATABRICKS_CONFIG_PROFILE", "westeurope-poc"))
r = w.statement_execution.execute_statement(
    warehouse_id=os.environ.get("LOGISTICS_WAREHOUSE_ID", "75c91e4a5d3122e2"), wait_timeout="50s",
    statement="SELECT class_label, category, carrier_id, item, field_name, expected_value, billed_value, wording, "
              "finding_count, amount_at_stake FROM poc_workspace.sbx_cihan_giray_oner_logistics.gold_difference_classes")
cols = [c.name for c in r.manifest.schema.columns]
classes = [dict(zip(cols, row)) for row in r.result.data_array or []]
key = json.load(open(os.path.join(HERE, "out", "answer_key.json")))


def matches(k, c):
    d = k["cls"]
    if "category" in d:
        if d["category"] == "UNMAPPED_WORDING":
            return c["category"] == d["category"] and c["carrier_id"] == d["carrier"] and c["wording"] == d["wording"]
        return c["category"] == d["category"] and (d["category"] == "ORPHAN" or c["item"] == d.get("item"))
    return (c["field_name"] == d["field"] and c["carrier_id"] == d["carrier"]
            and ("item" not in d or c["item"] == d["item"])
            and ("expected" not in d or (c["expected_value"], c["billed_value"]) == (d["expected"], d["billed"])))


used, ok = set(), 0
for k in key:
    hits = [i for i, c in enumerate(classes) if matches(k, c)]
    used |= set(hits)
    ok += len(hits) == 1
    c = classes[hits[0]] if hits else {}
    print(f"{k['cause']} {'OK' if len(hits) == 1 else f'XX({len(hits)})'} {k['cause_text'][:46]:46} -> "
          f"{c.get('class_label', '-')[:58]:58} n={c.get('finding_count', '')}")
extra = [c for i, c in enumerate(classes) if i not in used]
print(f"\n{ok}/{len(key)} planted classes found once | pipeline classes {len(classes)} | unplanned {len(extra)}")
for c in extra:
    print("  UNPLANNED", c["class_label"], c["finding_count"])
