-- Gold: the class table the judge and the agents work on, one row per class (as difference_class in today's engine).
-- Grouping: by gold_differences.class_id (DESIGN.md, "How lines become classes"):
--   row presence      category + charge item (ORPHAN: category only)
--   unmapped wording  carrier + wording
--   container fields  carrier + field (+ value pair for container_type, a coded field)
--   charge fields     carrier + item + field (+ value pair for currency and invoice_within_30_days)
-- matched_count: the matched pairs of the same carrier and item, the population a class must not also describe.

CREATE OR REFRESH MATERIALIZED VIEW gold_difference_classes
COMMENT 'One row per class of differences, with counts, money at stake and evidence for the judge and agents.'
AS
WITH d AS (SELECT * FROM gold_differences),
matched AS (
  SELECT b.carrier_id, b.item, count(*) AS matched_count
  FROM gold_billed_charges b JOIN gold_expected_charges e ON e.match_key = b.match_key
  WHERE b.dup_rank = 1
  GROUP BY b.carrier_id, b.item
),
agg AS (
SELECT
  class_id,
  first(class_label)                                                          AS class_label,
  first(scope_level)                                                          AS scope_level,
  first(category)                                                             AS category,
  CASE WHEN count(DISTINCT carrier_id) = 1 THEN first(carrier_id) END         AS carrier_id,
  CASE WHEN count(DISTINCT item) = 1 THEN first(item) END                     AS item,
  first(field_name)                                                           AS field_name,
  CASE WHEN first(field_name) IN ('container_type', 'currency', 'invoice_within_30_days')
       THEN first(expected_value) END                                         AS expected_value,
  CASE WHEN first(field_name) IN ('container_type', 'currency', 'invoice_within_30_days')
       THEN first(billed_value) END                                           AS billed_value,
  first(wording)                                                              AS wording,
  count(*)                                                                    AS finding_count,
  CAST(sum(amount_at_stake) AS DECIMAL(18,2))                                 AS amount_at_stake,
  sort_array(collect_set(carrier_id))                                         AS carriers,
  sort_array(collect_set(item))                                               AS items,
  array_distinct(flatten(collect_list(coalesce(paired_expected_items, CAST(array() AS ARRAY<STRING>))))) AS paired_expected_items,
  slice(sort_array(collect_set(container_no)), 1, 5)                          AS sample_containers,
  slice(sort_array(collect_set(concat_ws(' -> ', expected_value, billed_value))), 1, 5) AS sample_value_pairs,
  sort_array(collect_set(file_name))                                          AS source_files
FROM d
GROUP BY class_id
)
SELECT a.*, coalesce(m.matched_count, 0) AS matched_count
FROM agg a LEFT JOIN matched m ON m.carrier_id = a.carrier_id AND m.item = a.item;
