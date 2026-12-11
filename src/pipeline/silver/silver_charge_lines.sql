-- Silver: one row per charge line, from both routes, in one shape. No AI here: PDF table rows are read by the
-- column numbers in silver_table_columns; XML lines by their elements. A materialized view, so a corrected rule
-- applies to every line on the next refresh (the AI results it reads are stored upstream and never recomputed).
-- Rows without a description or amount (the printed TOTAL rows inside tables) are dropped. A trailing minus
-- (111.92-, as on freight bills) is read as a negative amount.
-- An invoice that arrives twice under another file name is kept once (first file by path).

CREATE OR REFRESH MATERIALIZED VIEW silver_charge_lines (
  CONSTRAINT is_charge_line EXPECT (wording IS NOT NULL AND wording <> '' AND amount IS NOT NULL) ON VIOLATION DROP ROW,
  CONSTRAINT known_carrier  EXPECT (carrier_id IS NOT NULL)
)
COMMENT 'One row per billed charge line of every invoice, as printed (before the value map).'
AS
WITH el AS (
  SELECT d.path, e.i, cast(e.x:type AS STRING) AS typ, cast(e.x:content AS STRING) AS content
  FROM bronze_documents d
  LATERAL VIEW posexplode(cast(d.parsed:document:elements AS ARRAY<VARIANT>)) e AS i, x
),
tbl AS (
  SELECT path, i, row_number() OVER (PARTITION BY path ORDER BY i) - 1 AS table_idx, content
  FROM el WHERE typ = 'table'
),
sec AS (  -- the section heading a table sits under (e.g. a correction section)
  SELECT t.path, t.table_idx, max_by(s.content, s.i) AS section
  FROM tbl t LEFT JOIN el s ON s.path = t.path AND s.typ = 'section_header' AND s.i < t.i
  GROUP BY t.path, t.table_idx
),
tbl_rows AS (
  SELECT t.path, t.table_idx, r.row_idx,
         transform(slice(split(r.rw, '</t[dh]>'), 1, size(split(r.rw, '</t[dh]>')) - 1),
                   c -> trim(regexp_replace(c, '<[^>]+>', ''))) AS cells  -- split on closing cell tags: empty cells kept on every runtime
  FROM tbl t
  LATERAL VIEW posexplode(regexp_extract_all(t.content, '(?s)<tr[^>]*>(.*?)</tr>', 1)) r AS row_idx, rw
),
cols AS (SELECT path, table_idx, field_columns AS fm FROM silver_table_columns),
pdf_lines AS (
  SELECT r.path, r.table_idx * 1000 + r.row_idx AS line_seq, s.section,
    try_element_at(r.cells, c.fm['container_no'] + 1)   AS container_raw,
    try_element_at(r.cells, c.fm['container_type'] + 1) AS container_type_raw,
    try_element_at(r.cells, c.fm['bl_number'] + 1)      AS bl_raw,
    try_element_at(r.cells, c.fm['description'] + 1)    AS wording_raw,
    try_element_at(r.cells, c.fm['from_date'] + 1)      AS from_raw,
    try_element_at(r.cells, c.fm['to_date'] + 1)        AS to_raw,
    try_element_at(r.cells, c.fm['days'] + 1)           AS days_raw,
    try_element_at(r.cells, c.fm['rate'] + 1)           AS rate_raw,
    try_element_at(r.cells, c.fm['amount'] + 1)         AS amount_raw,
    try_element_at(r.cells, c.fm['currency'] + 1)       AS currency_raw
  FROM tbl_rows r JOIN cols c USING (path, table_idx) LEFT JOIN sec s USING (path, table_idx)
  WHERE r.row_idx > 0 AND c.fm['amount'] IS NOT NULL AND c.fm['description'] IS NOT NULL  -- charge tables only
),
xml_lines AS (
  SELECT b.path, l.pos + 1 AS line_seq, p['Section'] AS section,
    p['ContainerNumber'] AS container_raw, p['ContainerType'] AS container_type_raw, p['BillOfLading'] AS bl_raw,
    cast(l.ln.`cac:Item`.`cbc:Description` AS STRING)            AS wording_raw,
    cast(l.ln.`cac:InvoicePeriod`.`cbc:StartDate` AS STRING)     AS from_raw,
    cast(l.ln.`cac:InvoicePeriod`.`cbc:EndDate` AS STRING)       AS to_raw,
    CASE WHEN l.ln.`cbc:InvoicedQuantity`._unitCode = 'DAY'
         THEN cast(l.ln.`cbc:InvoicedQuantity`._VALUE AS STRING) END AS days_raw,
    cast(l.ln.`cac:Price`.`cbc:PriceAmount`._VALUE AS STRING)    AS rate_raw,
    cast(l.ln.`cbc:LineExtensionAmount`._VALUE AS STRING)        AS amount_raw,
    cast(l.ln.`cbc:LineExtensionAmount`._currencyID AS STRING)   AS currency_raw
  FROM bronze_einvoices b
  LATERAL VIEW posexplode(b.`cac:InvoiceLine`) l AS pos, ln
  LATERAL VIEW explode(array(map_from_entries(transform(l.ln.`cac:Item`.`cac:AdditionalItemProperty`,
                                              q -> struct(cast(q.`cbc:Name` AS STRING), cast(q.`cbc:Value` AS STRING))))))
                   m AS p
),
all_lines AS (SELECT * FROM pdf_lines UNION ALL SELECT * FROM xml_lines),
headers AS (  -- an invoice sent twice under another file name is kept once
  SELECT * FROM silver_invoice_headers
  QUALIFY row_number() OVER (PARTITION BY coalesce(invoice_no, path) ORDER BY path) = 1
)
SELECT
  h.path, h.file_name, h.source_format, h.parse_method, h.invoice_no, h.invoice_date, h.service_contract,
  c.carrier_id,
  l.line_seq, l.section,
  nullif(upper(regexp_replace(l.container_raw, ' ', '')), '')                       AS container_no,
  nullif(upper(trim(l.container_type_raw)), '')                                     AS container_type,
  nullif(upper(trim(l.bl_raw)), '')                                                 AS bl_number,
  nullif(upper(trim(l.wording_raw)), '')                                            AS wording,
  coalesce(try_to_date(l.from_raw, 'dd.MM.yyyy'), try_to_date(l.from_raw, 'yyyy-MM-dd')) AS from_date,
  coalesce(try_to_date(l.to_raw, 'dd.MM.yyyy'), try_to_date(l.to_raw, 'yyyy-MM-dd'))     AS to_date,
  try_cast(nullif(trim(l.days_raw), '') AS INT)                                     AS days,
  try_cast(replace(l.rate_raw, ',', '') AS DECIMAL(18,2))                           AS rate,
  -- a credit may print its minus after the number (111.92-); suffixes such as COL on printed total rows stay unread
  CASE WHEN trim(l.amount_raw) RLIKE '^[0-9][0-9.,]*-$'
       THEN -try_cast(replace(regexp_replace(trim(l.amount_raw), '-$', ''), ',', '') AS DECIMAL(18,2))
       ELSE try_cast(replace(l.amount_raw, ',', '') AS DECIMAL(18,2)) END            AS amount,
  nullif(upper(trim(l.currency_raw)), '')                                           AS currency
FROM all_lines l
JOIN headers h USING (path)
LEFT JOIN carriers c ON c.service_contract = h.service_contract;
