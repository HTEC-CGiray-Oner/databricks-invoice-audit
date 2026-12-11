-- Judge, step 2: embeddings, computed once per text and kept (a cache, not a view).
--   reference_vectors  the knowledge base's entries (title + explanation) and the charge catalogue (code, name,
--                      definition)
--   class_vectors      each class's search_text (purpose SEARCH) and, where it has one, its code_text (purpose CODE)
-- A MERGE embeds only rows whose text is new or changed (text_hash), so a re-run with the same classes and the same
-- knowledge costs no model call. Endpoint: databricks-gte-large-en (1024 wide), as in today's engine.

CREATE TABLE IF NOT EXISTS poc_workspace.sbx_cihan_giray_oner_logistics.reference_vectors (
  source      STRING COMMENT 'KB or CATALOGUE',
  ref_key     STRING COMMENT 'entry_key of the knowledge base, item of the catalogue',
  text        STRING,
  text_hash   STRING,
  vector      ARRAY<FLOAT>,
  embedded_at TIMESTAMP
) COMMENT 'Embeddings of the knowledge base and the charge catalogue, one per text.';

MERGE INTO poc_workspace.sbx_cihan_giray_oner_logistics.reference_vectors t
USING (
  SELECT s.source, s.ref_key, s.text, sha2(s.text, 256) AS text_hash,
         CAST(ai_query('databricks-gte-large-en', s.text) AS ARRAY<FLOAT>) AS vector,
         current_timestamp() AS embedded_at
  FROM (
    SELECT 'KB' AS source, entry_key AS ref_key, concat(title, '. ', explanation) AS text
    FROM poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base
    UNION ALL
    SELECT 'CATALOGUE', item, concat(item, ' - ', name, '. ', definition)
    FROM poc_workspace.sbx_cihan_giray_oner_logistics.charge_catalogue
  ) s
  LEFT ANTI JOIN poc_workspace.sbx_cihan_giray_oner_logistics.reference_vectors r
    ON r.source = s.source AND r.ref_key = s.ref_key AND r.text_hash = sha2(s.text, 256)
) n
ON t.source = n.source AND t.ref_key = n.ref_key
WHEN MATCHED THEN UPDATE SET *
WHEN NOT MATCHED THEN INSERT *;

CREATE TABLE IF NOT EXISTS poc_workspace.sbx_cihan_giray_oner_logistics.class_vectors (
  class_id    STRING,
  purpose     STRING COMMENT 'SEARCH (search_text) or CODE (code_text)',
  text        STRING,
  text_hash   STRING,
  vector      ARRAY<FLOAT>,
  embedded_at TIMESTAMP
) COMMENT 'Embeddings of the difference classes, one per class and purpose.';

MERGE INTO poc_workspace.sbx_cihan_giray_oner_logistics.class_vectors t
USING (
  SELECT s.class_id, s.purpose, s.text, sha2(s.text, 256) AS text_hash,
         CAST(ai_query('databricks-gte-large-en', s.text) AS ARRAY<FLOAT>) AS vector,
         current_timestamp() AS embedded_at
  FROM (
    SELECT class_id, 'SEARCH' AS purpose, search_text AS text
    FROM poc_workspace.sbx_cihan_giray_oner_logistics.class_text
    UNION ALL
    SELECT class_id, 'CODE', code_text
    FROM poc_workspace.sbx_cihan_giray_oner_logistics.class_text WHERE code_text IS NOT NULL
  ) s
  LEFT ANTI JOIN poc_workspace.sbx_cihan_giray_oner_logistics.class_vectors r
    ON r.class_id = s.class_id AND r.purpose = s.purpose AND r.text_hash = sha2(s.text, 256)
) n
ON t.class_id = n.class_id AND t.purpose = n.purpose
WHEN MATCHED THEN UPDATE SET *
WHEN NOT MATCHED THEN INSERT *;
