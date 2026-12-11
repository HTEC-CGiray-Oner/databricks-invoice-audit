-- Bronze: every invoice PDF or scan that lands in the inbox, parsed ONCE (Auto Loader remembers what it has read).
-- Route of DESIGN.md: PDFs and scans -> ai_parse_document (OCR inside). A PDF without fonts has no text layer:
-- it is a scan. pipelines.reset.allowed = false: a full refresh must never re-parse (and re-pay) every file.

CREATE OR REFRESH STREAMING TABLE bronze_documents (
  CONSTRAINT parsed_without_error EXPECT (coalesce(cast(parsed:error_status AS STRING), '') IN ('', '[]'))
)
COMMENT 'One row per invoice PDF or scan, parsed once with ai_parse_document v2.0.'
TBLPROPERTIES ('pipelines.reset.allowed' = 'false')
AS SELECT
  path,
  regexp_extract(path, '([^/]+)$', 1)                                             AS file_name,
  sha2(content, 256)                                                              AS content_sha256,
  length                                                                          AS file_bytes,
  CASE WHEN instr(decode(content, 'ISO-8859-1'), '/Font') > 0 THEN 'pdf' ELSE 'scan' END AS source_format,
  'ai_parse_document'                                                             AS parse_method,
  ai_parse_document(content, map('version', '2.0'))                               AS parsed,
  current_timestamp()                                                             AS parsed_at
FROM STREAM read_files('${logistics.volume}/inbox/', format => 'binaryFile', pathGlobFilter => '*.pdf');
