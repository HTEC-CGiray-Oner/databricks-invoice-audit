-- Bronze: the shipper's service contracts, parsed once. Read once into silver_contract_terms_proposed, which a
-- person checks before it becomes contract_terms (src/setup/03_approve_contract_terms.sql).

CREATE OR REFRESH STREAMING TABLE bronze_contract_documents (
  CONSTRAINT parsed_without_error EXPECT (coalesce(cast(parsed:error_status AS STRING), '') IN ('', '[]'))
)
COMMENT 'One row per contract PDF, parsed once with ai_parse_document v2.0.'
TBLPROPERTIES ('pipelines.reset.allowed' = 'false')
AS SELECT
  path,
  regexp_extract(path, '([^/]+)$', 1)                AS file_name,
  sha2(content, 256)                                 AS content_sha256,
  ai_parse_document(content, map('version', '2.0'))  AS parsed,
  current_timestamp()                                AS parsed_at
FROM STREAM read_files('${logistics.volume}/contracts/', format => 'binaryFile', pathGlobFilter => '*.pdf');
