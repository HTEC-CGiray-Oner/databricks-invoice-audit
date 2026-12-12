# Setting it up

How to build the case in your own Databricks workspace. The bundle deploys what runs on every audit; the one-time
setup is a set of scripts run by hand, in the order below.

This order is written from how the case was built and run. It has not been replayed from scratch in a new workspace,
so expect to adjust a step or two.

## What you need

- A Databricks workspace with Unity Catalog, serverless jobs and pipelines, and a SQL warehouse.
- The pay-per-token endpoints `databricks-claude-sonnet-5-5` (the judge and the custom agent) and
  `databricks-gte-large-en` (embeddings).
- For the Genie One designs: Genie One, and the Genie One API preview turned on by a workspace admin (see
  [GENIE_ONE.md](GENIE_ONE.md)).
- The Databricks CLI with a profile for the workspace, and Python 3.11 or later with `databricks-sdk`.

## Point it at your workspace

| What | Where |
|---|---|
| The workspace | your CLI profile: `-p <profile>` on every command, or `DATABRICKS_CONFIG_PROFILE` |
| The SQL warehouse | `warehouse_id` in [databricks.yml](databricks.yml) for the jobs and the app; `LOGISTICS_WAREHOUSE_ID` for the scripts you run locally |
| The catalog and schema | `catalog` and `schema` in [databricks.yml](databricks.yml) for the bundle. The SQL and Python files name `poc_workspace.sbx_cihan_giray_oner_logistics` directly, so a different schema needs a find-and-replace across `src/` and `data_gen/` |

Python code running inside a job reads the warehouse id from the defaults in `src/agents/data.py` and
`src/ontology/pages.py`, not from your environment: change those two defaults too.

## Steps

1. **Create the schema**: run [src/setup/00_schema.sql](src/setup/00_schema.sql) on the warehouse. It's created by
   hand so that development mode doesn't add its `dev_<user>_` prefix.
2. **Deploy the bundle**: `databricks bundle deploy -p <profile>`. This creates the volume, the pipeline, the three
   jobs and the review app. Jobs stay paused in the dev target.
3. **Generate the data**: `python data_gen/generate.py` writes the invoices, the contract and the shipper's tables to
   `data_gen/out/`. A fixed seed gives the same files every time.
4. **Upload it to the volume** `/Volumes/<catalog>/<schema>/carrier_documents`:

   ```
   V=dbfs:/Volumes/poc_workspace/sbx_cihan_giray_oner_logistics/carrier_documents
   databricks fs cp data_gen/out/pdfs/contract_2026.pdf $V/contracts/ -p <profile>
   databricks fs cp data_gen/out/pdfs/ $V/inbox/ -r -p <profile>        # then delete contract_2026.pdf from inbox/
   for t in bookings container_events carriers charge_catalogue value_map knowledge_base; do
     databricks fs cp data_gen/out/tables/$t.csv $V/shipper_tables/ -p <profile>
   done
   ```

   Don't upload the `*_truth.csv` files or the answer keys: they hold the answers the agents are scored against.
5. **Load the shipper's tables**: [01_shipper_tables.sql](src/setup/01_shipper_tables.sql), then
   [02_contract_terms.sql](src/setup/02_contract_terms.sql), which creates the empty approved-terms table.
6. **Read the contract**: run `logistics_audit_job` once. The pipeline proposes contract terms in
   `silver_contract_terms_proposed`.
7. **Approve the terms**: check the proposed terms against the contract PDF, then run
   [03_approve_contract_terms.sql](src/setup/03_approve_contract_terms.sql). This is the first human approval.
8. **Add the business meaning**: [04_semantics.sql](src/setup/04_semantics.sql) adds the table and column comments
   and the informational keys. Run it again after reloading the shipper's tables or a full pipeline refresh.
9. **Run the audit**: `logistics_audit_job` again. The pipeline now computes the expected charges, compares them with
   the bills, and the judge settles what the approved rules explain. Note the judge run id it prints.
10. **Build the Genie Agent** (optional, for the Genie designs), from `src/agents/`: `python genie_space.py functions`,
    then `build`, `validate`, `create` and `tag`. See
    [How the Genie Agent was curated](README.md#how-the-genie-agent-was-curated).
11. **Build the Ontology domain and its Pages** (optional), from `src/ontology/`: `python pages.py domain`, then
    `python pages.py sync`.
12. **Add the outside data** (optional, for the outside-data tests): `python data_gen/outside_sources.py all`. It
    creates a second schema with the sister company's bookings and the depot's gate moves, and the advisory Page.
13. **Run the agents**: `databricks bundle run logistics_agents_job -p <profile> --params
    design=native,judge_run_id=<the judge run id>`. Add `research=yes` for the background design, or `genie_one=yes`
    for the hybrid.
14. **Score**: `python data_gen/score.py <judge run id> <agent run id>`. For the outside-data tests, set
    `ANSWER_KEY=answer_key_outside.json` first.
15. **Approve what the agents propose**: in the review app, or with
    [src/review/02_review_proposal.sql](src/review/02_review_proposal.sql). Run the audit job again to see the
    approvals reused.

## Before measuring Genie One

Delete the Genie One history first. Its memory carries across conversations and changes repeated runs (see
[GENIE_ONE.md](GENIE_ONE.md)).

## What it costs

The review app bills while it runs; stop it when you're done: `databricks apps stop <app name> -p <profile>`. For
the cost of each design, see [RESULTS.md](RESULTS.md).
