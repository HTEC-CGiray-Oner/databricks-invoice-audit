# Ocean freight invoice audit on Databricks

A proof of concept: carrier invoices (PDF, scans, XML) are checked against a shipper's bookings, container events and
contract, end to end on Databricks. AI functions read the documents, SQL compares the charges, an `ai_query` judge
settles what approved rules explain, and agents work on what is left. Four agent designs were compared on the open
cases: a custom agent, a curated Genie Agent, Genie One alone, and the custom agent asking Genie One in the
background. What a person approves is kept in governed tables and reused on the next run.

All data is simulated: three fictional carriers, seven invoices, one contract and 22 planted causes with an answer key.

## Where to start

| Read | For |
|---|---|
| [DESIGN.md](DESIGN.md) | how it is built: sources, pipeline steps, judge, agent designs, learning loop (sections 7 and 8) |
| [STATUS.md](STATUS.md) | the lab notebook: every run with its id, score, timing and DBU, in date order |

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

Deploy with the Databricks CLI from this folder: `databricks bundle deploy` (dev is the default target), then run
`logistics_audit_job` and `logistics_agents_job`. The bundle needs a SQL warehouse id in `databricks.yml`
(`warehouse_id`) and the schema created once by hand (`src/setup/00_schema.sql`). The scripts that create
the Genie Agent and the Ontology domain write their ids to `genie_space_id.txt` and `domain_id.txt`.

Current state: the workspace objects (jobs, pipeline, app, Genie spaces, warehouse) were removed after the tests;
the tables and volumes are kept. A new run needs a fresh deploy and a warehouse id.

## Known follow-ups

- `ask_genie_one` in `src/agents/run.py` calls an internal Genie One route; move it to the documented
  `POST /api/2.0/genie/one/responses`.
- Production would run under a service principal with read-only grants on every source Genie One should find.

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE) for details.
