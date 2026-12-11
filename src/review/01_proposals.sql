-- Review, step 1: every proposal waiting for a person, in one table.
--   kind VALUE_MAP  a carrier wording or code means one of our charge items or container types (judge, agents)
--   kind KB_ENTRY   a new knowledge base rule that explains a class (agents)
--   kind SOURCE     an outside table an agent found through Genie One (DESIGN.md 7; columns source_*, added by
--                   src/review/sources.py, which also proposes each one's adapter)
-- Proposals are never applied here: 02_review_proposal.sql applies one after a person decides.
-- This file adds the latest judge run's VALUE_MAP_PROPOSAL verdicts; the agents add theirs the same way. A proposal
-- already in the table (same id: same kind, carrier and content) is not added again, whatever its status.

CREATE TABLE IF NOT EXISTS poc_workspace.sbx_cihan_giray_oner_logistics.proposals (
  proposal_id      STRING    COMMENT 'P- and the first 10 characters of a hash of its content',
  proposed_at      TIMESTAMP,
  proposed_by      STRING    COMMENT 'JUDGE, NATIVE, LANGCHAIN or GENIE',
  source_run_id    STRING,
  class_id         STRING,
  class_label      STRING,
  kind             STRING    COMMENT 'VALUE_MAP, KB_ENTRY or SOURCE',
  -- VALUE_MAP
  map_type         STRING    COMMENT 'CHARGE or CONTAINER_TYPE',
  carrier_id       STRING,
  carrier_value    STRING,
  standard_value   STRING,
  -- KB_ENTRY
  title            STRING,
  explanation      STRING,
  scope_carrier    STRING,
  scope_item       STRING,
  scope_field_or_category STRING,
  action           STRING    COMMENT 'ACCEPT or DISPUTE',
  -- why
  rationale        STRING,
  confidence       DOUBLE,
  -- the person's decision
  status           STRING    COMMENT 'PROPOSED, APPROVED, REJECTED or SUPERSEDED (another proposal for the class was approved)',
  reviewed_by      STRING,
  reviewed_at      TIMESTAMP,
  review_note      STRING
) COMMENT 'Proposals from the judge and the agents, and the decision a person made on each.';

MERGE INTO poc_workspace.sbx_cihan_giray_oner_logistics.proposals t
USING (
  SELECT
    concat('P-', left(sha2(concat_ws('|', 'VALUE_MAP', map_type, carrier_id, carrier_value, standard_value), 256), 10))
                                                                     AS proposal_id,
    current_timestamp() AS proposed_at, 'JUDGE' AS proposed_by, run_id AS source_run_id, class_id, class_label,
    'VALUE_MAP' AS kind, map_type, carrier_id, carrier_value, standard_value,
    CAST(NULL AS STRING) AS title, CAST(NULL AS STRING) AS explanation, CAST(NULL AS STRING) AS scope_carrier,
    CAST(NULL AS STRING) AS scope_item, CAST(NULL AS STRING) AS scope_field_or_category, CAST(NULL AS STRING) AS action,
    rationale, confidence,
    'PROPOSED' AS status, CAST(NULL AS STRING) AS reviewed_by, CAST(NULL AS TIMESTAMP) AS reviewed_at,
    CAST(NULL AS STRING) AS review_note,
    CAST(NULL AS STRING) AS source_location, CAST(NULL AS STRING) AS source_role, CAST(NULL AS STRING) AS source_supplied,
    CAST(NULL AS STRING) AS source_adapter, CAST(NULL AS STRING) AS source_select, CAST(NULL AS STRING) AS source_problems
  FROM (
    SELECT v.run_id, v.class_id, v.class_label, v.rationale, v.confidence, v.choice AS standard_value,
           c.carrier_id, c.code_text AS carrier_value,
           CASE WHEN c.category = 'UNMAPPED_WORDING' THEN 'CHARGE' ELSE 'CONTAINER_TYPE' END AS map_type
    FROM poc_workspace.sbx_cihan_giray_oner_logistics.judge_verdicts v
    JOIN poc_workspace.sbx_cihan_giray_oner_logistics.class_evidence c USING (class_id)
    WHERE v.verdict = 'VALUE_MAP_PROPOSAL'
      AND v.run_id = (SELECT max(run_id) FROM poc_workspace.sbx_cihan_giray_oner_logistics.judge_verdicts)
  )
) n
ON t.proposal_id = n.proposal_id
WHEN NOT MATCHED THEN INSERT *;
