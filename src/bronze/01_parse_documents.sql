-- Bronze, step 1 (first test, run by hand on the SQL warehouse): read every document once, by the router in
-- DESIGN.md. PDFs and scans go through ai_parse_document (OCR included); XML e-invoices are read without AI
-- (02_read_einvoices.sql). One row per file; the parsed VARIANT is kept whole so later steps never parse again.
-- Becomes the bronze table of the Lakeflow pipeline once the test passes.

CREATE OR REPLACE TABLE poc_workspace.sbx_cihan_giray_oner_logistics.bronze_documents
COMMENT 'One row per carrier invoice or contract file, parsed once (ai_parse_document v2.0).'
AS
SELECT
  path,
  regexp_extract(path, '/carrier_documents/([^/]+)/', 1)              AS folder,       -- inbox | contracts
  regexp_extract(path, '([^/]+)$', 1)                                 AS file_name,
  CASE WHEN path LIKE '%\_scan.pdf' THEN 'scan' ELSE 'pdf' END        AS source_format, -- the test data names scans;
                                                                                       -- the pipeline decides by text layer
  'ai_parse_document'                                                 AS parse_method,
  length                                                              AS file_bytes,
  ai_parse_document(content, map('version', '2.0'))                   AS parsed,
  current_timestamp()                                                 AS parsed_at
FROM read_files('/Volumes/poc_workspace/sbx_cihan_giray_oner_logistics/carrier_documents/{inbox,contracts}/*.pdf',
                format => 'binaryFile');
