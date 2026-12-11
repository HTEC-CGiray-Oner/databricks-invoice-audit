-- Judge, step 3: everything the judge (and later the agents) sees about a class, one row per class. No model call.
--   kb_candidates    APPROVED knowledge base entries whose scope fits the class (each of carrier, item and
--                    field-or-category unset or equal, as today's kb_scope_fits), the narrowest rule first, then
--                    by similarity of search_text; at most 3
--   code_candidates  only for a coded class:
--                      unmapped wording   the 3 catalogue charges most similar to the wording, plus any charge the
--                                         shipper expects on the same containers that no known line covers (paired)
--                      container type     the shipper's standard container types (paired: the booked type)
--   code_evidence    that pairing in words
--   samples          the class's first 5 findings (by finding_id), each with its invoice date and the container's
--                    discharge, full gate-out and empty return dates from the shipper's own events (gaps filled
--                    by approved outside sources, named), and for an orphan the owner of its B/L if a source knows it

CREATE OR REPLACE VIEW poc_workspace.sbx_cihan_giray_oner_logistics.class_evidence
COMMENT 'Per difference class: knowledge base and code candidates, pairing evidence and sample lines for the judge.'
AS
WITH c AS (
  SELECT g.*, t.search_text, t.code_text
  FROM poc_workspace.sbx_cihan_giray_oner_logistics.gold_difference_classes g
  JOIN poc_workspace.sbx_cihan_giray_oner_logistics.class_text t USING (class_id)
),
sv AS (SELECT class_id, vector FROM poc_workspace.sbx_cihan_giray_oner_logistics.class_vectors WHERE purpose = 'SEARCH'),
cv AS (SELECT class_id, vector FROM poc_workspace.sbx_cihan_giray_oner_logistics.class_vectors WHERE purpose = 'CODE'),
kb AS (
  SELECT k.*, r.vector
  FROM poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base k
  JOIN poc_workspace.sbx_cihan_giray_oner_logistics.reference_vectors r ON r.source = 'KB' AND r.ref_key = k.entry_key
  WHERE k.status = 'APPROVED'
),
kb_fit AS (
  SELECT c.class_id, kb.entry_key, kb.title, kb.explanation, kb.criterion,
         kb.scope_carrier, kb.scope_item, kb.scope_field_or_category,
         (CASE WHEN kb.scope_carrier IS NOT NULL THEN 1 ELSE 0 END
          + CASE WHEN kb.scope_item IS NOT NULL THEN 1 ELSE 0 END
          + CASE WHEN kb.scope_field_or_category IS NOT NULL THEN 1 ELSE 0 END) AS specificity,
         aggregate(zip_with(sv.vector, kb.vector, (x, y) -> x * y), 0D, (s, x) -> s + x)
           / sqrt(aggregate(transform(sv.vector, x -> x * x), 0D, (s, x) -> s + x)
                  * aggregate(transform(kb.vector, x -> x * x), 0D, (s, x) -> s + x))            AS similarity
  FROM c
  JOIN sv USING (class_id)
  JOIN kb
    ON  (kb.scope_carrier IS NULL OR kb.scope_carrier = c.carrier_id)
    AND (kb.scope_item IS NULL OR kb.scope_item = c.item)
    AND (kb.scope_field_or_category IS NULL OR kb.scope_field_or_category IN (c.field_name, c.category))
),
kb_top AS (
  SELECT class_id,
         array_sort(collect_list(struct(rnk, entry_key AS ref_key, title, explanation, criterion, scope_carrier,
                                        scope_item, scope_field_or_category, specificity, similarity))) AS kb_candidates
  FROM (SELECT *, row_number() OVER (PARTITION BY class_id ORDER BY specificity DESC, similarity DESC, entry_key) AS rnk
        FROM kb_fit)
  WHERE rnk <= 3
  GROUP BY class_id
),
cat AS (
  SELECT k.item, k.name, k.definition, r.vector
  FROM poc_workspace.sbx_cihan_giray_oner_logistics.charge_catalogue k
  JOIN poc_workspace.sbx_cihan_giray_oner_logistics.reference_vectors r ON r.source = 'CATALOGUE' AND r.ref_key = k.item
),
wording_ranked AS (
  SELECT c.class_id, cat.item, cat.name, cat.definition,
         array_contains(c.paired_expected_items, cat.item) AS paired,
         aggregate(zip_with(cv.vector, cat.vector, (x, y) -> x * y), 0D, (s, x) -> s + x)
           / sqrt(aggregate(transform(cv.vector, x -> x * x), 0D, (s, x) -> s + x)
                  * aggregate(transform(cat.vector, x -> x * x), 0D, (s, x) -> s + x))           AS similarity
  FROM c JOIN cv USING (class_id) CROSS JOIN cat
  WHERE c.category = 'UNMAPPED_WORDING'
),
type_codes AS (
  SELECT DISTINCT standard_value
  FROM poc_workspace.sbx_cihan_giray_oner_logistics.value_map WHERE map_type = 'CONTAINER_TYPE'
),
code_top AS (
  SELECT class_id,
         array_sort(collect_list(struct(rnk, item AS ref_key, name, definition, similarity, paired))) AS code_candidates
  FROM (SELECT *, row_number() OVER (PARTITION BY class_id ORDER BY similarity DESC, item) AS rnk FROM wording_ranked)
  WHERE rnk <= 3 OR paired
  GROUP BY class_id
  UNION ALL
  SELECT c.class_id,
         array_sort(collect_list(struct(
           CAST(dense_rank_n AS INT) AS rnk, t.standard_value AS ref_key, t.standard_value AS name,
           CAST(NULL AS STRING) AS definition, CAST(NULL AS DOUBLE) AS similarity,
           t.standard_value = c.expected_value AS paired)))
  FROM c
  CROSS JOIN (SELECT standard_value, row_number() OVER (ORDER BY standard_value) AS dense_rank_n FROM type_codes) t
  WHERE c.field_name = 'container_type'
  GROUP BY c.class_id
),
events AS (
  SELECT container_no,
         min(CASE WHEN event_type = 'DISCHARGE' THEN event_date END)     AS discharged,
         min(CASE WHEN event_type = 'GATE_OUT_FULL' THEN event_date END) AS gate_out_full,
         min(CASE WHEN event_type = 'EMPTY_RETURN' THEN event_date END)  AS empty_returned
  FROM poc_workspace.sbx_cihan_giray_oner_logistics.container_events_all   -- gaps filled by approved sources
  GROUP BY container_no
),
event_sources AS (
  SELECT container_no, array_join(array_sort(collect_set(concat(event_type, ' from ', source))), ', ') AS outside
  FROM poc_workspace.sbx_cihan_giray_oner_logistics.container_events_all
  WHERE source <> 'container_events'
  GROUP BY container_no
),
owners AS (   -- who an orphan bill of lading belongs to, from approved OTHER_BOOKINGS sources
  SELECT bl_number, array_join(collect_set(concat(owner, ' (per ', source, ')')), '; ') AS owner
  FROM poc_workspace.sbx_cihan_giray_oner_logistics.other_bookings
  GROUP BY bl_number
),
invoice_dates AS (
  SELECT invoice_no, max(invoice_date) AS invoice_date
  FROM poc_workspace.sbx_cihan_giray_oner_logistics.silver_invoice_headers
  GROUP BY invoice_no
),
sample_lines AS (
  SELECT d.class_id, d.finding_id,
         concat_ws('; ',
           concat('invoice ', d.invoice_no, coalesce(concat(' dated ', CAST(h.invoice_date AS STRING)), '')),
           concat('B/L ', d.bl_number),
           concat('container ', d.container_no),
           concat('carrier wording "', d.wording, '"'),
           CASE WHEN d.field_name IS NOT NULL AND d.field_name <> 'wording'
                THEN concat(d.field_name, ' expected ', coalesce(d.expected_value, 'none'),
                            ', billed ', coalesce(d.billed_value, 'none')) END,
           concat('billed amount ', CAST(d.billed_amount AS STRING)),
           concat('expected amount ', CAST(d.expected_amount AS STRING)),
           concat('discharged ', CAST(ev.discharged AS STRING)),
           concat('full gate-out ', CAST(ev.gate_out_full AS STRING)),
           concat('empty returned ', CAST(ev.empty_returned AS STRING)),
           concat('events from approved outside sources: ', es.outside),
           CASE WHEN d.category = 'ORPHAN' THEN
             concat('not in the shipper''s bookings; the B/L belongs to ', coalesce(o.owner, 'no known company'))
           END) AS line,
         row_number() OVER (PARTITION BY d.class_id ORDER BY d.finding_id) AS n
  FROM poc_workspace.sbx_cihan_giray_oner_logistics.gold_differences d
  LEFT JOIN events ev ON ev.container_no = d.container_no
  LEFT JOIN event_sources es ON es.container_no = d.container_no
  LEFT JOIN owners o ON o.bl_number = d.bl_number
  LEFT JOIN invoice_dates h ON h.invoice_no = d.invoice_no
),
samples AS (
  SELECT class_id, transform(array_sort(collect_list(struct(n, line))), s -> s.line) AS samples
  FROM sample_lines WHERE n <= 5
  GROUP BY class_id
)
SELECT
  c.class_id, c.class_label, c.scope_level, c.category, c.carrier_id, c.item, c.field_name,
  c.expected_value, c.billed_value, c.wording, c.finding_count, c.amount_at_stake, c.carriers, c.items,
  c.paired_expected_items, c.matched_count, c.search_text, c.code_text,
  coalesce(k.kb_candidates, array())   AS kb_candidates,
  coalesce(x.code_candidates, array()) AS code_candidates,
  CASE
    WHEN c.category = 'UNMAPPED_WORDING' THEN
      concat('On the containers of these lines the shipper expects these charges, which no line with a known name ',
             'covers: ', coalesce(nullif(array_join(c.paired_expected_items, ', '), ''), 'none'), '.')
    WHEN c.field_name = 'container_type' THEN
      concat('The shipper''s bookings give container type ', c.expected_value, ' for every affected container.')
  END                                  AS code_evidence,
  coalesce(s.samples, array())         AS samples
FROM c
LEFT JOIN kb_top k USING (class_id)
LEFT JOIN code_top x USING (class_id)
LEFT JOIN samples s USING (class_id);
