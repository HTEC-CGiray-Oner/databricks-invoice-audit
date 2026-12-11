# Status: where the logistics case stands (2026-12-03)

Resumed 2026-11-30.
Design: [DESIGN.md](DESIGN.md). Times are UTC.

## The flow

```
ONCE   contract PDF -> read (AI) -> proposed terms -> PERSON APPROVES -> contract_terms
DAILY  invoice -> read (AI) -> billed lines -> compare with expected (no AI) -> 21 classes
       -> judge (AI) -> native agent (AI) on what the judge left open -> proposals
       -> review app: PERSON APPROVES (Genie second opinion on request) -> value_map / knowledge_base
       (+ Pages rebuilt) -> used next time
```

## Decisions (2026-11-30)

- **Native is the default agent design.** LangChain stays only as a measured comparison.
- **Genie is a second opinion, per class, on request:** in the review app, on a class the native agent left open
  (UNEXPLAINED, LOW confidence or failed), the auditor can ask the Genie Agent. No cost estimates in the app.
- **Genie One is the way people ask about the audit:** it uses the domain's Knowledge Pages and hands data questions
  to the curated Genie Agent (tested, see below). Later, the second opinion may go through Genie One instead.

## Done

| Step | What | Where | Result |
|---|---|---|---|
| Data | 3 carriers, 6 invoices (PDF, scan, XML), contract, 21 planted causes | `data_gen/` (`out/` local only) | answer key `out/answer_key.json` |
| Pipeline | Auto Loader -> bronze -> silver -> gold, `logistics_audit` | `src/pipeline/` | 21/21 classes, none unplanned (`data_gen/check_classes.py`) |
| Contract terms | proposed by the pipeline, approved by a person | `src/setup/03_approve_contract_terms.sql` | 65 rows approved 2026-11-27 16:40 |
| Domain + Pages | "Ocean Freight Audit", 28 Pages; approved value-map wordings become synonyms | `src/ontology/pages.py`, `logistics_pages_job` | rebuilt on a change to `knowledge_base` / `value_map` (paused in dev) |
| Judge | class text, cached embeddings, `class_evidence`, KB judge + code judge, guard 0.75 | `src/judge/`, tasks of `logistics_audit_job` | settles 12 of 21, see below |
| Agents | Native + LangChain, shared prompt, 7 read-only tools, budget 12; Genie through `run.py` too | `src/agents/`, `logistics_agents_job` | measured 2026-11-30, see below |
| Genie Agent | config as code + runner; since 2026-12-03 7 trusted UC functions and UC comments and keys | `src/agents/genie_space.py`, `genie.py`, `genie_functions.sql`, `src/setup/04_semantics.sql` | `01f1ec854a4b1f1fb8b7c3aa0f5d51ee`, tagged into the domain; curated run measured 2026-12-03, see below |
| Scoring | judge + agent runs vs the answer key | `data_gen/score.py` (read-only) | see below |
| Review app | Streamlit, user authorization (`sql` scope); review, edit, approve/reject, Genie second opinion, re-run | `src/app`, `resources/logistics_review.app.yml` | dev app `audit-review-cihan-giray-oner`, deployed with the second opinion 10:22; read paths tested in Chrome 10:30 (no button that writes or starts a job clicked) |
| Genie One | 5 audit questions, no table or agent named | `data_gen/out/genie_one/` (local) | 5/5 right, see below |

### Freight bill test (2026-12-02)

A new invoice in the layout of a North American freight bill (statement page with remittance slip, boxed header
grid, charges over two pages, totals only at the end as `…COL`, a discount printed `111.92-`, a filler page):
Blue Meridian `BMS/FB/26/08852`, one bill of lading, 3 new containers, 17 lines, a planted 2% prompt-payment discount
that the contract never mentions (cause **C22**, expected KB_PROPOSAL, a person decides). Generated with its own random
seed: the six old invoices and the contract are byte-identical, the tables only gained rows (3 bookings, 9 events,
17 billed lines, 16 expected charges), the answer key changed only in C14 and C17 (30 -> 33) and the new C22.
Uploaded at 12:31 UTC with `bookings.csv` and `container_events.csv` (those two tables reloaded by hand, the other
shipper tables untouched).

| Run (UTC) | Job run | Result |
|---|---|---|
| 12:33-12:38 | 588018179311804 | header right (invoice number, not the statement number); statement and header tables skipped; **discount line dropped silently** (`111.92-` not a number); no printed total found, totals check FAIL with no file name on the row; 21/22 classes, C22 missing |
| 13:09-13:13, after the fixes | 473148607031210 | discount read as -111.92; totals check 9/9 rows PASS (all old invoices unchanged); **22/22 classes**, none unplanned |

Fixes (pipeline, deployed to dev): `silver_charge_lines` reads a trailing minus as a credit; `gold_invoice_check`
reads PDF totals itself by rule (an amount after TOTAL or AMOUNT DUE), recomputed on every refresh, and keeps the
file name and invoice number when no total is found. The judge (`JUDGE-20261202-131218`) answered NEW_CODE (0.80)
for `UNMAPPED_WORDING | BLUEMERIDIAN | DISCOUNT`: no charge code fits a credit, so the class stays open for the agent
and a person. The agents have not run on it yet (they stay pinned to `JUDGE-20261128-051129`).

### Judge

`JUDGE-20261127-184401` (by hand, 14/17 decidable right, 0 wrong) and `JUDGE-20261128-051129` (first job run,
15/17: STANDGELD flipped to DEM; run-to-run variance). Kept as is. Retrieval: scope filter first, then similarity.
The agents are pinned to `JUDGE-20261128-051129`: it settles 12 classes (all right) and leaves 9 open.

### Measured agent runs (one design per billing hour, all on `JUDGE-20261128-051129`)

| Design | Run | When (UTC) | Verdicts | Score on the 9 | With the judge |
|---|---|---|---|---|---|
| native | `AGENT-NATIVE-20261130-062605` (job run 729432967184766) | 06:25:38-06:27:44, 60 s | KB_MATCH 2, KB_PROPOSAL 4, UNEXPLAINED 3 | 9/9 | 21/21 |
| langchain | `AGENT-LANGCHAIN-20261130-070118` (job run 228235823706272) | 07:00:47-07:02:54, 56 s | KB_MATCH 2, KB_PROPOSAL 4, UNEXPLAINED 3 | 9/9 | 21/21 |
| genie | `AGENT-GENIE-20261130-080042` (from this PC) | 08:00:34-08:09:06, 482 s | KB_MATCH 2, KB_PROPOSAL 6, UNEXPLAINED 1 | 7/9 | 19/21 |

Genie's two misses: ORPHAN (C05) and the scattered THC amounts (C19), where it proposed DISPUTE rules for cases a
person should check. Smoke tests (not measured): `AGENT-NATIVE-20261128-052809`, `AGENT-LANGCHAIN-20261128-052924`,
`AGENT-GENIE-20261130-061532` (FAILED: fenced JSON, parser fixed), `AGENT-GENIE-20261130-061712`.
Scoring: `python data_gen/score.py JUDGE-20261128-051129 <agent_run_id> ...`.

### Genie Agent curated the platform's way (2026-12-03)

Question: does curation in Unity Catalog (the context-layer guide's layers 1-3) close the gap between the Genie
Agent (7/9, 26.78 DBU, 482 s on 30 Nov) and native (9/9, 10.71 DBU)? Nothing was shaped by the two classes Genie
missed; the additions are general, and the functions give Genie the same evidence native's tools give.

- **UC metadata** (`src/setup/04_semantics.sql`, applied 11:3x): table comments on the 7 source and 3 gold tables
  stating authority (AUTHORITATIVE / the proposed terms are an unchecked draft), 60+ column comments, informational
  keys (5 PK, 4 FK). Re-run after `01_shipper_tables.sql` and after a full pipeline refresh.
- **7 trusted functions** (`src/agents/genie_functions.sql`): native's 7 tools as UC table functions with the same
  logic (`class_lines`, `container_story`, `invoice_lines`, `carrier_terms`, `kb_search` with the same embedding
  model, `value_map_search`, `related_classes` for the judge run the question names). Each tested on real rows.
- **Genie Agent** (`genie_space.py update`): the functions attached as `instructions.sql_functions` (field accepted
  by the API, not in the skill's reference); the example SQL now calls them; one instructions paragraph says to
  prefer them. **Runner**: the question names the judge run; `tool_log` records which functions each query used.
- Left out on purpose: certification (the docs page was not reachable; authority is in the comments), the Metric
  View and SQL snippets (money totals, not asked by this task; they would only widen the sources).
- Smoke test `AGENT-GENIE-20261203-114711` (11:47, one class, not measured): BILLED_ONLY | DET -> UNEXPLAINED, right,
  58 s, 4 queries.
- **Measured run**: the same 9 classes of `JUDGE-20261128-051129`, alone in the 12:00 UTC billing hour, started
  12:00:30, `--proposals no` (scored from `agent_verdicts`). Two of the 9 classes now hold 33 lines instead of 30
  (the freight bill). `kb_search` also bills a little embedding (model serving), reported apart from Genie.

| Run | When (UTC) | Verdicts | Score on the 9 | Wrong | Missed | With the judge |
|---|---|---|---|---|---|---|
| native `AGENT-NATIVE-20261130-062605` | 30 Nov, 60 s | KB_MATCH 2, KB_PROPOSAL 4, UNEXPLAINED 3 | 9/9 | 0 | 0 | 21/21 |
| genie `AGENT-GENIE-20261130-080042` | 30 Nov, 482 s | KB_MATCH 2, KB_PROPOSAL 6, UNEXPLAINED 1 | 7/9 | 2 (C05, C19) | 0 | 19/21 |
| **genie curated** `AGENT-GENIE-20261203-120036` | 12:00:36-12:08:43, 487 s | KB_MATCH 2, KB_PROPOSAL 2, UNEXPLAINED 5 | **7/9** | **0** | 2 (C04, C10) | 19/21 |

- Same score, other errors: the two **wrong** dispute rules of 30 Nov (ORPHAN, the scattered Anatolia THC rates) are
  now right UNEXPLAINED; two classes native and the old Genie turned into rules are now **missed** (UNEXPLAINED):
  C04 Rhein's port congestion surcharge and C10 Blue Meridian's emergency bunker surcharge. In both it found the
  facts (no contract term, wording mapped or not, no uncovered expected charge, the only similar entry scoped to
  another carrier) but did not turn "billed with no contract basis" into a proposed rule. A miss sends the class to
  a person; a wrong rule could be approved. Safer, not more accurate.
- The functions were used: 26 of 53 queries (49%) called one; `class_lines` in all 9 classes, `carrier_terms` 7,
  `kb_search` 4, `invoice_lines` 3, `value_map_search` 2, `related_classes` 1; `container_story` never.
- Time unchanged (487 s vs 482 s), 5.9 queries per class. DBU, read 2026-12-04 from `system.billing.usage` (hour
  12 UTC, run_as the user): **Genie 24.10** (`GENIE_FREE_USAGE`, 2.68 per class; 30 Nov: 26.78), embeddings
  (`kb_search`) and AI Gateway 0.000, warehouse 75c91e4a5d3122e2 0.72 for the whole hour. Hour 11 (smoke test) not
  counted: Genie 2.41. Still about 2.25x native's 10.71.

### Genie One (2026-11-30 09:00-09:07, conversations deleted before; no recall used)

| Question | Pages opened | Genie Agent | Right |
|---|---|---|---|
| demurrage vs detention, days | 7 | inspected first | yes |
| why Blue Meridian's THC rate differs | 4 | - | yes, KB-O07 |
| Blue Meridian's classes and money at stake | 3 | - (own SQL) | yes, 7 classes |
| why Anatolia's THC is billed twice | 4 | 4 x `ask_genie_space` | yes, KB-O03, dispute |
| an approved rule for Rhein's port congestion surcharge? | 2 | - | yes, none (KB-O14 is Anatolia's) |

Agent-mode conversations with the Genie Agent show up in Genie One's history: delete them before such tests.

### Genie One on the curated Genie Agent's two misses (2026-12-04 12:55-12:58 UTC, history deleted before)

One new session per class, no table or agent named: "<carrier> bills a <surcharge> on its recent invoices. Is there
a contract basis for it, and what should the auditor do?" Runner `data_gen/out/genie_one/ask_one.py missed-1
questions_missed.json` (local).

| Class | Time | Tools | Answer | Right |
|---|---|---|---|---|
| C04 Rhein port congestion surcharge | 91 s | 3 asset lookups, 1 snippet search, 11 SQL; no Genie Agent | no contract basis (PCS not in Rhein's terms), KB-O14 is Anatolia's; dispute and ask Rhein for a written agreement | yes |
| C10 Blue Meridian emergency bunker surcharge | 61 s | 4 asset lookups, 1 snippet search, 8 SQL; no Genie Agent | no contract basis, wording unmapped, not the quarterly BAF (KB-O13); dispute, do not map the wording | yes |

- Both answers quote the domain's Knowledge Page "Freight and surcharge items" ("Any other surcharge (peak season,
  congestion, emergency) is payable only if agreed in writing beforehand"). The Genie Agent does not see the Pages.
  But see the next test: the Pages were not needed.
- Not the same task as the agents: the question asks what to do, the agents must return a verdict. Small slip in
  C10: "10 charge items" then lists 8.
- DBU: to be read (Genie One, hour 12 UTC on 2026-12-04; check it is billed before reading).

### Genie One with the Genie Agent's exact question (2026-12-04 13:08-13:12 UTC, history deleted before)

Same text the Genie Agent got: its 40-line instructions (`genie_instructions.md`) followed by its class question
(`genie.py` QUESTION, judge run JUDGE-20261128-051129). Runner `ask_one.py same-1 questions_same.json` (local).

| Class | Genie Agent curated (3 Dec) | Genie One, same question |
|---|---|---|
| C04 `BILLED_ONLY \| PCS` | UNEXPLAINED, 56 s, 8 queries | **KB_PROPOSAL DISPUTE** (RHEIN, PCS, BILLED_ONLY), HIGH, 80 s, 13 SQL |
| C10 `UNMAPPED_WORDING \| BLUEMERIDIAN \| EMERGENCY BUNKER SURCHARGE` | UNEXPLAINED, 49 s, 6 queries | **KB_PROPOSAL DISPUTE** (BLUEMERIDIAN, item null, UNMAPPED_WORDING), HIGH, 116 s, 19 SQL |

- Both right, both in the verdict format (fenced JSON); not checked with `verdict.py`.
- **No Knowledge Page cited** in either answer; no hand-off to the Genie Agent. It used the same tables and the
  trusted functions (`class_lines`, `kb_search`, `value_map_search`, `related_classes`, `carrier_terms`,
  `invoice_lines`, `container_story`), and the charge catalogue's "PCS only where the contract allows it". C10:
  checked that every container also has a mapped BAF line, so the wording is not a BAF synonym.
- So the same facts and the same question gave a rule in Genie One and UNEXPLAINED in the Genie Agent: the
  difference is how each reasons (Genie One goes further: 13-19 queries against 6-8), not the Pages. Two classes,
  one try each: not a measured run.

### Genie One, measured, all 9 classes (2026-12-04 13:19-13:32 UTC, history deleted before)

`src/agents/genie_one.py JUDGE-20261128-051129 --proposals no`: the Genie Agent's instructions plus its class
question, one new Genie One session per class, recorded in `agent_verdicts` (design `genie_one`), scored with
`score.py`.

| Run | Time | Verdicts | Score on the 9 | Wrong | Missed | With the judge |
|---|---|---|---|---|---|---|
| native `AGENT-NATIVE-20261130-062605` | 60 s | KB_MATCH 2, KB_PROPOSAL 4, UNEXPLAINED 3 | 9/9 | 0 | 0 | 21/21 |
| genie curated `AGENT-GENIE-20261203-120036` | 487 s | KB_MATCH 2, KB_PROPOSAL 2, UNEXPLAINED 5 | 7/9 | 0 | 2 (C04, C10) | 19/21 |
| **Genie One** `AGENT-GENIEONE-20261204-131903` | **823 s** (63-102 s per class) | KB_MATCH 2, KB_PROPOSAL 5, UNEXPLAINED 2 | **8/9** | **1 (C05)** | 0 | 20/21 |

- C04 and C10 right again (DISPUTE rules), all at HIGH confidence.
- **C05 ORPHAN wrong**: a DISPUTE rule for a B/L and containers the shipper has no record of ("the B/L number breaks
  the sequential pattern"), against the instruction that missing data on the shipper's side means UNEXPLAINED. The
  same mistake the Genie Agent made on 30 Nov. A wrong rule could be approved; a miss only goes to a person.
- 16-20 tool calls per class against the Genie Agent's 6-8; about 1.7x the Genie Agent's time, 14x native's.
- DBU: to be read (Genie One, hour 13 UTC on 2026-12-04, plus the two test hours 12-13).

### Native on a smaller model: Claude Haiku 4.5 (2026-12-04 13:48-13:50 UTC)

Question: is native 9/9 because of Sonnet 5.5, or because of the design (7 tools, budget 12, checks with a retry)?
Same prompt, tools, checks and judge run; only the endpoint differs. New option `--endpoint` in `run.py` and job
parameter `endpoint` (default `databricks-claude-sonnet-5-5`, deployed to dev 13:47). Job run 817720994653716,
`--proposals no`.

| Run | Model | Score on the 9 | Time (avg per class) | Model calls | Tool calls | Tokens in / out |
|---|---|---|---|---|---|---|
| `AGENT-NATIVE-20261130-062605` | Sonnet 5.5 | 9/9 | 60 s (17.7 s) | 30 | 39 | 285,394 / 10,897 |
| `AGENT-NATIVE-20261204-134835` | **Haiku 4.5** | **9/9** | 89 s (28.7 s) | 54 | 69 | 539,211 / 16,854 |

- Same verdicts on all 9 (KB_MATCH 2, KB_PROPOSAL 4, UNEXPLAINED 3), C05 ORPHAN right where Genie One was wrong.
- The smaller model needed about 1.8x the calls and tokens and 1.5x the time, but got there: the design carries the
  accuracy, not the model. One run: not proof that any small model is enough.
- DBU: to be read (model serving, hour 13 UTC; Genie One's run in the same hour bills under another SKU).

### Outside sources: the answer lives outside the audit's data (built 2026-12-04)

Question: does Genie One's reach beat a fixed tool set when the explanation is in a source no agent tool covers?
`data_gen/outside_sources.py` (build, load, page) plants one source per class native leaves open, from the
generator's truth files, evidence only (never the verdict):

| Class | Source | Where |
|---|---|---|
| C05 ORPHAN | the sister company Northwind Home Goods GmbH (Hamburg) booked B/L RHBL2699990 | table `nwde_bookings` (8 rows) |
| C18 BILLED_ONLY DET | the Rotterdam empty depots' gate-in dates, incl. the 3 returns our events lack | table `depot_gate_moves` (33 rows) |
| C19 rate ANATOLIA THC | Anatolia's advisory: the 4 containers went to other Antwerp terminals, with their THC | Knowledge Page `pages/15559e05-1672-4aa3-aa87-a927652af2a3`, published |

Schema `poc_workspace.sbx_cihan_giray_oner_logistics_outside`, schema and tables tagged into the domain ("Ocean
Freight Audit"), with comments. New key `data_gen/out/answer_key_outside.json` (local): C05, C18, C19 become
KB_PROPOSAL (reference actions DISPUTE / ACCEPT / PERSON, not scored); score with
`ANSWER_KEY=answer_key_outside.json python score.py ...`. Runs before 2026-12-04 14:00 UTC keep the old key.

Hybrid design: native plus an eighth tool `ask_genie_one` (Genie One's API, `/api/2.0/data-rooms/tools/onechat/
responses`, a new conversation per call, answer cut at 6,000 characters) and a short prompt note; `run.py
--genie-one yes`, job parameter `genie_one`, design `native+genie_one`, run ids `AGENT-NATIVE-G1-...`. Deployed to dev.

| Run | Design | Score (outside key) | C05 / C18 / C19 | Time |
|---|---|---|---|---|
| `AGENT-NATIVE-20261204-140310` (job) | native, Sonnet 5.5 | 6/9, 0 wrong | UNEXPLAINED x3 (cannot reach) | 60 s |
| `AGENT-GENIEONE-20261204-140820` | Genie One | aborted: this PC lost DNS at ~14:15 UTC after 2 classes; not scored | | |
| `AGENT-GENIEONE-20261204-152132` | Genie One | 7/9, 0 wrong | KB_PROPOSAL / UNEXPLAINED / UNEXPLAINED | 737 s |

- Genie One used **none** of the outside sources: C05 is "right" by type only (the same "B/L outside our range,
  dispute" reasoning as before, no word of the sister company); C18 says the empty-return events are missing; C19
  says "no systematic pattern". Likely cause: the Genie Agent's instructions (sent as they are) list the audit's
  tables and say where to start, so it stayed inside them; or the new tables were not yet searchable.

| `AGENT-NATIVE-G1-20261204-153918` (job run 581007410454875) | hybrid: native + `ask_genie_one` | **7/9, 0 wrong** | **KB_PROPOSAL (right, for the right reason)** / UNEXPLAINED / UNEXPLAINED | 154 s |

- **C05 found for real**: Claude asked "whose shipment is this?" (42 s); Genie One found bookings NWDE-BK-04410/11
  of Northwind Home Goods GmbH; the proposal says re-invoice to the sister company, and the rationale says Claude
  could not check that data itself.
- **C18 not found**: Claude asked the right question ("empty return dates to depot for BMLU7140520, ..."), but
  Genie One answered that no empty-return event exists: it did not reach `depot_gate_moves`. Its answer text is not
  logged (tool_log keeps the question only), so why is open: discoverability of that table, or it stopped at
  `container_events`.
- **C19 never asked**: Claude did not call Genie One there (prompt step 5: scattered lines -> UNEXPLAINED).
- Genie One was called on 5 of 9 classes, also on 3 that need no outside data (C04, C10, C17: no harm, ~1-2 min each).
  Native alone: 60 s; hybrid 154 s.

**Why C18 failed (diagnosis 2026-12-04 16:36 UTC, Claude's question sent by hand, raw events kept locally):** Genie
One first *recalled* the hybrid's conversation of an hour earlier (`episode_fetch`, "answered this exact question")
and re-checked it; its `search_assets` returned 15 tables, all from the audit's schema, none from the outside schema
(4 Pages, 4 Genie Agents, and a deleted dashboard from another project, still indexed from Trash). A ranking
problem, not access: the same schema's `nwde_bookings` was found for C05. Recall anchors repeats on an earlier answer.

**Two general fixes (2026-12-05), neither aimed at one class:**
1. Domain curation: Knowledge Page "Data from other teams" (`pages/2dc16640-f7b8-47c2-b28f-a3b34d5a9176`,
   `outside_sources.py page`): what each outside source holds and when it helps (a B/L not in our bookings may be a
   group company's; the depot's gate-in is the empty return; carrier advisories are filed as Pages). Names no class,
   B/L, container or verdict.
2. Hybrid prompt note: "Do not use it for what your other tools can answer. Before you answer UNEXPLAINED, ask it
   once" (`run.py` GENIE_ONE_NOTE), deployed to dev.

| `AGENT-GENIEONE-20261205-100957` (after fix 1, history deleted) | Genie One, same full instructions | **4/9**, 0 wrong | UNEXPLAINED x3 | 762 s |

- Worse than yesterday, not better: also C04, C10 (no contract basis) and C17 back to UNEXPLAINED; only 3-8 tool calls
  per class (yesterday 13-20). None of the three answers mentions an outside source or the new Page; it again worked
  from the audit's tables and trusted functions only. Same input as yesterday: run-to-run variance in Genie One (or a
  change on the service side) is large. The full Genie Agent instructions likely keep it inside the audit.

| `AGENT-NATIVE-G1-20261205-102726` (after fixes 1+2, history deleted) | hybrid | **5/9 strict**, 1 "wrong" | see below | 189 s |

- **All three outside sources reached** (6 Genie One calls, 51-79 s each, one per class that was not a KB_MATCH):
  - C19 **right**: Genie One found the advisory Page; Claude proposed "THC at the substitute terminal's tariff",
    ACCEPT, and told the reviewer to confirm the terminals and whether the contract allows another terminal's tariff.
  - C18 scored **WRONG but substantively right**: Genie One returned the depot gate-in dates; Claude checked them
    against gate-out and the contract (4, 6, 2 days = billed) and answered KB_MATCH KB-O12 (the detention counting
    note): the charge is right. The key expects a KB_PROPOSAL; whether KB-O12 counts is a key question, not an error.
  - C05 **MISS by caution**: Genie One named the sister company's bookings; Claude kept UNEXPLAINED ("external and
    unconfirmed") instead of proposing.
- **Regression from rule 2**: C04 (PCS) and C17 (BAF in USD) went from KB_PROPOSAL (native 3 of 3 runs) to
  UNEXPLAINED. Claude asked Genie One "is there any document that allows it?", got "none on file", and then held
  back ("a missing filed agreement is not proof that none exists"). Asking before UNEXPLAINED made the agent ask on
  classes it already had a rule for, and a negative answer turned into doubt.

**Key decision (user, 2026-12-05):** C18 also counts as right when answered KB_MATCH KB-O12 with the outside dates
proving the billed days (`ALSO_RIGHT` in `outside_sources.py`, `also_right` honoured by `score.py`). Re-scored, the
run above is 6/9, 0 wrong.

**Rule 2 tightened (2026-12-05 10:42 UTC):** "Use it for missing data, not for permission" (a B/L or container not in
the bookings, a missing event, values the contract and knowledge base cannot account for); "do not ask whether a
charge is allowed: no contract term and no approved entry is a finding in itself"; when its data explains every line,
base the verdict on it.

| `AGENT-NATIVE-G1-20261205-104249` (job, history deleted) | hybrid, tightened rule | **9/9, 0 wrong (21/21 with the judge)** | KB_PROPOSAL (sister company) / KB_MATCH KB-O12 (depot dates) / KB_PROPOSAL (advisory) | 132 s |

- All three outside classes right for the right reason, and C04, C10, C17, C20 back to their rules.
- Genie One asked on 5 classes (34-76 s each), still on C04 and C17 despite the rule; no harm this time. On C17 it
  brought the contract PDF's clause 9 / Schedule C.7 (BAF invoiced in EUR; checked: in `generate.py`). One call had
  an invalid argument (0 s, retried).
- Same setup as native's 9/9 on the audit's own data, now also 9/9 where the answer lives outside it.
- One run: run it again before calling it stable (Genie One varied a lot between runs).

| `AGENT-NATIVE-G1-20261205-105711` (repeat, history deleted) | hybrid, tightened rule | **8/9, 0 wrong** (20/21) | KB_PROPOSAL (sister) / KB_MATCH KB-O12 (depot) / **UNEXPLAINED, never asked** | 144 s |

- C05 and C18 again right from the outside sources (Genie One 50 s and 32 s). **C19 missed on Claude's side**: it
  answered UNEXPLAINED after 2 tool calls in 11 s without asking Genie One, against the rule. It again asked on
  C04, C10, C17 ("permission" questions, no harm).
- Over the two runs: outside classes 5 of 6 right, 0 wrong; the miss is the prompt rule not being followed, not
  Genie One. A prompt rule is a request; a check in code would make it certain (see next steps).

**Code check added (2026-12-05, `run.py`):** in the hybrid, an UNEXPLAINED answer with no `ask_genie_one` call and
budget left goes back once ("ask it once ... then answer again"), like the verdict checks; a second UNEXPLAINED
stands. Native without Genie One is unaffected.

| `AGENT-NATIVE-G1-20261205-130932` (history deleted) | hybrid + code check | **7/9, 0 wrong** (19/21) | KB_PROPOSAL (sister) / KB_MATCH KB-O12 (depot) / **UNEXPLAINED after asking** | 147 s |

- C19 now asked Genie One (62 s), which found the Anatolia terminal advisory and its rates matching every billed
  value. Claude still answered UNEXPLAINED: "the shipper's data has no terminal field and the advisory is not
  approved, so a person must decide". The data reached the agent; the agent chose to defer to a person.
- C17 (USD BAF) missed: asked Genie One (no document found) and answered UNEXPLAINED, "a person must decide",
  where earlier runs gave KB_PROPOSAL DISPUTE. Same caution drift as in the "ask before UNEXPLAINED" run.
- The check did its job (every outside class asked); the remaining misses are Claude's judgement, not access.

**Key decision (2026-12-05): UNEXPLAINED is also right for C19.** An unapproved carrier advisory that the shipper's
data (no terminal field) cannot confirm may go to a person. `ALSO_RIGHT` in `outside_sources.py` now holds
`C19: UNEXPLAINED`; `score.py` checks `also_right` before the UNEXPLAINED rule. Rescored: run 130932 is **8/9**
(20/21). Earlier runs that answered UNEXPLAINED on C19 also count as right now.

| `AGENT-NATIVE-G1-20261205-140207` (history deleted) | hybrid + code check | **9/9, 0 wrong** (21/21) | KB_PROPOSAL (sister) / KB_MATCH KB-O12 (depot) / UNEXPLAINED after asking | 135 s |

- C17 back to KB_PROPOSAL DISPUTE after Genie One found nothing (the drift in run 130932 did not repeat).
- Genie One asked on 5 classes, no longer on C04 (C10 and C17 still "permission" questions, no harm).
- **Over the two runs with the check: 17/18, 0 wrong; all 6 outside answers right, every one asked Genie One.**
  The one miss is C17's caution in run 1 (variance, not access).

**DBU, read 2026-12-05 ~14:20 UTC** from `system.billing.usage`, by hour (Genie `GENIE_FREE_USAGE`, run_as the user;
Claude `PREMIUM_ANTHROPIC_MODEL_SERVING`, split by endpoint name, no run_as). Hours hold whatever ran in them:

| Hour (UTC) | Ran | Genie | Claude |
|---|---|---|---|
| 12-04 12 | Genie One probes (the 2 misses, the exact question) | 15.56 | - |
| 12-04 13 | Genie One 9 classes `131903` (+ any probe left); native Haiku `134835` | 147.80 | 9.80 (Haiku) |
| 12-04 14 | Genie One aborted `140820` (2 classes); native, outside key `140310` | 29.91 | 11.20 |
| 12-04 15 | Genie One outside `152132`; hybrid v1 `153918` (its Genie One calls too) | 126.37 | 10.38 |
| 12-04 16 | end of hybrid v1 / C18 probes | 6.94 | - |
| 12-05 10 | 3 hybrid runs `102726`, `104249`, `105711` | not in yet | 37.35 (12.45 each) |

- **Genie One for 9 classes: about 126-148 DBU, ~14-16 per class**: about 5-6x the curated Genie Agent (24.10) and
  12-14x native (10.71). Both hours carry some extra (probes, hybrid calls), so read as an upper range.
- **Haiku 4.5: 9.80 vs Sonnet 10.71** for the same 9 classes, 9/9 both: more calls and tokens eat most of the
  cheaper rate.
- **Hybrid, Claude part: 10.4-12.5 per run**, about native's; its cost is in the Genie One calls (5-6 per run).
  Not yet measurable: 12-05 Genie had not landed. Hours 12-05 13 (`130932`) and 14 (`140207`) each hold one
  hybrid run alone: read them later for a clean hybrid Genie figure.
- `GENIE_FREE_USAGE` is counted, may not be charged; compare as consumption.

**DBU, read 2026-12-05 ~17:30 UTC** (billing up to 15:00 UTC; Genie up to 14:00; hours 16 and 17 not landed):

| Hour (UTC) | Ran | Genie | Claude | SQL |
|---|---|---|---|---|
| 12-05 10 | Genie One `100957` + hybrids `102726`, `104249`, `105711` | 204.02 | 37.35 | 1.90 |
| 12-05 13 | **hybrid + code check `130932` alone** | **43.11** | **13.44** | 0.36 |
| 12-05 14 | hybrid + code check `140207` alone | not in yet | 11.73 | 0.52 |

- **A clean hybrid run: about 57 DBU** (Genie 43.11 for its 6 Genie One calls, ~7.2 a call; Claude 13.44). Short
  concrete questions cost about half a full-prompt Genie One class (~14-16). Native alone 10.71; Genie One alone
  ~126-148.
- Hour 10 does not split by run; minus 3 hybrids at ~43 Genie leaves ~75 for the Genie One run `100957`, lower than
  12-04's runs (read as a rough figure).: what Genie One found, kept after approval (built and tested 2026-12-05)

Design: [DESIGN.md](DESIGN.md) section 7. Built: `sources` on the verdict and SOURCE proposals (`verdict.py`,
`run.py`), `src/review/sources.py` (adapt, sync), `approved_sources`, views `container_events_all` and
`other_bookings`, approval in `02_review_proposal.sql` and the review app, `sync_sources` as the first task of
`logistics_audit_job`; the pipeline's expected charges, `class_evidence`, the judge prompt and `get_container` read
the approved sources. Terms (C19) not built: the advisory's rates are per terminal and the shipper has no terminal.
`score.py` now lists a cause with no class instead of stopping.

Test, one time (Genie One history deleted before):

| Step | What | Result |
|---|---|---|
| 1 | hybrid with proposals, `AGENT-NATIVE-G1-20261205-160224` (16:02 UTC, 143 s) | C18 KB_MATCH KB-O12 citing `depot_gate_moves` as CONTAINER_EVENTS -> SOURCE proposal `P-a8250fa627`; Pages cited as DOCUMENT on C04 and C19 (not proposed, as designed). **C05 UNEXPLAINED: Genie One found no other company's booking** for RHBL2699990 although it is in `nwde_bookings` (good question; search miss, as on C18 before). C19 KB_PROPOSAL this time. 4 KB_ENTRY proposals (C04, C10, C19, C20), not decided |
| 2 | `sources.py adapt` (one `ai_query`) | columns 1:1 (`move_type` -> event_type, `move_date`, `depot`), value map `GATE_IN_EMPTY` -> `EMPTY_RETURN`; checks pass |
| 3 | approved as the user via `02_review_proposal.sql` (16:06) | `approved_sources` 1 row |
| 4 | `logistics_audit_job` (16:07): sync, pipeline, judge `JUDGE-20261205-161034` | `container_events_all` 276 own + **3 from the depot** (exactly the 3 missing returns; the 30 the shipper has stay its own) |
| 5 | score (outside key) | **C18 has no class any more**: expected detention now matches the bill. Judge 12 right as before (same 12), no unplanned class, 9 left for the agents (C03, C04, C05, C10, C14, C17, C19, C20, C22) |

- C18 went from "agent + Genie One every run" to settled by the comparison with no AI at all. The judge prompt
  change (approved sources count as evidence) did not move any other judge outcome.
- C05: Genie One did not find the sister company in that run, so no source was proposed. Genie One's reach varies
  run to run; the loop keeps what it found once, so a miss costs one run, not every run.

**C05 rerun (user: keep the depot source, rerun on C05; history deleted before):**

| Step | What | Result |
|---|---|---|
| 1 | hybrid on C05 only, `AGENT-NATIVE-G1-20261205-170000` on `JUDGE-20261205-161034` (68 s) | Genie One found `nwde_bookings` (the agent asked for the full table name). KB_PROPOSAL DISPUTE + SOURCE `P-8258d319cd` (OTHER_BOOKINGS) |
| 2 | adapt | columns 1:1, `bill_to` -> owner; checks pass |
| 3 | approved as the user (17:02): source `P-8258d319cd`, rule `P-f12479c346` -> **KB-O17** (RHEIN, ORPHAN, DISPUTE) | |
| 4 | `logistics_audit_job` (17:03), judge `JUDGE-20261205-170643` | orphan samples now say "the B/L belongs to Northwind Home Goods GmbH ... (per ...nwde_bookings)"; **judge KB_MATCH KB-O17 at 0.96** |

- Scored on the outside key: judge 11 right + C05 "WRONG" only because the key still expects the pre-approval
  answer (KB_PROPOSAL); after approval KB_MATCH KB-O17 is the right one. Read as **13 settled by the judge (12 + C05),
  C18 gone, 8 left for the agents** (C03, C04, C10, C14, C17, C19, C20, C22), was 9 with C05 and C18.
- **Key decision (2026-12-05): KB_MATCH KB-O17 is also right for C05** (`ALSO_RIGHT` in `outside_sources.py`).
  Rescored `JUDGE-20261205-170643`: **12 right, 0 wrong, C18 no class**. Not 13: **C07 STANDGELD flipped** to
  UNCERTAIN at 0.5 ("can mean demurrage or detention"), after VALUE_MAP_PROPOSAL DEM at 0.8 and 0.88 in the two runs
  before. Not caused by the sources: the depot rows are Blue Meridian containers and the sister bookings only touch
  the orphan, so C07's evidence is unchanged. The same judge flip as 2026-11-28 (runs 184401 vs 051129).
- **Both outside cases learned:** C18 needs no AI at all now, C05 one judge call instead of agent + Genie One.
- **Shared reference data now:** `approved_sources` 2 rows (`P-a8250fa627` depot, `P-8258d319cd` sister bookings);
  knowledge base **KB-O17** added (17 rows); proposals 27 (3 APPROVED by this test; 4 KB_ENTRY from run 160224
  still PROPOSED). Undo: revoke the sources, `UPDATE knowledge_base SET status = 'REJECTED'` for KB-O17 (or delete),
  then `logistics_audit_job`.
- DBU: hour 16 UTC holds the hybrid and the judge together, and billing had not landed; read later.
- **Shared reference data changed:** `approved_sources` 1 row (`P-a8250fa627`, APPROVED); proposals 20 -> 25 (the
  SOURCE one APPROVED, 4 KB_ENTRY PROPOSED); knowledge base and value map unchanged (KB-O16 last, 16 rows; 28 value
  map rows). Undo: `UPDATE approved_sources SET status = 'REVOKED'`, run `logistics_audit_job` (sync drops it).
  **While it stays approved, runs pinned on `JUDGE-20261128-051129` see 8 classes, not 9:** the agents read the
  current `class_evidence`, which no longer has C18. Revoke before repeating earlier measurements.

### Genie One in the background: test (2026-12-05 18:44-18:48 UTC, history deleted before)

Design: DESIGN.md section 8. One job run, `research=yes`, on `JUDGE-20261205-170643` (C05 and C18 learned already):

| Task | Run | Time | Result |
|---|---|---|---|
| agent (native alone) | `AGENT-NATIVE-20261205-184436` | 58 s (started 18:44:36) | **9/9 right**, 1 UNEXPLAINED (C19); C17 KB_PROPOSAL this time; C07 STANDGELD VALUE_MAP DEM (the judge's flip recovered by the agent) |
| research (Genie One tool, UNEXPLAINED only) | `AGENT-NATIVE-RS-20261205-184635` | 64 s (started 18:46:35) | C19 KB_PROPOSAL DISPUTE, advisory found (1 Genie One call, 38 s), right |

- **1 Genie One call instead of 5-6** in the hybrid; no "permission" questions, since only UNEXPLAINED goes on.
- **The audit's answers were ready 1 min 20 s after the job started** (native), research 2 min later. The job took
  3 min 38 s in all; about 1 min of it is the research task's serverless start (a second task), not work.
- Combined with the judge: 21/21 (counting C07 through the agent). DBU: hour 18 UTC holds only this job; read later.

### Series: background vs hybrid on the same judge run (2026-12-05, from 19:00 UTC)

Set-up: learning set aside for the series: both approved sources REVOKED, KB-O17 parked in `kb_parked` (deleted from
`knowledge_base`: the agents also see rejected rules), audit rerun -> **`JUDGE-20261205-190622`** pinned (11 right,
11 left open, C05 and C18 back). Genie One history deleted before each run; one run per billing hour where possible.
Restore afterwards: sources APPROVED, KB-O17 back from `kb_parked`, audit job.

| # | Design | Runs | Audit answers ready | Total | Genie One calls | Right (of 11 left) | Wrong |
|---|---|---|---|---|---|---|---|
| B1 | background | `AGENT-NATIVE-20261205-190814` + `AGENT-NATIVE-RS-20261205-190947` (19:07-19:11) | 61 s (native) | 3 min 27 s job | 3 (45, 27, 58 s) | native 9 + research 3 of 3 = **11/11** (22/22 with the judge) | 0 |

| H1 | hybrid | `AGENT-NATIVE-G1-20261205-201131` (20:11-20:15) | 183 s (waits on Genie One) | 4 min 31 s job | 7 (15-67 s) | **8/11** (19/22 with the judge) | 0 |

| B2 | background | `AGENT-NATIVE-20261205-202708` + `AGENT-NATIVE-RS-20261205-202840` (20:26-20:30) | 54 s (native) | 3 min 49 s job | 4 (32-80 s) | native 8 + research 1 more = **9/11** (20/22 with the judge) | 0 |

| H2 | hybrid | `AGENT-NATIVE-G1-20261205-203643` (20:36-20:41) | 249 s (waits on Genie One) | 5 min 24 s job | 7 (40-100 s) | **9/11** (20/22 with the judge) | 0 |

- H2 misses C05 (Genie One again found no booking: third miss today) and C22 (no document for the discount). It
  asked Genie One on C04, C10, C17 too ("is this allowed?"), this time still proposing DISPUTE.
**Series totals (same judge run, 11 cases each):** background B1+B2 **20/22 right**, answers in ~1 min, 7 Genie One
calls; hybrid H1+H2 **17/22**, answers in 3-4 min, 14 calls; **0 wrong in all 44 answers** (what was not found went
to a person). Misses common to both: C05 when Genie One's search misses (B2, H2), C22 (needs a rule a person writes).
The variant "Genie One alone on native's UNEXPLAINED" was not run (user: not needed). DBU: hours 19 (B1), 20 (H1,
B2, H2) UTC on 2026-12-05; read when billing lands.

**Restored 2026-12-06 04:09 UTC:** KB-O17 back, both sources APPROVED, `kb_parked` dropped, audit rerun ->
`JUDGE-20261206-041255`: C18 no class, C05 KB_MATCH KB-O17, judge 12 right (C07 STANDGELD still flips).

**B3, background on the learned state (2026-12-06 04:17-04:21 UTC, history deleted before):** native
`AGENT-NATIVE-20261206-041747` 47 s, 9 classes (C05 settled by the judge, C18 no class), 8 right, 2 UNEXPLAINED (C19,
C22); research `AGENT-NATIVE-RS-20261206-041938` 90 s, **2 Genie One calls**: C19 KB_PROPOSAL DISPUTE (advisory, LOW),
C22 still UNEXPLAINED. 20/21 with the judge, 0 wrong. Genie One calls per run: hybrid 7, background 3-4, background
learned 2.

**Learning simulation (2026-12-06, user: "leaving them to your decision"):** Claude approved, as the user via
`02_review_proposal.sql`, six rules: KB-O18 C19 DISPUTE (contract rates prevail over the carrier advisory), KB-O19
C22 ACCEPT (2% credit), KB-O20 C04, KB-O21 C10, KB-O22 C17, KB-O23 C20 (all DISPUTE); rejected P-0f76f98dd4 (C05
"never booked": it is the sister company's) -> KB-O24 REJECTED; 16 duplicate proposals of those classes SUPERSEDED.
(A first try closed the six by mistake as well, when a `cd` failed; they were reopened and then approved.)
Outside key: matching the approved rule counts as right (`ALSO_RIGHT`).

| Step | Run | Result |
|---|---|---|
| audit | `JUDGE-20261206-043506` (04:31) | judge **18/21 right, 0 wrong**: each of the six matched its new rule; C18 no class; 3 left (C03, C07, C14: rules exist, judge unsure) |
| background | `AGENT-NATIVE-20261206-043722` (04:37) | native **20 s, 3/3 right** (all HIGH); research: nothing UNEXPLAINED, **0 Genie One calls**; job 1 min 30 s |

**Learning curve, Genie One calls per run:** hybrid 7 -> background 3-4 -> two cases learned 2 -> all learned 0.
Agent time: 183-249 s (hybrid) -> ~55 s -> 20 s. **21/21, 0 wrong.**

- B2: native left 4 UNEXPLAINED (the 3 outside + C22 DISCOUNT, which it proposed in B1). Research: C18 right (depot),
  C19 UNEXPLAINED (accepted), **C05 missed: Genie One found no booking** for RHBL2699990 (good question, as in run
  160224), C22 still UNEXPLAINED (no document for the discount, as expected; a rule is the answer, not data).
- **Genie One missed the sister company on C05 twice today** (`160224` and B2), each time with a good question;
  in the other runs that asked it, it found it. A miss rate to measure over more runs, not a fixed figure.
- H1 misses C04, C17, C22: on each it asked Genie One "is there a document that allows this?", found none and
  deferred to a person (UNEXPLAINED) where native alone proposes a DISPUTE. Asking Genie One there cost time and made
  the answer worse. All 3 outside classes right (C05 with 2 calls).
- B1: native left exactly the 3 outside classes UNEXPLAINED; research got all 3 (C05 sister company, C18 depot
  dates -> KB-O12, C19 advisory -> UNEXPLAINED, accepted).

### Outside-data runs rescored on the final key (2026-12-06, for the article)

`score.py` now maps an older run's answer on a class that no longer exists (C18, since the depot source) to the one
cause that is gone. On `answer_key_outside.json` as it stands (C19 "unexplained" also right, approved rules also
right), on `JUDGE-20261128-051129`: native `140310` **7/9** (was 6/9 before C19's decision); Genie One alone `152132`
**8/9**, `100957` **5/9** (were 7/9, 4/9); hybrid `153918` 8/9, `104249` 9/9, `105711` 9/9, `130932` 8/9, `140207` 9/9,
all 0 wrong. The article uses these.

### Review app (built 2026-11-30, uncommitted until the user says so)

- Reads with the reviewer's own token: runs, classes (judge-settled and agent-researched), open proposals (the judge's
  by class, since a proposal keeps the run that first made it; the agent's by run), lines, knowledge base, value map.
  Checked against the real tables: 21 classes (12 judge, 9 agent), 10 open proposals (6 judge value maps, 4 native
  rules), 3 classes left open by native (ORPHAN, rate ANATOLIA THC, BILLED_ONLY DET).
- Approve / edit / reject: same effect as `src/review/02_review_proposal.sql`; the proposal keeps the agent's text and
  notes the edited fields and the new KB key; on approval, the class's other open proposals become SUPERSEDED.
  Row counts of these writes checked on a throwaway table (dropped). **No real proposal approved.**
- Second opinion: starts `logistics_agents_job` with `design=genie`, the class, `second_opinion=yes` (run ids
  `AGENT-GENIE-2ND-...`, kept apart from measured runs); its verdict and proposal show next to the native one.
- Re-run: starts `logistics_audit_job`.

## Next, in order

1. ~~Open the review app, test its read paths~~ done 2026-11-30: 21 / 12 / 9 / 10 on the header, 10 proposals, 3
   classes left open with the Genie button, class details, knowledge base, audit job runs. Second-opinion changes
   deployed to dev (job parameters `class_id`, `second_opinion`; app resource `agents-job`); **commit when the user
   says so**. Not yet clicked: Approve / Reject (step 3), Genie second opinion, Start the audit job.
2. ~~**DBU** per design~~ read 2026-11-30 13:35 from `system.billing.usage` and `system.serving.endpoint_usage`:

   | DBU, 9 classes | native (hour 06) | LangChain (hour 07) | Genie Agent (hour 08) |
   |---|---|---|---|
   | Claude, model serving (`PREMIUM_ANTHROPIC_MODEL_SERVING`) | 10.68 | 10.68 | - |
   | Genie (`GENIE_FREE_USAGE`, run_as the user) | - | - | 26.78 |
   | embeddings + AI Gateway | 0.002 | 0.001 | - |
   | job compute (serverless) | 0.027 | 0.025 | - (ran from this PC) |
   | **agent total** | **10.71** (1.19 per class) | **10.71** (1.19 per class) | **26.78** (2.98 per class) |
   | warehouse 75c91e4a5d3122e2, whole hour | 1.01* | 0.25 | 0.80 |

   Model-serving rows carry no user; `endpoint_usage` shows every Claude request in hours 06-07 was the user's, and
   requests and tokens equal what the runs recorded (native 30 calls, 285,394 in / 10,897 out; LangChain 30 calls,
   280,603 in / 11,848 out). No Claude request in hours 08-09: Genie uses its own models.
   \* hour 06 also holds the two Genie smoke tests (GENIE 6.13 DBU, not counted above) and their queries; without
   `system.query.history` (no access; the metastore owner can grant it) the warehouse cannot be split by query.
   Reported in DBU only. The Genie One test (hour 09) was not billed yet at 13:35.
3. **Approve** the proposals in the review app, re-run `logistics_audit_job`, and check: an approved value map makes
   its class disappear (gold joins `value_map`); an approved KB rule keeps its class, which the judge now settles as
   KB_MATCH with the new entry (if its scope fits and the judge reaches 0.75). Then run native on the new judge run.
4. Write-up (executive summary drafted 2026-11-30; video `Selins-Invoice-Pile.mp4`). A walkthrough of one invoice
   (Anatolia AB-2611-0417, its six causes from file to decision) was published as a private page on 2026-12-02.
5. Optional: run native on the discount class (C22) from `JUDGE-20261202-131218`, as a separate run from the
   measured ones.

**Idea to develop later (2026-11-30): the second opinion should bring more sources, not the same tables.** The Genie
Agent over the audit's own 10 tables added nothing (7/9 at 2.5x native's DBU). The classes native leaves open need
sources outside the audit: ORPHAN -> a sister company's or SAP bookings in another catalog; BILLED_ONLY DET (missing
empty return) -> a depot / terminal event feed owned by another team; scattered THC amounts -> carrier circulars and
terminal tariffs (large documents); "who pays destination THC?" -> the sale's Incoterm (SAP sales order) plus the
shipper's own Incoterms guide (the ICC text is copyrighted: use a licensed copy or an internal guide). Route the
second-opinion button to Genie One with a question built from the class; bring large documents in as Knowledge Pages
of the domain (no always-on index) and tag the other catalogs' tables into the domain. Test idea: plant one outside
source per open class in the synthetic data and score Genie One on the three. Possible closing section for the blog:
the agent handles the audit's own data, Genie One reaches the rest of the company.

Optional, not built: vision fallback for scans that fail the quality check; enforcing the invoice total check as a
stop (today a warning); the second opinion through Genie One instead of the Genie Agent; contract-term approval in
the review app.

## How to resume

- Profile `westeurope-poc`; warehouse 75c91e4a5d3122e2 (not the Retail Demo Warehouse).
- Schema `poc_workspace.sbx_cihan_giray_oner_logistics`; bundle `ws_cihan_giray_oner_logistics` (dev target).
- Jobs are paused in dev: start them with `databricks bundle run <job> -t dev`.
- After reloading the shipper tables (`01_shipper_tables.sql`) or a full pipeline refresh, re-apply
  `src/setup/04_semantics.sql` (comments and keys); after changing `genie_functions.sql`, run
  `python genie_space.py functions`, then `build`, `validate`, `update`.
- Deploy with `databricks bundle deploy -t dev` (this also updates the review app).
- The review app bills while it runs: `databricks apps stop audit-review-cihan-giray-oner -p westeurope-poc`.
