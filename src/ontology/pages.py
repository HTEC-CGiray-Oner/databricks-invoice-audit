"""Domain and Knowledge Pages for the ocean freight audit case, generated from the case's approved reference data.

Three levels in one domain ("Ocean Freight Audit"):
  hub (1)        How a carrier invoice is audited: the four verdicts, the decision order, accept vs dispute
  concepts (12)  The terms the audit uses (demurrage vs detention, free time, the charge items, keys, the 30-day rule)
  causes (n)     One per APPROVED knowledge-base entry, titled by its title, the entry key as a synonym, with a
                 query that shows the classes it may explain. Rejected entries get no Page.

No leaks: Pages carry only what every design (judge, agents, Genie) can already read: the charge catalogue, the
approved knowledge base, the value map's mapped wordings and the contract. Never the unmapped wordings or causes
without an approved entry: finding those is the test. Pages are regenerated from the tables, never edited by hand.

Approved value map rows reach the Pages two ways: each carrier wording becomes a synonym of the concept Page of the
item it means (DEM -> Demurrage, BAF -> Freight and surcharge items, ...), so a question in the carrier's words finds
the right Page; and the Value map Page lists every approved mapping per carrier. A wording a person has approved is
no longer a leak; one that is still unmapped is.

  python pages.py domain           -> creates the domain if missing and tags the schema into it (domain_id.txt)
  python pages.py build            -> pages.json (review it; reads the tables, sends nothing)
  python pages.py load             -> creates missing Pages as DRAFT, updates existing ones (page_ids.json)
  python pages.py publish          -> sets every Page in page_ids.json to PUBLISHED
  python pages.py sync             -> build + load + publish in one go, finding existing Pages by name in the domain;
                                      what the logistics_pages job runs after an approval (resources/logistics_pages.job.yml)
"""
import json
import os
import sys
import tempfile

from databricks.sdk import WorkspaceClient

# serverless jobs run the file without __file__; their working directory is the file's folder
HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else os.getcwd()
PAGES, IDS, DOMAIN_FILE = (os.path.join(HERE, f) for f in ("pages.json", "page_ids.json", "domain_id.txt"))
PROFILE = os.environ.get("DATABRICKS_CONFIG_PROFILE", "westeurope-poc")  # SETUP.md
WAREHOUSE = os.environ.get("LOGISTICS_WAREHOUSE_ID", "75c91e4a5d3122e2")
SCHEMA = "poc_workspace.sbx_cihan_giray_oner_logistics"
DOMAIN = {"display_name": "Ocean Freight Audit",
          "subtitle": "Carrier invoices checked against bookings, container events and service contracts",
          "description": "Every carrier invoice is compared with what the shipper expects from its own bookings, "
                         "container events and service contracts. Differences are grouped into classes, and each "
                         "class gets one of four verdicts. The Pages here explain the terms and the known causes."}
TAG_KEY = DOMAIN["display_name"]
DOMAIN["tag_key"] = TAG_KEY  # the Unity Catalog tag key that puts an asset into the domain
IN_JOB = bool(os.environ.get("DATABRICKS_RUNTIME_VERSION"))
if IN_JOB:  # in a job, pages.json goes to a temp dir, not into the bundle's synced files
    PAGES = os.path.join(tempfile.gettempdir(), "pages.json")
w = WorkspaceClient() if IN_JOB else WorkspaceClient(profile=PROFILE)


def sql(statement):
    r = w.statement_execution.execute_statement(statement=statement, warehouse_id=WAREHOUSE, wait_timeout="50s")
    if r.status.state.value != "SUCCEEDED":
        raise RuntimeError(f"{r.status.state}: {r.status.error}")
    cols = [c.name for c in r.manifest.schema.columns] if r.manifest and r.manifest.schema else []
    return [dict(zip(cols, row)) for row in (r.result.data_array or [])] if r.result else []


T = {n: f"{SCHEMA}.{n}" for n in ("gold_difference_classes", "gold_differences", "gold_expected_charges",
                                  "gold_billed_charges", "contract_terms", "knowledge_base", "charge_catalogue",
                                  "value_map", "bookings", "container_events", "gold_invoice_check")}

# ------------------------------------------------------------------------------------------------- hub and concepts
HUB = {
    "key": "hub",
    "display_name": "How a carrier invoice is audited",
    "description": "The four verdicts a class of differences can get, the order to decide in, and when a charge is "
                   "accepted or disputed.",
    "synonyms": ["audit an invoice", "why is this charge different", "explain a difference", "freight audit",
                 "invoice check", "verdict"],
    "body": f"""Each carrier invoice line is compared with the charge the shipper expects from its own data: the booking, the container events and the approved contract terms. Differences that look the same are grouped into a **difference class** (`{T['gold_difference_classes']}`), and every class gets exactly one verdict, resting on evidence seen in query results.

## The four verdicts
- **Known cause:** an approved knowledge-base entry explains the class; name the entry. Its action says whether the charge is **accepted** or **disputed** with the carrier.
- **New value mapping:** the carrier's wording or code means exactly one item or code we already have, and the value map lacks it; name our item or code.
- **New knowledge-base entry:** no entry applies, but a systematic rule explains the class; describe it so a person can approve it.
- **Cannot explain:** nothing seen explains it; a person decides.

## Decide in this order
1. Read the class row: scope (row presence, unmapped wording or field value), carrier, charge item, values, counts, money at stake.
2. Row presence (expected only, billed only, duplicate, orphan): compare the class with matched charges; check the events and the contract.
3. Unmapped wording: which expected charge on the same container is uncovered (`paired_expected_items`)? Does the wording mean that item, judged by the item's definition and the container's events?
4. Field values: does an approved entry's rule match the values in full? A similar title or the same item alone is not enough.
5. A few scattered findings with unrelated values: cannot explain.

## Never
- Assign fault from a difference alone: incomplete data on our side (for example a missing event) is a reason to say *cannot explain*, not to dispute.
- Cite a rejected entry.

See the concept Pages for the terms and one Page per approved known cause.""",
}

CONCEPTS = [
    ("concept_class", "Difference class",
     "A group of differences that look the same, the unit that gets a verdict.",
     ["class", "difference pattern", "class_id", "finding"],
     f"""A difference class groups invoice lines that differ from what the shipper expects in the same way: the same kind of missing or extra charge, the same carrier wording that is not mapped yet, or the same field differing for the same carrier and charge item.

- Classes: `{T['gold_difference_classes']}` (one row per class: `scope_level`, `category`, `carrier_id`, `item`, `field_name`, `expected_value` / `billed_value`, `finding_count`, `amount_at_stake`, `matched_count`, samples).
- Findings: `{T['gold_differences']}` (one row per line or expected charge).
- `matched_count` is the population of matched charges of the same carrier and item: an explanation must not also describe them."""),
    ("concept_sides", "Expected and billed charges",
     "The two sides of the comparison: what the shipper expects, and what the carrier billed.",
     ["expected", "billed", "invoice line", "expected charge", "two sides"],
     f"""- **Expected** (`{T['gold_expected_charges']}`): computed by the shipper from its own data, never read from a carrier document: bookings (`{T['bookings']}`), container events (`{T['container_events']}`) and the approved contract terms (`{T['contract_terms']}`). One uniform rule for every carrier: calendar days, free time from the day after discharge or gate-out, the flat or first-tier rate.
- **Billed** (`{T['gold_billed_charges']}`): the carrier's invoice lines, read from PDFs, scans or XML e-invoices, with the carrier's wording mapped to a charge item by the value map.

Keys: container + charge item; bill of lading + charge item for charges billed per bill of lading."""),
    ("concept_demurrage", "Demurrage",
     "Charge for a full container kept inside the port terminal after its free time.",
     ["DEM", "demurrage", "terminal storage", "inside the terminal"],
     """**Demurrage** is charged per day for a **full container still inside the discharge terminal** after its free time: counted from discharge until the full container leaves the terminal (gate-out full).

Not to be confused with **detention**, which runs **after** gate-out, while the container is outside the terminal with the customer. The container's events tell which applies: days between discharge and gate-out are demurrage days; days between gate-out and empty return are detention days."""),
    ("concept_detention", "Detention",
     "Charge for a container kept outside the terminal, with the customer, after its free time.",
     ["DET", "detention", "outside the terminal", "container use"],
     """**Detention** is charged per day for a container kept **outside the terminal** after its free time: counted from full gate-out until the empty container is returned to the depot.

Not to be confused with **demurrage**, which runs **before** gate-out, while the full container is inside the terminal. The container's events tell which applies."""),
    ("concept_free_time", "Free time and chargeable days",
     "The days without demurrage or detention, and how chargeable days are counted.",
     ["free time", "free days", "chargeable day", "day count"],
     f"""Free time is the number of calendar days with no demurrage or detention, set per carrier and container type in the contract (`{T['contract_terms']}`, `free_days`). The contract's general rule: free time starts the day after discharge (demurrage) or after full gate-out (detention); the day of gate-out or empty return counts as a chargeable day. A Carrier Schedule may state an exception, and a carrier's public tariff applies only where the contract is silent."""),
    ("concept_charges", "Freight and surcharge items",
     "Ocean freight, bunker adjustment factor, EU emissions surcharge and the other per-container charges.",
     ["BOF", "ocean freight", "BAF", "bunker", "LSS", "ETS", "emissions surcharge", "surcharge"],
     f"""Charge items are defined in the charge catalogue (`{T['charge_catalogue']}`); only items the contract lists are payable.
- **BOF** basic ocean freight, per container, fixed for the contract term.
- **BAF** bunker adjustment factor, per container, revised each quarter; the low sulphur surcharge (**LSS**) is included in it and never billed separately.
- **ETS** EU emissions surcharge, per container, revised each quarter.
- **CAF** currency adjustment factor: not applicable to the EUR contracts.
- Any other surcharge (peak season, congestion, emergency) is payable only if agreed in writing beforehand."""),
    ("concept_local_charges", "Local charges at the port of discharge",
     "Terminal handling, port security and the documentation fee.",
     ["THC", "terminal handling", "ISPS", "security fee", "DOF", "documentation fee", "local charges"],
     f"""- **THC** destination terminal handling, per container, at the rate valid on the date of discharge (`valid_from` / `valid_to` in `{T['contract_terms']}`).
- **ISPS** port security fee, per container.
- **DOF** documentation fee, **per bill of lading**, not per container."""),
    ("concept_keys", "Bill of lading and container number",
     "The identifiers that pair a billed line with an expected charge.",
     ["bill of lading", "B/L", "container number", "check digit", "near key"],
     """- **Bill of lading (B/L):** the transport document of a shipment; one B/L covers one or more containers.
- **Container number:** a 4-letter owner code, a 6-digit serial and a check digit (11 characters). A billed number that matches one of our containers on the same B/L in every character but the last is paired with it as a **near key**; the class then shows the difference in `container_no`."""),
    ("concept_value_map", "Value map",
     "Approved translations from a carrier's wording or code to our charge item or code.",
     ["value map", "mapping", "carrier wording", "charge wording", "translation"],
     f"""Each carrier names charges in its own words and language. The value map (`{T['value_map']}`) says, per carrier, which charge item each approved wording means (map type CHARGE), and which standard container type each code means (map type CONTAINER_TYPE). A wording or code without an entry stays unmapped and becomes a class of its own; the verdict for it is a new value mapping only when it means exactly one of our items or codes."""),
    ("concept_contract", "Service contract and minimum quantity",
     "The agreement with each carrier: rates, free time, surcharges, invoicing rules and the volume commitment.",
     ["service contract", "contract", "MQC", "minimum quantity commitment", "liquidated damages", "tariff"],
     f"""Each carrier has a Carrier Schedule under the shipper's master service contract: port pair, minimum quantity commitment (MQC, in FEU, with liquidated damages for a shortfall), ocean freight, surcharges, local charges, free time and daily rates by container type, plus the carrier's special clauses. The contract prevails over the carrier's published tariff. The approved terms are in `{T['contract_terms']}`."""),
    ("concept_invoicing", "Invoicing within 30 days",
     "Demurrage and detention must be invoiced within 30 calendar days after the charge last accrued.",
     ["30 days", "late invoice", "invoice deadline", "invoicing rule", "timeliness"],
     """The contract (clause 11.2), in line with the US maritime regulator's billing rule, requires demurrage and detention to be invoiced within 30 calendar days after the charge last accrued; charges invoiced later are not payable. The comparison checks it on every demurrage and detention line (`field_name = 'invoice_within_30_days'`)."""),
    ("concept_quality", "Invoice reading and quality check",
     "How invoices are read (PDF, scan, XML) and how each is checked against its printed total.",
     ["parse", "scan", "OCR", "e-invoice", "XML", "quality check", "printed total"],
     f"""Invoices arrive as PDFs, scans or XML e-invoices. PDFs and scans are read with a document parser (OCR for scans); XML is read without AI. Every invoice is checked: its lines must add up to the total it prints, per currency (`{T['gold_invoice_check']}`). A failed check sends the file to a person before its lines are trusted."""),
]


def concept_pages():
    return [{"key": k, "display_name": n, "description": d, "synonyms": s, "body": b} for k, n, d, s, b in CONCEPTS]


# The concept Page each charge item belongs to; an approved carrier wording for the item becomes a synonym there.
ITEM_CONCEPT = {"DEM": "concept_demurrage", "DET": "concept_detention",
                "THC": "concept_local_charges", "ISPS": "concept_local_charges", "DOF": "concept_local_charges",
                "BOF": "concept_charges", "BAF": "concept_charges", "LSS": "concept_charges", "ETS": "concept_charges",
                "CAF": "concept_charges", "PSS": "concept_charges", "PCS": "concept_charges", "CLN": "concept_charges"}


def add_value_map(pages, vm):
    """Approved value map rows: wordings as synonyms of their item's concept Page (container type codes on the Value
    map Page), and the full list on the Value map Page. A row whose wording is the code itself adds nothing."""
    by_key = {p["key"]: p for p in pages}
    rows = []
    for r in vm:
        if r["carrier_value"].upper() == r["standard_value"].upper():
            continue
        rows.append(f"| {r['carrier_id']} | {r['map_type'].replace('_', ' ').lower()} | {r['carrier_value']} | "
                    f"{r['standard_value']} |")
        page = by_key.get(ITEM_CONCEPT.get(r["standard_value"]) if r["map_type"] == "CHARGE" else "concept_value_map")
        if page and r["carrier_value"].upper() not in (x.upper() for x in page["synonyms"]):
            page["synonyms"] = page["synonyms"] + [r["carrier_value"]]
    if rows:
        vmp = by_key["concept_value_map"]
        vmp["body"] += ("\n\n## Approved mappings\n| Carrier | Type | Carrier wording or code | Our item or code |\n"
                        "|---|---|---|---|\n" + "\n".join(rows))


# ------------------------------------------------------------------------------------------------- cause pages
def _scope(e):
    parts = [f"carrier **{e['scope_carrier']}**" if e["scope_carrier"] else "any carrier",
             f"charge item **{e['scope_item']}**" if e["scope_item"] else "any charge item"]
    if e["scope_field_or_category"]:
        f = e["scope_field_or_category"]
        parts.append(f"{'category' if f.isupper() else 'field'} **{f}**")
    return ", ".join(parts)


def _query(e):
    where = []
    if e["scope_carrier"]:
        where.append(f"carrier_id = '{e['scope_carrier']}'")
    if e["scope_item"]:
        where.append(f"array_contains(items, '{e['scope_item']}')")
    f = e["scope_field_or_category"]
    if f:
        where.append(f"category = '{f}'" if f.isupper() else f"field_name = '{f}'")
    return (f"SELECT class_label, finding_count, matched_count, amount_at_stake, sample_value_pairs\n"
            f"FROM {T['gold_difference_classes']}\nWHERE " + ("\n  AND ".join(where) or "true"))


def cause_page(e):
    c = json.loads(e["criterion"] or "{}")
    body = [f"**Known cause** ({e['entry_key']}), approved. Action when it explains a class: "
            f"**{'accept the charge' if e['action'] == 'ACCEPT' else 'dispute the charge with the carrier'}**.",
            "## What happens", e["explanation"],
            "## Where it applies", f"Scope: {_scope(e)}."]
    if c.get("kind") == "value_pattern":
        body += ["## Values it covers", f"The billed value matches `{c['billed_regex']}` and the expected value "
                                       f"matches `{c['expected_regex']}`, each in full."]
    elif c.get("kind") == "attribute_condition":
        body += ["## Records it covers", f"Charges where `{c['attribute']}` is between {c['between'][0]} and "
                                        f"{c['between'][1]}."]
    else:
        body += ["## How to use it", "A note without a rule: cite it only when the class's records show what it "
                                     "says, not because the title or the charge item looks similar."]
    body += ["## Classes it may explain", "```sql\n" + _query(e) + "\n```",
             f"Related: [How a carrier invoice is audited] and the concept Pages for the terms it uses."]
    syn = [e["entry_key"]] + [x for x in (e["scope_item"], e["scope_field_or_category"]) if x]
    return {"key": e["entry_key"], "display_name": e["title"],
            "description": e["explanation"][:240], "synonyms": syn, "body": "\n\n".join(body)}


# ------------------------------------------------------------------------------------------------- commands
def build():
    kb = sql(f"SELECT * FROM {T['knowledge_base']} WHERE status = 'APPROVED' ORDER BY entry_key")
    vm = sql(f"SELECT * FROM {T['value_map']} ORDER BY map_type, carrier_id, carrier_value")
    pages = [HUB] + concept_pages() + [cause_page(e) for e in kb]
    add_value_map(pages, vm)
    names = [p["display_name"] for p in pages]
    assert len(names) == len(set(names)), "display names must be unique in a domain"
    # The planted wordings and codes stay off the Pages until a person approves them in the value map.
    approved = {r["carrier_value"].upper() for r in vm}
    leaks = [x for x in ("DEMURAJ", "STANDGELD", "SURESTARIES", "KONTEYNER GECIKME", "45G1", "22G1",
                         "EMERGENCY BUNKER SURCHARGE") if x not in approved]
    for p in pages:
        text = json.dumps(p).upper()
        bad = [x for x in leaks if x in text]
        assert not bad, f"page {p['key']} would leak {bad}"
    json.dump(pages, open(PAGES, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    print(f"{len(pages)} pages -> {PAGES}: 1 hub, {len(CONCEPTS)} concepts, {len(kb)} causes")


def domain():
    # A domain is keyed by a governed tag: create its tag policy first (as the UI does).
    from databricks.sdk.service.tags import TagPolicy
    if not any(t.tag_key == TAG_KEY for t in w.tag_policies.list_tag_policies()):
        w.tag_policies.create_tag_policy(tag_policy=TagPolicy(tag_key=TAG_KEY, description=DOMAIN["description"]))
        print("tag policy created", TAG_KEY)
    found = [d for d in w.api_client.do("GET", "/api/2.0/domains").get("domains", [])
             if d.get("display_name") == DOMAIN["display_name"] or d.get("tag_key") == TAG_KEY]
    d = found[0] if found else w.api_client.do("POST", "/api/2.0/domains", body=DOMAIN)
    open(DOMAIN_FILE, "w").write(d["domain_id"])
    print("domain", d["domain_id"], d.get("tag_key"), "(existing)" if found else "(created)")
    sql(f"ALTER SCHEMA {SCHEMA} SET TAGS ('{d.get('tag_key') or TAG_KEY}' = '')")
    print("tagged", SCHEMA)


def existing(domain_id):
    """display_name -> Page name, for the Pages already in the domain."""
    found, token = {}, None
    while True:
        q = {"page_size": 100, "filter": f'domain="domains/{domain_id}"', **({"page_token": token} if token else {})}
        r = w.api_client.do("GET", "/api/2.0/knowledge/pages", query=q)
        found.update({p["display_name"]: p["name"] for p in r.get("pages", [])})
        token = r.get("next_page_token")
        if not token:
            return found


def load():
    """Creates missing Pages as DRAFT and updates existing ones (found by key or by name); returns the Pages it touched."""
    domain_id = open(DOMAIN_FILE).read().strip()
    ids = json.load(open(IDS)) if os.path.exists(IDS) else {}
    by_name = existing(domain_id)
    built = json.load(open(PAGES, encoding="utf-8"))
    touched = []
    for p in built:
        fields = {k: p[k] for k in ("display_name", "description", "synonyms", "body")}
        if p["key"] not in ids and p["display_name"] in by_name:
            ids[p["key"]] = by_name[p["display_name"]]
        if p["key"] in ids:
            w.api_client.do("PATCH", f"/api/2.0/knowledge/{ids[p['key']]}", body=fields,
                            query={"update_mask": ",".join(fields)})
            print("updated", ids[p["key"]], p["display_name"])
        else:
            r = w.api_client.do("POST", "/api/2.0/knowledge/pages",
                                body={**fields, "domain": f"domains/{domain_id}", "state": "DRAFT"})
            ids[p["key"]] = r["name"]
            if not IN_JOB:
                json.dump(ids, open(IDS, "w"), indent=1)  # after each create, so a failed run can resume
            print("created", r["name"], p["display_name"])
        touched.append(ids[p["key"]])
    names = {p["display_name"] for p in built}
    for name in sorted(set(by_name) - names):  # e.g. an entry no longer APPROVED: a person decides, never deleted here
        print("WARNING: Page not in this build, left as it is:", by_name[name], name)
    return touched


def publish(names=None):
    for name in names or json.load(open(IDS)).values():
        w.api_client.do("PATCH", f"/api/2.0/knowledge/{name}", body={"state": "PUBLISHED"},
                        query={"update_mask": "state"})
        print("published", name)


def sync():
    build()
    publish(load())


if __name__ == "__main__":
    {"domain": domain, "build": build, "load": load, "publish": publish, "sync": sync}[sys.argv[1]]()
