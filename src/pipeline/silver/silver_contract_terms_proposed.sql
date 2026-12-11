-- Silver: the contract's rate tables as terms rows, PROPOSED for a person to check. No AI here: the contract is the
-- shipper's own template, its tables have fixed columns (Charge, Equip., Basis, Free days, Rate, Cur, Valid from,
-- Valid to). Each table belongs to the Carrier Schedule whose "Contract reference" precedes it.
-- After review, src/setup/03_approve_contract_terms.sql copies it into contract_terms, which gold reads.

CREATE OR REFRESH MATERIALIZED VIEW silver_contract_terms_proposed (
  CONSTRAINT known_carrier EXPECT (carrier_id IS NOT NULL),
  CONSTRAINT has_rate      EXPECT (rate IS NOT NULL)
)
COMMENT 'Contract terms read from the contract tables, to be checked by a person before use.'
AS
WITH el AS (
  SELECT d.file_name, e.i, cast(e.x:type AS STRING) AS typ, cast(e.x:content AS STRING) AS content
  FROM bronze_contract_documents d
  LATERAL VIEW posexplode(cast(d.parsed:document:elements AS ARRAY<VARIANT>)) e AS i, x
),
tbl AS (
  SELECT t.file_name, t.i, t.content,
         max_by(regexp_extract(r.content, '(NW-SC-[0-9]+-[0-9]+-[A-Z])', 1), r.i) AS service_contract
  FROM el t LEFT JOIN el r ON r.file_name = t.file_name AND r.i < t.i AND r.content LIKE '%Contract reference%'
  WHERE t.typ = 'table'
  GROUP BY t.file_name, t.i, t.content
),
tbl_rows AS (
  SELECT t.file_name, t.service_contract, r.row_idx,
         transform(slice(split(r.rw, '</t[dh]>'), 1, size(split(r.rw, '</t[dh]>')) - 1),
                   c -> trim(regexp_replace(c, '<[^>]+>', ''))) AS cells  -- split on closing cell tags: empty cells kept on every runtime
  FROM tbl t
  LATERAL VIEW posexplode(regexp_extract_all(t.content, '(?s)<tr[^>]*>(.*?)</tr>', 1)) r AS row_idx, rw
)
SELECT
  c.carrier_id,
  upper(cells[0])                                                         AS item,
  upper(cells[1])                                                         AS container_type,
  lower(cells[2])                                                         AS basis,
  try_cast(nullif(cells[3], '') AS INT)                                   AS free_days,
  try_cast(replace(regexp_extract(cells[4], '^([0-9.,]+)', 1), ',', '') AS DECIMAL(18,2)) AS rate,
  nullif(regexp_extract(cells[4], '[(](.*)[)]', 1), '')                   AS tier,
  upper(cells[5])                                                         AS currency,
  try_to_date(cells[6])                                                   AS valid_from,
  try_to_date(cells[7])                                                   AS valid_to,
  r.service_contract, r.file_name
FROM tbl_rows r
LEFT JOIN carriers c ON c.service_contract = r.service_contract
WHERE r.row_idx > 0 AND size(r.cells) >= 8;
