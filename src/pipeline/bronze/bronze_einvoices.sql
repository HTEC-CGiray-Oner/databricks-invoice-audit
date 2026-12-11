-- Bronze: XML e-invoices (UBL 2.1, EN 16931 shape) are read without AI: one row per invoice, its lines kept as
-- the nested cac:InvoiceLine array so header and lines stay in one stream.

CREATE OR REFRESH STREAMING TABLE bronze_einvoices
COMMENT 'One row per XML e-invoice, read without AI.'
AS SELECT
  _metadata.file_path                    AS path,
  regexp_extract(_metadata.file_path, '([^/]+)$', 1) AS file_name,
  *,
  current_timestamp()                    AS read_at
FROM STREAM read_files('${logistics.volume}/inbox/', format => 'xml', rowTag => 'Invoice', pathGlobFilter => '*.xml');
