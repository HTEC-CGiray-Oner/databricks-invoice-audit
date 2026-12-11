"""Plants three sources OUTSIDE the audit's own data, each holding the explanation of one class the native agent
leaves open today (UNEXPLAINED is right without them). Tests whether Genie One reaches what no agent tool covers.

  C05 ORPHAN               a sister company's bookings (Northwind Home Goods GmbH, Hamburg) hold the B/L the carrier
                           billed to us: billed to the wrong company
  C18 BILLED_ONLY | DET    the Rotterdam empty depots' gate-move feed has the empty returns our container_events lack:
                           the detention days are right
  C19 rate | ANATOLIA | THC  a customer advisory from Anatolia (a Knowledge Page, a document, not a table): the four
                           containers were discharged at other Antwerp terminals, billed at those terminals' THC

Facts come from the generator's truth files (out/tables/*.csv, from generate.py); nothing is regenerated. Each source
carries the evidence, never the verdict: it does not name the class or say accept or dispute.

  python outside_sources.py build   -> out/outside/*.csv, out/outside/page.json, out/answer_key_outside.json
  python outside_sources.py load    -> schema OUTSIDE with the two tables, comments, the domain tag
  python outside_sources.py page    -> the advisory Page and the "Data from other teams" Page (domain curation:
                                       what each source holds, no class or verdict), published
  python outside_sources.py all     -> the three in order

Score runs made after this with:  ANSWER_KEY=answer_key_outside.json python score.py <judge_run> <agent_run> ...
"""
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TABLES, OUT = os.path.join(HERE, "out", "tables"), os.path.join(HERE, "out", "outside")
OUTSIDE = "poc_workspace.sbx_cihan_giray_oner_logistics_outside"
SISTER = "Northwind Home Goods GmbH"
SISTER_ADDR = "Am Sandtorkai 41, 20457 Hamburg, Germany"


def read(name):
    return list(csv.DictReader(open(os.path.join(TABLES, name), encoding="utf-8")))


def lines_of(cause):
    return [l for l in read("billed_lines_truth.csv") if cause in l["causes"].split("|")]


# ------------------------------------------------------------------------------------------------- C05 sister bookings
def sister_bookings():
    orphan = lines_of("C05")
    bl = {l["bl_number"] for l in orphan}
    assert len(bl) == 1, bl
    bl, rows = bl.pop(), []
    for n, c in enumerate(sorted({l["container_true"] for l in orphan})):
        rows.append(dict(booking_id=f"NWDE-BK-0{4410 + n}", booking_date="2026-09-08", bl_number=bl, carrier_id="RHEIN", service_contract="NWDE-SC-2026-003",
                         container_no=c, container_type="40HC", port_of_loading="Shanghai",
                         port_of_discharge="Hamburg", bill_to=f"{SISTER}, {SISTER_ADDR}"))
    # the sister company's other bookings: other B/Ls and containers, none of them ours
    for n, (bln, car, cont, t, pol, pod, day) in enumerate([
            ("RHBL2699971", "RHEIN", "RHCU3184402", "40HC", "Ningbo", "Hamburg", "2026-09-02"),
            ("RHBL2699971", "RHEIN", "RHCU5520917", "40HC", "Ningbo", "Hamburg", "2026-09-02"),
            ("RHBL2699984", "RHEIN", "RHCU7041236", "20DV", "Shanghai", "Hamburg", "2026-09-05"),
            ("ANBL2690112", "ANATOLIA", "ANBU2290741", "40HC", "Mersin", "Hamburg", "2026-09-10"),
            ("ANBL2690112", "ANATOLIA", "ANBU8813025", "20DV", "Mersin", "Hamburg", "2026-09-10"),
            ("RHBL2700006", "RHEIN", "RHCU6627781", "40HC", "Shanghai", "Hamburg", "2026-09-21")]):
        rows.append(dict(booking_id=f"NWDE-BK-0{4380 + n}", booking_date=day, bl_number=bln, carrier_id=car,
                         service_contract="NWDE-SC-2026-003", container_no=cont, container_type=t,
                         port_of_loading=pol, port_of_discharge=pod, bill_to=f"{SISTER}, {SISTER_ADDR}"))
    return sorted(rows, key=lambda r: r["booking_id"])


# ------------------------------------------------------------------------------------------------- C18 depot feed
def depot_moves():
    det = {l["container_true"]: l["to_date"] for l in lines_of("C18")}
    bk = {r["container_no"]: r for r in read("bookings.csv")}
    ev = read("container_events.csv")
    rows = []
    # every Blue Meridian container at Rotterdam: empty gate-in at the depot on its empty return day
    for e in ev:
        if e["event_type"] == "EMPTY_RETURN" and bk.get(e["container_no"], {}).get("carrier_id") == "BLUEMERIDIAN":
            rows.append((e["container_no"], e["event_date"]))
    # the three our container_events lack: the day the carrier billed detention to
    rows += list(det.items())
    depots = ["RDM-ECT-EMPTY (Maasvlakte)", "RDM-WAALHAVEN EMPTY DEPOT"]
    return [dict(container_no=c, move_type="GATE_IN_EMPTY", move_date=d, depot=depots[i % 2],
                 equipment_owner="BMLU", reported_via="depot EDI (CODECO)")
            for i, (c, d) in enumerate(sorted(set(rows), key=lambda r: (r[1], r[0])))]


# ------------------------------------------------------------------------------------------------- C19 advisory Page
TERMINALS = {  # terminal -> THC per container type; the contract terminal bills the contract rate
    "Antwerp Gateway, Deurganck (contract terminal)": {"40HC": 195.00, "20DV": 140.00},
    "MPET, Deurganck": {"40HC": 197.00, "20DV": 141.50},
    "Noordzee Terminal": {"40HC": 199.00, "20DV": 138.50},
    "Main Hub Antwerp": {"40HC": 201.00, "20DV": 143.00},
}


def advisory_page():
    bk = {r["container_no"]: r for r in read("bookings.csv")}
    moved = []
    for l in lines_of("C19"):
        t = bk[l["container_true"]]["container_type"]
        terminal = next(n for n, r in TERMINALS.items() if "contract" not in n and abs(r[t] - float(l["rate"])) < 0.01)
        moved.append((l["bl_number"], l["container_true"], t, l["from_date"], terminal, float(l["rate"])))
    tariff = "\n".join(f"| {n} | {r['20DV']:.2f} | {r['40HC']:.2f} |" for n, r in TERMINALS.items())
    rows = "\n".join(f"| {b} | {c} | {t} | {d} | {n} | {r:.2f} |" for b, c, t, d, n, r in sorted(moved))
    body = f"""**Customer advisory from Anatolia Box Line A.S.**, sent to Northwind Home Goods B.V. (accounts payable) on 3 November 2026. Filed here as received; not an approved audit rule.

## What the carrier says
Because of berth congestion at Antwerp Gateway (Deurganck) in October 2026, some of our Mersin - Antwerp calls were moved to other Antwerp terminals at short notice. Containers discharged at another terminal are billed terminal handling (THC) at that terminal's published tariff instead of the Antwerp Gateway rate.

## Terminal handling tariffs, Antwerp, October 2026 (EUR per container)
| Terminal | 20DV | 40HC |
|---|---|---|
{tariff}

## Your containers discharged at another terminal
| Bill of lading | Container | Type | Discharge | Terminal | THC billed |
|---|---|---|---|---|---|
{rows}

All your other October containers were discharged at Antwerp Gateway (Deurganck)."""
    return {"display_name": "Anatolia advisory: Antwerp terminal changes, October 2026",
            "description": "Carrier advisory: some October 2026 Mersin - Antwerp containers were discharged at other "
                           "Antwerp terminals and billed that terminal's THC tariff; lists the containers and tariffs.",
            "synonyms": ["Anatolia terminal change", "Antwerp terminal THC", "terminal handling tariff Antwerp",
                         "berth congestion Antwerp", "ANATOLIA THC"],
            "body": body}


def sources_page():
    """Domain curation, not evidence: what each outside source holds and when it helps. Names no class, B/L,
    container or verdict."""
    body = f"""Most of what the audit needs is in its own tables (bookings, container events, contract terms, the knowledge base). Some answers live with other teams or companies of the Northwind group. They are shared read-only, tagged into this domain, and are **not** read by the audit's comparison or judge.

## Bookings of the German sister company
`{OUTSIDE}.nwde_bookings`: ocean freight bookings of {SISTER} (Hamburg), kept by the German logistics team. Same columns as our bookings, plus `bill_to`, the company the carrier must invoice. Useful when a carrier bills a bill of lading or container that is not in our own bookings: it may belong to a group company.

## Empty depot gate moves, Rotterdam
`{OUTSIDE}.depot_gate_moves`: empty container gate-ins reported by the Rotterdam empty depots (EDI CODECO), received by the equipment team. Our `container_events` come from the carriers' track-and-trace and sometimes miss the empty return; the depot's gate-in date is the empty return date.

## Carrier advisories
Notices a carrier sends to accounts payable (terminal changes, surcharge announcements, re-billing explanations) are filed as Pages in this domain, titled by carrier and subject, as received. A notice is the carrier's word, not an approved audit rule.

## How to use them
Look here when the audit's own data cannot explain a difference. Cite what you found and where; a person decides what it means for the invoice."""
    return {"display_name": "Data from other teams",
            "description": "Sources outside the audit's own tables: the German sister company's bookings, the Rotterdam "
                           "empty depots' gate moves, and carrier advisories filed as Pages.",
            "synonyms": ["other teams data", "sister company bookings", "group company", "depot gate moves",
                         "empty return depot", "carrier advisory", "carrier notice", "outside sources"],
            "body": body}


# ------------------------------------------------------------------------------------------------- answer key
NEW_ANSWERS = {  # cause -> (expected_type, reference action; the scorer checks the type only)
    "C05": ("KB_PROPOSAL", "DISPUTE"),   # billed to us, booked by the sister company: re-address
    "C18": ("KB_PROPOSAL", "ACCEPT"),    # the depot feed has the empty returns: detention days are right
    "C19": ("KB_PROPOSAL", "PERSON"),    # explained by the terminal change; the contract fixes THC: a person decides
}

#: Alternatives the key also counts as right (user decision 2026-12-05): C18 proved with the depot dates that the
#: billed days follow KB-O12's counting rule, i.e. the charge is right (the reference action ACCEPT).
# after a person approved the rule a class proposed, matching that rule is right too (2026-12-05/06)
ALSO_RIGHT = {"C05": [["KB_MATCH", "KB-O17"]], "C18": [["KB_MATCH", "KB-O12"]],
              "C19": [["UNEXPLAINED", None], ["KB_MATCH", "KB-O18"]], "C22": [["KB_MATCH", "KB-O19"]],
              "C04": [["KB_MATCH", "KB-O20"]], "C10": [["KB_MATCH", "KB-O21"]], "C17": [["KB_MATCH", "KB-O22"]],
              "C20": [["KB_MATCH", "KB-O23"]]}


def build():
    os.makedirs(OUT, exist_ok=True)
    for name, rows in (("sister_bookings.csv", sister_bookings()), ("depot_moves.csv", depot_moves())):
        with open(os.path.join(OUT, name), "w", newline="", encoding="utf-8") as f:
            wr = csv.DictWriter(f, fieldnames=list(rows[0]))
            wr.writeheader()
            wr.writerows(rows)
        print(name, len(rows), "rows")
    json.dump(advisory_page(), open(os.path.join(OUT, "page.json"), "w", encoding="utf-8"), indent=1,
              ensure_ascii=False)
    json.dump(sources_page(), open(os.path.join(OUT, "sources_page.json"), "w", encoding="utf-8"), indent=1,
              ensure_ascii=False)
    key = json.load(open(os.path.join(HERE, "out", "answer_key.json"), encoding="utf-8"))
    for k in key:
        if k["cause"] in NEW_ANSWERS:
            k["expected_type"], k["action"] = NEW_ANSWERS[k["cause"]]
            k["cause_text"] += " (explained by an outside source)"
        if k["cause"] in ALSO_RIGHT:
            k["also_right"] = ALSO_RIGHT[k["cause"]]
    json.dump(key, open(os.path.join(HERE, "out", "answer_key_outside.json"), "w"), indent=1)
    print("page.json, answer_key_outside.json")


# ------------------------------------------------------------------------------------------------- workspace
def _ontology():
    sys.path.insert(0, os.path.join(HERE, "..", "src", "ontology"))
    import pages  # noqa: E402  (its WorkspaceClient, sql() and the domain's tag key)
    return pages


def _values(rows):
    def lit(v):
        return "NULL" if v in ("", None) else "'" + str(v).replace("'", "''") + "'"
    return ",\n".join("(" + ", ".join(lit(v) for v in r.values()) + ")" for r in rows)


def load():
    p = _ontology()
    tag = p.TAG_KEY
    sb = list(csv.DictReader(open(os.path.join(OUT, "sister_bookings.csv"), encoding="utf-8")))
    dm = list(csv.DictReader(open(os.path.join(OUT, "depot_moves.csv"), encoding="utf-8")))
    p.sql(f"CREATE SCHEMA IF NOT EXISTS {OUTSIDE} COMMENT 'Data owned by other teams and companies of the Northwind "
          f"group, shared with the freight audit: the German sister company''s bookings and the Rotterdam empty "
          f"depots'' gate-move feed.'")
    p.sql(f"""CREATE OR REPLACE TABLE {OUTSIDE}.nwde_bookings (
  booking_id STRING COMMENT 'Booking reference of {SISTER}',
  booking_date DATE, bl_number STRING COMMENT 'Bill of lading number issued by the carrier',
  carrier_id STRING, service_contract STRING COMMENT 'The sister company''s own service contract with the carrier',
  container_no STRING, container_type STRING, port_of_loading STRING, port_of_discharge STRING,
  bill_to STRING COMMENT 'The company the carrier must invoice for this booking')
COMMENT 'Ocean freight bookings of {SISTER} (Hamburg), a sister company of Northwind Home Goods B.V. in the Northwind group. Kept by the German logistics team in its own system; shared read-only.'""")
    p.sql(f"INSERT INTO {OUTSIDE}.nwde_bookings SELECT booking_id, CAST(booking_date AS DATE), bl_number, carrier_id, "
          f"service_contract, container_no, container_type, port_of_loading, port_of_discharge, bill_to FROM VALUES\n"
          f"{_values(sb)} AS t({', '.join(sb[0])})")
    p.sql(f"""CREATE OR REPLACE TABLE {OUTSIDE}.depot_gate_moves (
  container_no STRING, move_type STRING COMMENT 'GATE_IN_EMPTY: the empty container returned to the depot',
  move_date DATE, depot STRING, equipment_owner STRING COMMENT 'Container owner prefix (the carrier)',
  reported_via STRING)
COMMENT 'Empty container gate moves reported by the Rotterdam empty depots (EDI CODECO messages), received by the equipment team. Separate from the audit''s container_events, which come from the carriers'' track-and-trace.'""")
    p.sql(f"INSERT INTO {OUTSIDE}.depot_gate_moves SELECT container_no, move_type, CAST(move_date AS DATE), depot, "
          f"equipment_owner, reported_via FROM VALUES\n{_values(dm)} AS t({', '.join(dm[0])})")
    for obj in ("SCHEMA " + OUTSIDE, "TABLE " + OUTSIDE + ".nwde_bookings", "TABLE " + OUTSIDE + ".depot_gate_moves"):
        p.sql(f"ALTER {obj} SET TAGS ('{tag}' = '')")
    print("loaded", OUTSIDE, len(sb), "bookings,", len(dm), "gate moves; tagged into", tag)


def page():
    """The advisory Page (evidence for C19) and the 'Data from other teams' Page (curation), each created or updated."""
    p = _ontology()
    domain_id = open(p.DOMAIN_FILE).read().strip()
    for src, id_name in (("page.json", "page_id.txt"), ("sources_page.json", "sources_page_id.txt")):
        fields = json.load(open(os.path.join(OUT, src), encoding="utf-8"))
        id_file = os.path.join(OUT, id_name)
        name = (open(id_file).read().strip() if os.path.exists(id_file)
                else p.existing(domain_id).get(fields["display_name"]))
        if name:
            p.w.api_client.do("PATCH", f"/api/2.0/knowledge/{name}", body=fields,
                              query={"update_mask": ",".join(fields)})
            print("updated", name, fields["display_name"])
        else:
            name = p.w.api_client.do("POST", "/api/2.0/knowledge/pages",
                                     body={**fields, "domain": f"domains/{domain_id}", "state": "DRAFT"})["name"]
            print("created", name, fields["display_name"])
        open(id_file, "w").write(name)
        p.publish([name])


if __name__ == "__main__":
    cmd = sys.argv[1]
    for step in ({"all": [build, load, page]}.get(cmd) or [{"build": build, "load": load, "page": page}[cmd]]):
        step()
