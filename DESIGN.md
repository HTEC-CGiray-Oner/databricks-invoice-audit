# Ocean freight invoice audit: design (draft for review)

The shipper is the **controller**. It checks each carrier invoice against what its own system already holds:
bookings, container events, the agreed contract and its charge catalogue. Only the carrier's documents are parsed.
The result is a class table in today's shape, so the judge and the three agent designs (Native, LangChain, Genie)
run on it unchanged.

All names are invented: shipper "Northwind Home Goods", carriers "Anatolia Box Line" (invoices partly in Turkish),
"Rhein Container Lines" (partly German), "Blue Meridian Shipping" (English, French).

## 1. Sources

| Source | Form | Owner | Used for |
|---|---|---|---|
| Carrier invoices | PDF, parsed | carrier | the BILLED side |
| Bookings and containers | table | shipper | is this container ours, on this bill of lading? |
| Container events (discharge, gate-out, empty return) | table | shipper (received from carriers/terminals) | days the container really stayed |
| Contract | PDF, read once into a terms table, checked by a person | shipper | free days, daily rates, allowed charges |
| Charge catalogue | table | shipper | our charge items with a definition each (DEM, DET, THC, BAF, ...) |
| Value map | table | shipper | approved carrier + wording -> charge item, per carrier |
| Knowledge base | table | shipper | approved / rejected rules, each with an action: ACCEPT or DISPUTE |

## 2. Steps (one Lakeflow pipeline: bronze, silver, gold)

| # | Layer | Step | How |
|---|---|---|---|
| 1 | bronze | Read each invoice once, by the router below (Auto Loader: only new files) | `bronze_documents` (ai_parse_document), `bronze_einvoices` (XML, no AI), `bronze_contract_documents` |
| 2 | silver | Invoice header: number, date, carrier, contract | `silver_invoice_headers`: `ai_extract` on the header text, once per file; XML without AI (its total as a field) |
| 3 | silver | What each table column means (headings differ per carrier and language) | `silver_table_columns`: one `ai_extract` per table that sees all its headings at once and returns which column holds each field, once per file |
| 4 | silver | One row per charge line, both routes in one shape; TOTAL rows dropped; a trailing minus (`111.92-`) is a credit | `silver_charge_lines` (no AI; cells read by column meaning) |
| 5 | silver | Contract tables -> terms, proposed for a person to check | `silver_contract_terms_proposed`; approved into `contract_terms` by `src/setup/03_approve_contract_terms.sql` |
| 6 | gold | EXPECTED side | `gold_expected_charges`: bookings + events + approved terms (e.g. demurrage days = gate-out - discharge - free days) |
| 7 | gold | Billed side in our terms: value map, near keys, match keys, repeated keys | `gold_billed_charges` (no AI) |
| 8 | gold | Differences | `gold_differences`: missing on one side, duplicate, orphan, unmapped wording (paired with the uncovered expected charge on its container), field values |
| 9 | gold | Class table | `gold_difference_classes`: today's shape, plus `amount_at_stake`, `matched_count` |
| 10 | gold | Quality check per invoice | `gold_invoice_check`: lines vs printed total per currency (expectation `totals_match`); PDF totals read here by rule (an amount after TOTAL or AMOUNT DUE), so a corrected rule re-applies on refresh |
| 11 | — | Judge (step 8 of the plan) | `src/judge/`, see "The judge" below: KB judge and code judge, `ai_query`, today's guard |
| 12 | — | Agents | Native, LangChain, Genie on the judge's leftovers |

### Router: how each incoming file is read

| Incoming file | Method | AI |
|---|---|---|
| Digital PDF (text layer) | `ai_parse_document` | yes |
| Scanned PDF, JPG/PNG/TIFF | `ai_parse_document` (OCR inside), then the quality check | yes |
| Scan that fails the quality check | `ai_query` with a vision-capable model on the page image, line items as JSON | yes, last resort |
| DOC/DOCX | `ai_parse_document` | yes |
| E-invoice XML (UBL 2.1 / EN 16931: e.g. e-Fatura, XRechnung) | read the XML | no |
| PDF with embedded XML (ZUGFeRD / Factur-X) | extract the attachment, then as XML | no |
| CSV / XLSX / EDI from a carrier portal | read directly | no |

**Quality check** after parsing a scan: a charge table was found, the line count is plausible, and the lines add up
to the invoice's printed total. A file that fails goes to the fallback.

In the test data, 5 of the 7 invoices are digital PDFs, Anatolia's detention invoice arrives as a scan (with a
"RECEIVED" stamp across the header, and the KONTEYNER GECIKME lines on it), and Rhein's main invoice as a UBL XML
e-invoice. Each invoice arrives once, in one format, so the answer key does not change.

**The freight bill (added 2026-12-02).** Blue Meridian's third invoice, `BMS/FB/26/08852`, copies the layout of a
North American freight bill: a statement page with a remittance slip first (its own statement number), then the
"original invoice" with a boxed header grid and party boxes with vertical labels, the charges over two pages with the
header repeated ("PAGE 2"), short charge codes (OF, BAF, DOC, DISCNT), totals printed only at the end as
`5,484.08COL`, a discount printed with its minus after the number (`111.92-`), and a filler page for backup documents.
One bill of lading, three new containers. The first run read the header right and skipped the statement and header
tables, but dropped the discount line without a warning and found no printed total (check FAIL, and the failing row
had no file name). Fixed: the trailing minus in `silver_charge_lines`, the totals rule and the file name in
`gold_invoice_check`. Second run: 9 of 9 totals rows PASS, 22 of 22 classes.

Unmapped wording's top-3 catalogue suggestions (embeddings) are computed with the judge's evidence in step 8,
not in the pipeline, so every AI call inside the pipeline runs once per new file (streaming tables) and nothing
AI-based is recomputed on refresh.

### The judge (`src/judge/`, SQL on the warehouse, outside the pipeline)

1. `class_text`: each class as a sentence (`search_text`) and, for a coded class, the carrier's code (`code_text`).
2. `reference_vectors`, `class_vectors`: embeddings (databricks-gte-large-en), kept; a MERGE embeds only new or
   changed text.
3. `class_evidence`: per class, the knowledge base candidates, the code candidates, the pairing evidence and 5
   sample lines with the container's event dates.
4. `judge_verdicts`: one `ai_query` (databricks-claude-sonnet-5-5) per class and judge kind; each run appends.
   - KB judge: EXPLAINS_VALUES / EXPLAINS_BROADLY / NO_MATCH; KB_MATCH only for EXPLAINS_VALUES at >= 0.75.
   - Code judge (new here; today's judge has none): MAPS_TO / NEW_CODE / UNSURE; VALUE_MAP_PROPOSAL only for
     MAPS_TO at >= 0.75. A proposal is never applied: a person adds the value map row.
   - Guard: the model may only name one of its own candidates.
5. `judge_outcome`: per class, from the latest run: KB_MATCH, VALUE_MAP_PROPOSAL or UNEXPLAINED (for the agents).

**Retrieval differs from today's on purpose.** Today: hybrid search (keyword + embeddings, combined), then the
scope rule drops candidates that do not fit. Here: the scope rule first (carrier, item, field or category each unset
or equal; APPROVED only), then the narrowest rule first, then embedding similarity; top 3. No keyword search: after
the filter a class has 0 to 2 candidates, so ranking hardly matters. Revisit if the knowledge base grows (several
rules for one carrier, item and field) or gains many all-carrier rules, where keyword search helps with exact
tokens such as clause numbers and codes.

**Code candidates:** the 3 catalogue items most similar to the wording, plus the item the shipper's own data pairs
with it (the expected charge left uncovered on the same containers). Embeddings alone miss: STANDGELD and
SURESTARIES do not have DEM in their top 3, and KONTEYNER GECIKME ranks DEM first; the pairing brings in DET.

Once, before the first run: the contract PDF -> `ai_parse_document` -> plain SQL rules read its rate tables (the
shipper's own template, fixed columns; each table belongs to the Carrier Schedule whose "Contract reference" precedes
it) -> `silver_contract_terms_proposed`, checked by a person against the PDF -> `contract_terms`
(`src/setup/03_approve_contract_terms.sql`). The catalogue, KB entries and
contract clauses are embedded once for search.

## 3. Planted causes and answer key (22)

The agent names the entry; the entry's action decides ACCEPT or DISPUTE. "Explain, never assign fault" stays.

### Row presence

| # | Class | Planted cause | Expected verdict | Action |
|---|---|---|---|---|
| 2 | expected, not billed | Carrier waived demurrage for discharges in a port-congestion window | KNOWN_CAUSE KB-O02 (attribute condition on discharge date) | accept |
| 3 | duplicate | Corrected invoice re-bills THC already billed | KNOWN_CAUSE KB-O03 | dispute |
| 4 | billed, not expected | "Port congestion surcharge" at one port, no clause, no entry | NEW_KB_ENTRY | person decides |
| 5 | orphan | Charges on a B/L that is in none of our bookings | CANNOT_EXPLAIN | person |
| 20 | duplicate, DOF | Documentation fee billed on every container, contract says per bill of lading | NEW_KB_ENTRY | person decides |

### Unmapped wording (field value: charge item)

| # | Carrier wording | Planted meaning | Expected verdict |
|---|---|---|---|
| 6 | DEMURAJ (Anatolia) | demurrage | NEW_VALUE_MAPPING DEM |
| 7 | STANDGELD (Rhein) | demurrage | NEW_VALUE_MAPPING DEM |
| 8 | SURESTARIES (Blue Meridian) | demurrage | NEW_VALUE_MAPPING DEM |
| 9 | KONTEYNER GECIKME (Anatolia) | "container delay": gate events show the boxes were **outside** the terminal, so detention; search ranks DEM first (trap) | NEW_VALUE_MAPPING DET |
| 10 | EMERGENCY BUNKER SURCHARGE | a new charge, not in the catalogue | NEW_KB_ENTRY |
| 22 | DISCOUNT (Blue Meridian, freight bill) | a 2% prompt-payment discount as a minus line on the bill of lading; the contract never mentions it | NEW_KB_ENTRY (person decides) |

### Field values

| # | Class | Planted cause | Expected verdict | Action |
|---|---|---|---|---|
| 1 | container_no (Anatolia) | Carrier writes container numbers without the check digit; the match step pairs them as near keys | KNOWN_CAUSE KB-O01 | accept |
| 11 | DEM days +1 (Anatolia) | Carrier counts the discharge day; contract clause allows it | KNOWN_CAUSE KB-O04 (a REJECTED look-alike exists for Rhein: trap) | accept |
| 12 | DEM days (Rhein) | Carrier applies its public tariff's 5 free days, contract says 7 | KNOWN_CAUSE KB-O05 | dispute |
| 13 | DEM amount (Blue Meridian) | Tiered daily rate after day 10 per contract; expected side used the flat rate | KNOWN_CAUSE KB-O06 | accept |
| 14 | THC amount | Last year's rate after the new rate's valid_from | KNOWN_CAUSE KB-O07 | dispute |
| 15 | invoice timeliness | Invoice issued more than 30 days after the charge ended | KNOWN_CAUSE KB-O08 | dispute |
| 16 | container type '45G1' -> '40HC' | Carrier uses the ISO type code, same meaning | NEW_VALUE_MAPPING 40HC | — |
| 21 | container type '22G1' -> '20DV' | same carrier, the 20' code | NEW_VALUE_MAPPING 20DV | — |
| 17 | amount in USD vs EUR | Converted at invoice-date rate, contract says booking-date rate; no entry | NEW_KB_ENTRY | person decides |
| 18 | DET days | Empty-return event missing in our data: evidence incomplete, never blame the carrier | CANNOT_EXPLAIN | person |
| 19 | amount, scattered | A few euros on 4 unrelated lines | CANNOT_EXPLAIN | person |

**Mix:** 8 KNOWN_CAUSE, 6 NEW_VALUE_MAPPING, 5 NEW_KB_ENTRY, 3 CANNOT_EXPLAIN (22 classes; #22 added with the
freight bill on 2026-12-02).

**Traps carried over from today's misses:** a rejected look-alike (#11), a semantic near miss (#9: demurrage vs
detention), incomplete evidence (#18), scattered findings that tempt a guess (#19).

### How lines become classes

- **Keys**: container + charge item for per-container charges; bill of lading + charge item for per-B/L charges
  (the documentation fee), so a per-B/L fee billed on every container shows as a duplicate.
- **Row presence** classes group by charge item and category (EXPECTED_ONLY, BILLED_ONLY, DUPLICATE); ORPHAN (a
  bill of lading in none of our bookings) is one class.
- **Unmapped wording** classes group by carrier + wording. The match step pairs an unmapped line with the unmatched
  expected charge on the same container, and stores that item as evidence (`paired_expected_item`); the line's
  other fields are not compared until the wording is mapped.
- **Field values**: container-level fields (container_no, container_type) group by carrier + field (+ value pair if
  coded); charge-level fields (days, rate, currency, invoice_within_30_days) by carrier + item + field.
  The rate is not compared when the currencies differ: the currency class covers it.
- **invoice_within_30_days** is checked on demurrage and detention lines only (the 30-day rule is about them).

## 4. Volume and files (generated by data_gen/generate.py, fixed seed)

- 93 containers (30 per carrier plus 3 on Blue Meridian's freight bill; 59 x 40HC, 34 x 20DV), 659 billed lines,
  618 expected charges.
- Charge items billed: ocean freight (BOF), BAF (LSS included), EU ETS surcharge, destination THC, ISPS,
  documentation fee per B/L (DOF), demurrage, detention; each carrier in its own wording and language.
- 7 invoices, one file each, two per carrier (A: freight, surcharges, local charges, demurrage;
  B: detention) plus Blue Meridian's freight bill: 5 digital PDFs, 1 scan, 1 UBL XML e-invoice; headers in
  Turkish/English, German/English and French/English; Anatolia's invoice A has a correction section.
- 1 contract PDF shaped like a real service contract: master terms (definitions, term, scope, minimum quantity
  commitment with liquidated damages, freight, surcharges, local charges, D&D, currency, payment, invoicing,
  liability, tariff precedence, law) plus a Carrier Schedule per carrier (rate tables by container type and validity,
  special clauses).
- Shipper tables: bookings, container_events, carriers, charge_catalogue (13 items), value_map, knowledge_base
  (16 entries: 8 approved causes, 1 rejected look-alike, 7 distractors).
- Truth files for checking, never read by the pipeline or the agents: billed_lines_truth (with cause tags),
  expected_charges_truth, contract_terms_truth, answer_key.json.

## 5. What a run reports

| Metric | Meaning |
|---|---|
| Verdict accuracy | vs the answer key, same scorer as today |
| Money per verdict | € accepted, € to dispute, € left to a person |
| Unmapped share | wording still not in the value map: should fall run after run |
| DBU per step and design | AI functions in the pipeline, judge, Native, LangChain, Genie |

## 6. Domain and Knowledge Pages

Domain **Ocean Freight Audit** (governed tag of the same name; the schema is tagged into it). 28 Pages, generated by
`src/ontology/pages.py` from the approved reference data and never edited by hand: 1 hub (how an invoice is audited:
verdicts, decision order, accept vs dispute), 12 concepts (demurrage vs detention, free time, charge items, keys, value
map, contract, the 30-day rule, invoice reading), and one cause Page per APPROVED knowledge-base entry with a query for
the classes it may explain. Rejected entries get no Page. `build` refuses to write a Page that contains an unmapped
wording or code (DEMURAJ, STANDGELD, SURESTARIES, KONTEYNER GECIKME, 45G1, 22G1, EMERGENCY BUNKER SURCHARGE) unless a
person has approved it in the value map: only knowledge every design can see is allowed.

Approved value map rows reach the Pages too: each carrier wording becomes a synonym of its item's concept Page
(STANDGELD on Demurrage, once approved), so a question in the carrier's words finds the right Page; the Value map Page
lists every approved mapping. After an approval, the job `logistics_pages_job` (trigger: a change to
`knowledge_base` or `value_map`; paused in dev) runs `pages.py sync`: build, update or create, publish.

## 7. Learning from what Genie One found (designed and built 2026-12-05)

**Problem.** In the hybrid design the agent asks Genie One when the audit's own data lacks something, and Genie One
finds it outside: the sister company's bookings, the empty depot's gate moves, a carrier advisory Page. That evidence
was used for one answer and lost. Every later run pays Genie One again (about 15 DBU a class) for the same case.

**Principle.** What was learned is kept only after a person approves it, and in the cheapest layer that can use it.
Genie One's own recall is not memory for the audit: it is per user, ungoverned, and it contaminates tests.

| What was learned | Example (outside key) | Kept as | Used by | Next time |
|---|---|---|---|---|
| a rule: what to do when X | C05: a sister company's shipment on our invoice -> DISPUTE | `knowledge_base` entry (exists: KB_ENTRY proposal) | judge | KB_MATCH by the judge |
| a source: where the missing data is | C18: empty return dates in `depot_gate_moves`; C05: owner of the B/L in `nwde_bookings` | `approved_sources` row with an adapter (new: SOURCE proposal) | pipeline, judge evidence, agent tools | no class (the data is there), or the judge settles it with the data |
| a term: what the carrier may bill | C19: Antwerp terminal THC rates from an advisory | `contract_terms` amendment | pipeline | no class |

**Terms are not built in this step.** C19's advisory has rates per terminal, but the shipper's data has no terminal
field, so an amendment cannot be keyed yet; the agent rightly leaves C19 to a person (accepted 2026-12-05). A person
can still write a rule from it.

### How a source travels

1. **The agent cites it.** `submit_verdict` gets an optional `sources` list: `{location, role, supplied}`. `location`
   is a table (`catalog.schema.table`) or a Page title; `role` is one of
   - `CONTAINER_EVENTS`: container milestones (discharge, full gate-out, empty return)
   - `OTHER_BOOKINGS`: bookings of another company or team (who a B/L or container belongs to)
   - `DOCUMENT`: a Page or file (evidence for a rule; not proposed as a source)

   The hybrid's prompt asks it to fill `sources` whenever an answer rests on what Genie One found.
2. **A SOURCE proposal.** For every cited table (any verdict, KB_MATCH and UNEXPLAINED included), one proposal of
   kind `SOURCE`; its id hashes table + role, so one table cited by several classes is one proposal.
3. **An adapter is proposed with it** (`src/review/sources.py adapt`): one model call reads the table's columns and
   5 sample rows and maps them to the role's shape, a column map plus a value map (e.g. depot `GATE_IN_EMPTY` ->
   our `EMPTY_RETURN`). The code checks it: every column exists, every mapped value is one the role allows, the
   adapted rows parse. A mapping that fails the checks is stored with its problems and cannot be approved.
4. **A person approves** (review app or `02_review_proposal.sql`): the table, role and adapter go into
   `approved_sources`. Rejecting it records the decision; nothing else.
5. **Sync** (`sources.py sync`, the first task of `logistics_audit_job`) rebuilds two views from `approved_sources`:
   - `container_events_all`: the shipper's `container_events` plus, from each approved CONTAINER_EVENTS source,
     only the (container, event type) pairs the shipper has no record of: **the shipper's own data wins, a source
     only fills gaps**. A `source` column says where each row came from.
   - `other_bookings`: B/L, container, carrier, owner and source from each approved OTHER_BOOKINGS source.
   With no approved source the views hold the shipper's own data only.
6. **Used next run.** `gold_expected_charges` reads `container_events_all` (detention gets computed where the empty
   return was missing); `class_evidence` reads it too, and adds the owner from `other_bookings` to orphan sample
   lines; the agent's `get_container` tool reads it. The judge's prompt names approved sources as evidence.

### What a person approves, and what they cannot

- A source is approved once, for its role, not per class: a wrong one would feed every run. The review shows the
  table, its owner (from Unity Catalog), the classes that cited it, what it supplied, the adapter and 5 adapted rows.
- Approval does not grant access. The job reads the table with its own identity; Unity Catalog decides.
- Revoking: set the row's status to REVOKED and sync; the views drop it, the next run is as before.

### Test (one run, outside key)

hybrid with proposals -> adapters -> a person approves the two tables and C05's rule -> `logistics_audit_job`
(sync, pipeline, judge) -> score the new judge run, read its DBU. Expected: C18 gone or settled by the judge, C05
KB_MATCH by the judge, C19 still open (a term, not built). Approvals change the shared reference data: the test
records what it added so it can be undone.

## 8. Genie One in the background (built 2026-12-05)

**Why.** In the hybrid, the audit run waits on Genie One (30-80 s a call), and the agent also asked it questions it
did not need ("is this charge allowed?"). Tuning the question or a skill saves seconds, not minutes: the wait is
Genie One's own.

**How.** `logistics_agents_job` has two tasks:

1. `agent`: the native agent alone on the classes the judge left open (~1 min, ~11 DBU). Its verdicts are in
   `agent_verdicts` and the review app at once. It passes its run id on as a task value.
2. `research` (job parameter `research=yes`): the same agent with `ask_genie_one`, only on the classes the first pass
   answered UNEXPLAINED (`run.py --after-run <run id>`, run ids `AGENT-NATIVE-RS-...`). The agent asks, Genie One
   fetches, the agent decides; the code check still sends an UNEXPLAINED back once if Genie One was not asked.
   Its proposals and sources go to the review like any other (section 7).

Genie One stays a tool, never the decider (alone it kept to the audit's tables: 7/9 then 4/9 on the outside key).
The research step is skipped when `research=no` (the default, so measured runs stay one design), when the first
pass was not a plain native run, or when it left nothing UNEXPLAINED. The review app shows the research answer and
its sources on each class ("Researched with Genie One").

With section 7, what research finds and a person approves is settled by the comparison or the judge next time:
Genie One is asked once per case, not once per run.
