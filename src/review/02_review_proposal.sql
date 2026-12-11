-- Review, step 2: a person approves or rejects ONE proposal. Run it in the SQL editor: it asks for three parameters.
--   :proposal_id  e.g. P-1a2b3c4d5e (see 03_open_proposals.sql)
--   :decision     APPROVE or REJECT
--   :note         why, in a few words (may be empty)
-- What it does:
--   1. records the decision on the proposal: status, reviewed_by (you), reviewed_at, note; only if still PROPOSED
--   2. VALUE_MAP approved   -> a row in value_map
--      KB_ENTRY approved    -> a row in knowledge_base, status APPROVED (next free KB-Onn)
--      KB_ENTRY rejected    -> a row in knowledge_base, status REJECTED, so the agents see it was rejected
--      SOURCE approved      -> a row in approved_sources (table, role, adapter); refused if the adapter has
--                              problems (src/review/sources.py adapt); used after sources.py sync
--      VALUE_MAP or SOURCE rejected -> nothing else
-- Afterwards: logistics_pages_job rebuilds the Pages (it starts on a change to value_map or knowledge_base), and the
-- next run of logistics_audit_job compares with the new rows.
-- Note: src/setup/01_shipper_tables.sql reloads value_map and knowledge_base from the CSVs and would drop approved
-- rows; it is for the first load only.

SELECT assert_true(upper(:decision) IN ('APPROVE', 'REJECT'), 'decision must be APPROVE or REJECT');

SELECT assert_true(
  EXISTS (SELECT 1 FROM poc_workspace.sbx_cihan_giray_oner_logistics.proposals
          WHERE proposal_id = :proposal_id AND status = 'PROPOSED'),
  'no open proposal with this id');

SELECT assert_true(
  NOT EXISTS (SELECT 1 FROM poc_workspace.sbx_cihan_giray_oner_logistics.proposals
              WHERE proposal_id = :proposal_id AND kind = 'SOURCE' AND upper(:decision) = 'APPROVE'
                AND (source_select IS NULL OR source_problems IS NOT NULL)),
  'this source has no checked adapter: run src/review/sources.py adapt, or reject it');

UPDATE poc_workspace.sbx_cihan_giray_oner_logistics.proposals
SET status      = CASE upper(:decision) WHEN 'APPROVE' THEN 'APPROVED' ELSE 'REJECTED' END,
    reviewed_by = current_user(),
    reviewed_at = current_timestamp(),
    review_note = nullif(:note, '')
WHERE proposal_id = :proposal_id AND status = 'PROPOSED';

INSERT INTO poc_workspace.sbx_cihan_giray_oner_logistics.value_map (map_type, carrier_id, carrier_value, standard_value)
SELECT p.map_type, p.carrier_id, p.carrier_value, p.standard_value
FROM poc_workspace.sbx_cihan_giray_oner_logistics.proposals p
WHERE p.proposal_id = :proposal_id AND p.kind = 'VALUE_MAP' AND p.status = 'APPROVED'
  AND NOT EXISTS (SELECT 1 FROM poc_workspace.sbx_cihan_giray_oner_logistics.value_map v
                  WHERE v.map_type = p.map_type AND v.carrier_id = p.carrier_id AND v.carrier_value = p.carrier_value);

INSERT INTO poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base
  (entry_key, title, explanation, status, scope_carrier, scope_item, scope_field_or_category, criterion, action)
SELECT
  (SELECT concat('KB-O', lpad(CAST(max(CAST(substr(entry_key, 5) AS INT)) + 1 AS STRING), 2, '0'))
   FROM poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base),
  p.title, p.explanation, p.status, p.scope_carrier, p.scope_item, p.scope_field_or_category,
  '{"kind": "note"}', p.action
FROM poc_workspace.sbx_cihan_giray_oner_logistics.proposals p
WHERE p.proposal_id = :proposal_id AND p.kind = 'KB_ENTRY' AND p.status IN ('APPROVED', 'REJECTED')
  AND NOT EXISTS (SELECT 1 FROM poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base k
                  WHERE k.title = p.title);

INSERT INTO poc_workspace.sbx_cihan_giray_oner_logistics.approved_sources
SELECT p.proposal_id, p.source_location, p.source_role, p.source_adapter, p.source_select, p.source_supplied,
       'APPROVED', current_user(), current_timestamp()
FROM poc_workspace.sbx_cihan_giray_oner_logistics.proposals p
WHERE p.proposal_id = :proposal_id AND p.kind = 'SOURCE' AND p.status = 'APPROVED'
  AND NOT EXISTS (SELECT 1 FROM poc_workspace.sbx_cihan_giray_oner_logistics.approved_sources a
                  WHERE a.location = p.source_location AND a.role = p.source_role AND a.status = 'APPROVED');
