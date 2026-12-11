-- Gold: one row per finding, the comparison's output (as `difference` in today's engine).
-- Row presence:  EXPECTED_ONLY, BILLED_ONLY, DUPLICATE (a key billed again), ORPHAN (B/L and container not ours)
-- Unmapped:      UNMAPPED_WORDING, one per line whose carrier wording is not in the value map; it is paired with the
--                expected charges on the same container that no mapped line covers (paired_expected_items),
--                and its other fields are not compared until the wording is mapped
-- Field values:  on matched pairs: container_no (near key), container_type, days, currency, rate (same currency
--                only), invoice_within_30_days (demurrage and detention)

CREATE OR REFRESH MATERIALIZED VIEW gold_differences
COMMENT 'One row per difference between billed and expected charges.'
AS
WITH b AS (SELECT * FROM gold_billed_charges),
e AS (SELECT * FROM gold_expected_charges),
orphan AS (SELECT * FROM b WHERE NOT bl_known AND matched_container IS NULL),
mapped AS (SELECT * FROM b WHERE item IS NOT NULL AND match_key IS NOT NULL),
pairs AS (
  SELECT b.line_id, b.path, b.file_name, b.invoice_no, b.invoice_date, b.carrier_id, b.line_seq, b.item,
         b.container_no AS billed_container, b.near_key, b.container_type_std, b.bl_number, b.days AS billed_days,
         b.rate AS billed_rate, b.amount AS billed_amount, b.currency AS billed_currency, b.to_date,
         e.container_no AS expected_container, e.container_type AS expected_type, e.days AS expected_days,
         e.rate AS expected_rate, e.amount AS expected_amount, e.currency AS expected_currency, e.key_type, e.match_key
  FROM mapped b JOIN e ON e.match_key = b.match_key
  WHERE b.dup_rank = 1
),
unmapped AS (SELECT * FROM b WHERE item IS NULL AND (bl_known OR matched_container IS NOT NULL)),
uncovered AS (SELECT e.* FROM e LEFT ANTI JOIN pairs p ON p.match_key = e.match_key),
paired AS (
  SELECT u.line_id, collect_set(x.item) AS paired_expected_items, sum(x.amount) AS paired_expected_amount
  FROM unmapped u JOIN uncovered x ON x.container_no = u.matched_container
  GROUP BY u.line_id
),
paired_keys AS (
  SELECT DISTINCT x.match_key FROM unmapped u JOIN uncovered x ON x.container_no = u.matched_container
),
findings AS (
  -- row presence
  SELECT 'ROW_PRESENCE' AS scope_level, 'EXPECTED_ONLY' AS category, x.carrier_id, x.item, CAST(NULL AS STRING) AS field_name,
         CAST(NULL AS STRING) AS expected_value, CAST(NULL AS STRING) AS billed_value, x.container_no, x.bl_number,
         CAST(NULL AS STRING) AS invoice_no, CAST(NULL AS STRING) AS file_name, CAST(NULL AS INT) AS line_seq,
         CAST(NULL AS STRING) AS wording, CAST(NULL AS DECIMAL(18,2)) AS billed_amount, x.amount AS expected_amount,
         -x.amount AS amount_at_stake, CAST(NULL AS ARRAY<STRING>) AS paired_expected_items, x.match_key AS ref
  FROM uncovered x LEFT ANTI JOIN paired_keys k ON k.match_key = x.match_key
  UNION ALL
  SELECT 'ROW_PRESENCE', 'BILLED_ONLY', b.carrier_id, b.item, NULL, NULL, NULL, b.matched_container, b.bl_number,
         b.invoice_no, b.file_name, b.line_seq, b.wording, b.amount, NULL, b.amount, NULL, b.line_id
  FROM mapped b LEFT ANTI JOIN e ON e.match_key = b.match_key
  WHERE b.dup_rank = 1 AND (b.bl_known OR b.matched_container IS NOT NULL)
  UNION ALL
  SELECT 'ROW_PRESENCE', 'DUPLICATE', b.carrier_id, b.item, NULL, NULL, NULL, b.matched_container, b.bl_number,
         b.invoice_no, b.file_name, b.line_seq, b.wording, b.amount, NULL, b.amount, NULL, b.line_id
  FROM mapped b WHERE b.dup_rank > 1
  UNION ALL
  SELECT 'ROW_PRESENCE', 'ORPHAN', o.carrier_id, o.item, NULL, NULL, NULL, o.container_no, o.bl_number,
         o.invoice_no, o.file_name, o.line_seq, o.wording, o.amount, NULL, o.amount, NULL, o.line_id
  FROM orphan o
  UNION ALL
  -- unmapped wording
  SELECT 'UNMAPPED', 'UNMAPPED_WORDING', u.carrier_id, NULL, 'wording', NULL, u.wording, u.matched_container,
         u.bl_number, u.invoice_no, u.file_name, u.line_seq, u.wording, u.amount, p.paired_expected_amount,
         u.amount - coalesce(p.paired_expected_amount, 0), p.paired_expected_items, u.line_id
  FROM unmapped u LEFT JOIN paired p USING (line_id)
  UNION ALL
  -- field values on matched pairs
  SELECT 'FIELD_VALUE', NULL, carrier_id, item, 'container_no', expected_container, billed_container,
         expected_container, bl_number, invoice_no, file_name, line_seq, NULL, billed_amount, expected_amount,
         CAST(0 AS DECIMAL(18,2)), NULL, line_id
  FROM pairs WHERE near_key
  UNION ALL
  SELECT 'FIELD_VALUE', NULL, carrier_id, item, 'container_type', expected_type, container_type_std,
         expected_container, bl_number, invoice_no, file_name, line_seq, NULL, billed_amount, expected_amount,
         CAST(0 AS DECIMAL(18,2)), NULL, line_id
  FROM pairs WHERE key_type = 'CONTAINER' AND container_type_std <> expected_type
  UNION ALL
  SELECT 'FIELD_VALUE', NULL, carrier_id, item, 'days', CAST(expected_days AS STRING), CAST(billed_days AS STRING),
         expected_container, bl_number, invoice_no, file_name, line_seq, NULL, billed_amount, expected_amount,
         billed_amount - expected_amount, NULL, line_id
  FROM pairs WHERE item IN ('DEM', 'DET') AND coalesce(billed_days, -1) <> coalesce(expected_days, -1)
  UNION ALL
  SELECT 'FIELD_VALUE', NULL, carrier_id, item, 'currency', expected_currency, billed_currency,
         expected_container, bl_number, invoice_no, file_name, line_seq, NULL, billed_amount, expected_amount,
         NULL, NULL, line_id
  FROM pairs WHERE billed_currency <> expected_currency
  UNION ALL
  SELECT 'FIELD_VALUE', NULL, carrier_id, item, 'rate', CAST(expected_rate AS STRING), CAST(billed_rate AS STRING),
         expected_container, bl_number, invoice_no, file_name, line_seq, NULL, billed_amount, expected_amount,
         billed_amount - expected_amount, NULL, line_id
  FROM pairs WHERE billed_currency = expected_currency AND abs(billed_rate - expected_rate) > 0.005
  UNION ALL
  SELECT 'FIELD_VALUE', NULL, carrier_id, item, 'invoice_within_30_days', 'Y', 'N',
         expected_container, bl_number, invoice_no, file_name, line_seq, NULL, billed_amount, expected_amount,
         billed_amount, NULL, line_id
  FROM pairs WHERE item IN ('DEM', 'DET') AND datediff(invoice_date, to_date) > 30
)
,
keyed AS (
  -- The class a finding belongs to (DESIGN.md, "How lines become classes"); gold_difference_classes groups by it.
  SELECT *,
    CASE
      WHEN category = 'ORPHAN'           THEN array(category)
      WHEN scope_level = 'ROW_PRESENCE'  THEN array(category, item)
      WHEN scope_level = 'UNMAPPED'      THEN array(category, carrier_id, wording)
      WHEN field_name = 'container_no'   THEN array(field_name, carrier_id)
      WHEN field_name = 'container_type' THEN array(field_name, carrier_id, expected_value, billed_value)
      WHEN field_name IN ('currency', 'invoice_within_30_days')
                                         THEN array(field_name, carrier_id, item, expected_value, billed_value)
      ELSE array(field_name, carrier_id, item)
    END AS class_key
  FROM findings
)
SELECT sha2(concat_ws('|', scope_level, coalesce(category, field_name), ref), 256) AS finding_id,
       sha2(concat_ws('|', class_key), 256) AS class_id,
       concat_ws(' | ', class_key)          AS class_label,
       f.* EXCEPT (ref, class_key)
FROM keyed f;
