"""Scores a judge run and agent runs against the planted causes (out/answer_key.json). Read-only.

  python score.py <judge_run_id> [<agent_run_id> ...]

Per class, one outcome:
  RIGHT  the expected verdict type, and the expected detail where the key names one
         (KB_MATCH: the entry_key; VALUE_MAP_PROPOSAL: the standard value)
  MISS   UNEXPLAINED (or left open by the judge) where the key expects an answer: a person looks, nothing is wrong
  WRONG  another verdict type, or the right type with the wrong detail
  BAD    INVALID or FAILED (the answer failed the checks or never came)
The judge is scored on all classes (UNCERTAIN, NO_CANDIDATES, NEW_CODE = left open). An agent run is scored on the
classes it was asked about, then combined with the judge: the judge's settled classes plus the agent's verdicts.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src", "agents"))
from data import SETTLED, Sql, workspace  # noqa: E402

# ANSWER_KEY=answer_key_outside.json scores against the key with the outside sources planted (outside_sources.py)
KEY = json.load(open(os.path.join(HERE, "out", os.environ.get("ANSWER_KEY", "answer_key.json")), encoding="utf-8"))


def matches(k, c):
    """check_classes.py's rule, on class_evidence (unmapped wording carries its category there)."""
    d = k["cls"]
    if "category" in d:
        if d["category"] == "UNMAPPED_WORDING":
            return c["category"] == d["category"] and c["carrier_id"] == d["carrier"] and c["wording"] == d["wording"]
        return c["category"] == d["category"] and (d["category"] == "ORPHAN" or c["item"] == d.get("item"))
    return (c["category"] is None and c["field_name"] == d["field"] and c["carrier_id"] == d["carrier"]
            and ("item" not in d or c["item"] == d["item"])
            and ("expected" not in d or (c["expected_value"], c["billed_value"]) == (d["expected"], d["billed"])))


def outcome(k, verdict, detail):
    if verdict in ("INVALID", "FAILED"):
        return "BAD"
    if [verdict, detail] in k.get("also_right", []):  # an alternative the key accepts (decided per cause)
        return "RIGHT"
    if verdict in ("UNEXPLAINED", "OPEN"):
        return "RIGHT" if k["expected_type"] == "UNEXPLAINED" else "MISS"
    if verdict != k["expected_type"]:
        return "WRONG"
    return "RIGHT" if k["expected_detail"] in (None, detail) else "WRONG"


def agent_detail(verdict, answer):
    p = (answer or {}).get("payload") or {}
    return {"KB_MATCH": p.get("kb_entry_id"), "VALUE_MAP_PROPOSAL": p.get("standard_value"),
            "KB_PROPOSAL": p.get("title"), "UNEXPLAINED": None}.get(verdict)


def tally(rows):
    out = {o: sum(r["outcome"] == o for r in rows) for o in ("RIGHT", "MISS", "WRONG", "BAD")}
    return " | ".join(f"{o} {n}" for o, n in out.items())


def show(title, rows):
    print(f"\n{title}  ->  {tally(rows)}  (of {len(rows)})")
    for r in rows:
        print(f"  {r['outcome']:5} {r['cause']} {r['class_label'][:52]:52} expected {r['expected']:28} "
              f"got {r['got']}")


def main():
    judge_run, agent_runs = sys.argv[1], sys.argv[2:]
    sql = Sql(workspace())
    classes = {c["class_id"]: c for c in sql.rows(
        "SELECT class_id, class_label, category, carrier_id, item, field_name, expected_value, billed_value, wording "
        "FROM {S}.class_evidence")}
    key_of, gone = {}, []
    for k in KEY:
        hits = [i for i, c in classes.items() if matches(k, c)]
        if not hits:  # no difference any more: settled upstream, e.g. by an approved source (DESIGN.md 7)
            gone.append(k["cause"])
            continue
        if len(hits) != 1:
            raise SystemExit(f"{k['cause']} matches {len(hits)} classes")
        key_of[hits[0]] = k
    if gone:
        print("No class any more (the comparison found no difference): " + ", ".join(gone))
    # an older run's answer on a class that no longer exists: with exactly one cause gone, it can only be that one
    gone_key = next(k for k in KEY if k["cause"] == gone[0]) if len(gone) == 1 else None
    unplanned = [c["class_label"] for i, c in classes.items() if i not in key_of]
    if unplanned:
        print("Classes no cause explains (not scored): " + "; ".join(unplanned))

    def row(cid, verdict, detail, extra="", label=None):
        if cid not in key_of and gone_key is not None:
            key_of[cid] = gone_key
            classes[cid] = {"class_label": label or gone_key["cause"]}
        k = key_of[cid]
        exp = k["expected_type"] + (f" {k['expected_detail']}" if k["expected_detail"] else "")
        return {"cause": k["cause"], "class_label": classes[cid]["class_label"], "expected": exp,
                "got": f"{verdict}{f' {detail}' if detail else ''}{extra}", "outcome": outcome(k, verdict, detail)}

    judge = {}
    for j in sql.rows("SELECT class_id, judge_kind, verdict, choice, confidence FROM {S}.judge_verdicts "
                      "WHERE run_id = :r", r=judge_run):
        if j["verdict"] in SETTLED or j["class_id"] not in judge:
            judge[j["class_id"]] = j
    if not judge:
        raise SystemExit(f"no judge run {judge_run}")
    judge_rows = {cid: row(cid, j["verdict"] if j["verdict"] in SETTLED else "OPEN",
                           j["choice"] if j["verdict"] in SETTLED else None,
                           "" if j["verdict"] in SETTLED else f" ({j['verdict']} {j['choice'] or ''})".replace(" )", ")"))
                  for cid, j in judge.items() if cid in key_of}
    show(f"Judge {judge_run}", sorted(judge_rows.values(), key=lambda r: r["cause"]))

    for run in agent_runs:
        got = sql.rows("SELECT class_id, class_label, design, verdict, answer FROM {S}.agent_verdicts "
                       "WHERE run_id = :r", r=run)
        if not got:
            raise SystemExit(f"no agent run {run}")
        rows = {}
        for a in got:
            ans = json.loads(a["answer"]) if a["answer"] else None
            extra = f" ({ans.get('confidence')})" if ans else ""
            if a["verdict"] == "KB_PROPOSAL":
                extra += f" action {((ans or {}).get('payload') or {}).get('action')}"
            rows[a["class_id"]] = row(a["class_id"], a["verdict"], agent_detail(a["verdict"], ans), extra,
                                      a["class_label"])
        show(f"Agent {run} ({got[0]['design']}) on the judge's leftovers", sorted(rows.values(), key=lambda r: r["cause"]))
        combined = {**{c: r for c, r in judge_rows.items() if c not in rows}, **rows}
        print(f"  combined with the judge, all {len(combined)} classes: {tally(list(combined.values()))}")


if __name__ == "__main__":
    main()
