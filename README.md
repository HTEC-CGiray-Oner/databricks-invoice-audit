# Ocean freight invoice audit on Databricks

A proof of concept: carrier invoices (PDF, scans, XML) are checked against a shipper's bookings, container events and
contract, end to end on Databricks. AI functions read the documents, SQL compares the charges, an `ai_query` judge
settles what approved rules explain, and agents work on what is left. Four agent designs were compared on the open
cases: a custom agent, a curated Genie Agent, Genie One alone, and the custom agent asking Genie One in the
background. What a person approves is kept in governed tables and reused on the next run.

All data is simulated: three fictional carriers, seven invoices, one contract and 22 planted causes with an answer key.

![The audit loop: new invoices, judge, custom agent, Genie One research, a person's approval, and the next run](docs/loop.png)

## Where to start

| Read | For |
|---|---|
| [RESULTS.md](RESULTS.md) | the measured results on one page: each design's score, time and DBU, and the learning loop |
| [GENIE_MISSES.md](GENIE_MISSES.md) | where the Genie designs missed, case by case, and why: the setup more than the model |
| [GENIE_ONE.md](GENIE_ONE.md) | calling Genie One from an agent: what worked, what to watch for, the API, where context belongs |
| [DESIGN.md](DESIGN.md) | how it is built: sources, pipeline steps, judge, agent designs, learning loop (sections 7 and 8) |
| [SETUP.md](SETUP.md) | building it in your own workspace, step by step |
| [STATUS.md](STATUS.md) | the lab notebook: every run with its id, score, timing and DBU, in date order |

## The agent designs at a glance

The judge settles what approved rules explain; the agents work on the rest. All designs run on Databricks.

| Design | How it is built | What it can see | Result ([RESULTS.md](RESULTS.md)) |
|---|---|---|---|
| Custom agent | Python in a Lakeflow Job task: Claude Sonnet on Model Serving through the Databricks SDK's OpenAI-compatible client, a hand-written loop, 7 read-only SQL tools, at most 12 calls, answers checked in code ([run.py](src/agents/run.py), [designs.py](src/agents/designs.py), [tools.py](src/agents/tools.py), [verdict.py](src/agents/verdict.py)) | the audit's tables, through its tools | 9 of 9 on the audit's own data, 60 s, 10.71 DBU |
| Genie Agent | a curated Genie space, no agent code ([genie_space.py](src/agents/genie_space.py), [genie.py](src/agents/genie.py)) | the 10 tables and 7 trusted functions it is curated with | 7 of 9, 0 wrong after curation |
| Genie One alone | the case and the instructions, a new conversation per case ([genie_one.py](src/agents/genie_one.py)) | everything the caller can read, and the Genie Ontology | 8 of 9; on outside data 8 then 5 of 9 with the same prompt |
| Hybrid | the custom agent with an eighth tool, `ask_genie_one` (`run.py --genie-one yes`) | its tools, plus whatever Genie One finds | 8 to 9 of 9 on outside data; answers wait 3–4 min on Genie One |
| Background | two tasks of one job: the custom agent alone, then a research task with `ask_genie_one` for what it left unexplained (`research=yes`) | the same as the hybrid, only where needed | 20 of 22 over two runs, answers in about 1 min |

The setup favoured the custom agent: its prompt was written first, it got the case evidence up front, and its answer
checks ran with retries. [Reading the comparison fairly](RESULTS.md#reading-the-comparison-fairly) sets out what each
design was given and why the gap may be smaller than the scores suggest.

Two lessons carried through every design: rules that matter are enforced in code, not only in the prompt
([verdict.py](src/agents/verdict.py) and the check in [run.py](src/agents/run.py)), and every rule or source an agent
proposes waits for a person's approval before any later run uses it.

## Folder map

| Path | What it holds |
|---|---|
| `databricks.yml`, `resources/` | the bundle: the pipeline, three Lakeflow Jobs (audit, agents, Pages) and the review app |
| `src/setup/` | one-time SQL: schema, the shipper's tables, contract terms and their approval |
| `src/pipeline/` | the Lakeflow Spark Declarative Pipeline: bronze (`ai_parse_document`), silver (`ai_extract`), gold (SQL compare, no AI) |
| `src/judge/` | the judge: class text, vectors, evidence per class, one `ai_query` per class, outcome |
| `src/agents/` | the agent designs: `run.py` (custom agent, hybrid, background research task), `tools.py` (seven read-only SQL tools), `verdict.py` (the checks every answer must pass), `genie.py` / `genie_space.py` (Genie Agent), `genie_one.py` (Genie One alone) |
| `src/review/` | proposals for a person: SQL for listing and deciding them, `sources.py` for approved outside sources |
| `src/app/` | the review app (Streamlit): approve or reject rules, mappings and sources |
| `src/ontology/` | the Genie Ontology domain and its Pages, generated from approved rules |
| `data_gen/` | the simulated data: `generate.py` (invoices, contract, tables, answer key), `outside_sources.py` (data placed outside the audit's tables), `score.py` (scores runs against the answer key) |
| `docs/` | the loop diagram (Mermaid source `loop.mmd` and `loop.png`) |

`data_gen/out/` (the generated files and answer keys) is not committed; `python data_gen/generate.py` recreates it.

## How the Genie Agent was curated

The Genie Agent is configured as code: `src/agents/genie_space.py build` writes
[genie_space.json](src/agents/genie_space.json), and `update` pushes it to the Agent. The curation follows the
platform's layers, kept general rather than shaped by the cases it missed:

| Layer | What it holds | File |
|---|---|---|
| Tables | 10 tables: the shipper's 7 source tables and 3 gold tables | [genie_space.json](src/agents/genie_space.json) |
| Unity Catalog metadata | table comments that say which data is authoritative and which is an unchecked draft, 60+ column comments, informational keys (5 primary, 4 foreign) | [04_semantics.sql](src/setup/04_semantics.sql) |
| Trusted functions | the custom agent's 7 tools as Unity Catalog table functions with the same logic: `class_lines`, `container_story`, `invoice_lines`, `carrier_terms`, `kb_search`, `value_map_search`, `related_classes` | [genie_functions.sql](src/agents/genie_functions.sql) |
| Example SQL | 7 question and SQL pairs that call those functions, for example "Which contract terms applied to a carrier's charge on a date?" | [genie_space.py](src/agents/genie_space.py) |
| Join specs | 7 joins between the tables, so the Agent does not guess keys | [genie_space.py](src/agents/genie_space.py) |
| Instructions | 40 lines: the task, the constraints (advisory only, never assign fault, never cite a rejected rule), what each table means, and a paragraph to prefer the trusted functions | [genie_instructions.md](src/agents/genie_instructions.md) |
| Sample questions | 3 starters shown to people, for example "Which approved knowledge base entry explains this difference?" | [genie_space.py](src/agents/genie_space.py) |

Left out on purpose: metric views and SQL snippets (the audit decides charges, not totals, so they would only widen
the sources) and certification (authority is stated in the comments instead).

What it changed, on the same 9 open cases ([STATUS.md](STATUS.md), 2026-12-03):

| | Before curation | After curation |
|---|---|---|
| Right | 7 of 9 | 7 of 9 |
| Wrong | 2 (dispute rules a person might approve) | 0 |
| Left to a person | 0 | 2 |

The trusted functions were used in 26 of 53 queries. Curation made the Agent safer rather than more accurate: it
stopped proposing wrong rules and handed what it could not prove to a person, the better way to fail in an audit.

To set it up: `python genie_space.py functions` (creates the functions), then `build`, `validate` (runs `EXPLAIN` on
every example query), `create` and `tag` (puts the Agent in the Ontology domain).

## Running it

The bundle deploys the pipeline, the jobs and the review app; the one-time setup (schema, data upload, the shipper's
tables, the contract approval, the Genie Agent and the Ontology domain) is run by hand. [SETUP.md](SETUP.md) has the
steps in order. The scripts that create the Genie Agent and the Ontology domain write their ids to
`genie_space_id.txt` and `domain_id.txt`.

Current state: the workspace objects (jobs, pipeline, app, Genie spaces, warehouse) were removed after the tests;
the tables and volumes are kept. A new run needs a fresh deploy and a warehouse id.

## Known follow-ups

- `ask_genie_one` in `src/agents/run.py` calls an internal Genie One route; move it to the documented
  `POST /api/2.0/genie/one/responses` (Beta), with stream recovery, or to the Genie One MCP server (GA). See
  [GENIE_ONE.md](GENIE_ONE.md#the-api).
- Production would run under a service principal with OAuth M2M and read-only grants on every source Genie One should
  find.
- The catalog and schema are written into the SQL and Python files; making them variables would let the case run in
  any schema without a find-and-replace.
- The job that publishes approved rules as Ontology Pages (`logistics_pages_job`) is built but was not run on the
  rules approved in the tests.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
