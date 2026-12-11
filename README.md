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
