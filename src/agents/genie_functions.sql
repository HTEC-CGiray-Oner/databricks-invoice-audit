-- Trusted functions for the Genie Agent: the native agent's seven read-only tools (src/agents/tools.py) as governed
-- Unity Catalog table functions, so Genie gets the same evidence by the same logic instead of writing its own SQL.
-- Registered in UC, they are permission-checked and reusable by Genie One and any other agent. No answer is in them:
-- they take a class, container, invoice, carrier or text and return what the tables say.
--   python genie_space.py functions   -> runs this file ({S} is the schema);
--   python genie_space.py build / validate / update -> attaches them to the Agent (instructions.sql_functions)

CREATE OR REPLACE FUNCTION {S}.class_lines(p_class_id STRING COMMENT 'class_id of the difference class')
RETURNS TABLE (finding_id STRING, invoice_no STRING, invoice_date DATE, section STRING, line_seq INT, bl_number STRING,
               container_no STRING, wording STRING, item STRING, field_name STRING, expected_value STRING,
               billed_value STRING, billed_amount DECIMAL(18,2), expected_amount DECIMAL(18,2), currency STRING,
               discharged DATE, gate_out_full DATE, empty_returned DATE)
COMMENT 'Every line of one difference class (up to 200), each with its invoice, date, printed section, container, the two compared values, amounts and the container''s discharge, gate-out and empty-return dates.'
RETURN
  WITH ev AS (
    SELECT container_no,
           min(CASE WHEN event_type = 'DISCHARGE' THEN event_date END)     AS discharged,
           min(CASE WHEN event_type = 'GATE_OUT_FULL' THEN event_date END) AS gate_out_full,
           min(CASE WHEN event_type = 'EMPTY_RETURN' THEN event_date END)  AS empty_returned
    FROM {S}.container_events GROUP BY container_no)
  SELECT d.finding_id, d.invoice_no, b.invoice_date, b.section, d.line_seq, d.bl_number, d.container_no, d.wording,
         d.item, d.field_name, d.expected_value, d.billed_value, d.billed_amount, d.expected_amount, b.currency,
         ev.discharged, ev.gate_out_full, ev.empty_returned
  FROM {S}.gold_differences d
  LEFT JOIN {S}.gold_billed_charges b ON b.invoice_no = d.invoice_no AND b.line_seq = d.line_seq AND b.file_name = d.file_name
  LEFT JOIN ev ON ev.container_no = d.container_no
  WHERE d.class_id = p_class_id
  ORDER BY d.finding_id
  LIMIT 200;

CREATE OR REPLACE FUNCTION {S}.container_story(p_container_no STRING COMMENT '11-character container number')
RETURNS TABLE (source STRING, what STRING, event_or_charge_date DATE, invoice_no STRING, section STRING,
               line_seq INT, printed_container STRING, days INT, rate DECIMAL(18,2), amount DECIMAL(18,2),
               currency STRING, dup_rank INT, detail STRING)
COMMENT 'One container end to end: its booking, its events, the charges the shipper expects on it (and on its bill of lading), and every billed line for it on every invoice.'
RETURN
  WITH bk AS (SELECT * FROM {S}.bookings WHERE container_no = p_container_no)
  SELECT 'booking', bk.container_type, bk.booking_date, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
         concat_ws(' ', 'B/L', bk.bl_number, 'carrier', bk.carrier_id, bk.port_of_loading, '->', bk.port_of_discharge)
  FROM bk
  UNION ALL
  SELECT 'event', e.event_type, e.event_date, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, e.location
  FROM {S}.container_events e WHERE e.container_no = p_container_no
  UNION ALL
  SELECT 'expected', x.item, x.charge_end_date, NULL, NULL, NULL, NULL, x.days, x.rate, x.amount, x.currency, NULL,
         x.key_type
  FROM {S}.gold_expected_charges x
  WHERE x.container_no = p_container_no OR (x.key_type <> 'CONTAINER' AND x.bl_number IN (SELECT bl_number FROM bk))
  UNION ALL
  SELECT 'billed', coalesce(g.item, g.wording), g.to_date, g.invoice_no, g.section, g.line_seq, g.container_no,
         g.days, g.rate, g.amount, g.currency, g.dup_rank,
         concat_ws(' ', 'wording', g.wording, CASE WHEN g.near_key THEN 'matched by near key' END)
  FROM {S}.gold_billed_charges g WHERE g.matched_container = p_container_no OR g.container_no = p_container_no;

CREATE OR REPLACE FUNCTION {S}.invoice_lines(p_invoice_no STRING COMMENT 'invoice number',
                                             p_item STRING DEFAULT NULL COMMENT 'one charge item, or NULL for all')
RETURNS TABLE (invoice_date DATE, line_seq INT, section STRING, wording STRING, item STRING, bl_number STRING,
               container_no STRING, container_type STRING, from_date DATE, to_date DATE, days INT,
               rate DECIMAL(18,2), amount DECIMAL(18,2), currency STRING, dup_rank INT)
COMMENT 'An invoice''s billed lines in printed order (up to 300), with the section each line is printed in; optionally one charge item.'
RETURN
  SELECT invoice_date, line_seq, section, wording, item, bl_number, container_no, container_type, from_date, to_date,
         days, rate, amount, currency, dup_rank
  FROM {S}.gold_billed_charges
  WHERE invoice_no = p_invoice_no AND (p_item IS NULL OR item = p_item)
  ORDER BY line_seq
  LIMIT 300;

CREATE OR REPLACE FUNCTION {S}.carrier_terms(p_carrier_id STRING COMMENT 'carrier code, e.g. ANATOLIA',
                                             p_item STRING DEFAULT NULL COMMENT 'one charge item, or NULL for all')
RETURNS TABLE (item STRING, container_type STRING, basis STRING, free_days INT, rate DECIMAL(18,2), tier STRING,
               currency STRING, valid_from DATE, valid_to DATE)
COMMENT 'The approved contract terms of a carrier (rates, free days, tiers, basis, every validity period), optionally of one charge item.'
RETURN
  SELECT item, container_type, basis, free_days, rate, tier, currency, valid_from, valid_to
  FROM {S}.contract_terms
  WHERE carrier_id = p_carrier_id AND (p_item IS NULL OR item = p_item)
  ORDER BY item, container_type, valid_from;

CREATE OR REPLACE FUNCTION {S}.kb_search(p_text STRING COMMENT 'a sentence describing the difference')
RETURNS TABLE (entry_key STRING, status STRING, title STRING, explanation STRING, criterion STRING,
               scope_carrier STRING, scope_item STRING, scope_field_or_category STRING, action STRING,
               similarity DOUBLE)
COMMENT 'Every knowledge base entry, APPROVED or REJECTED, ranked by meaning against the sentence (embedding similarity); the 5 nearest with status and scope. REJECTED entries are known to be wrong.'
RETURN
  WITH q AS (SELECT CAST(ai_query('databricks-gte-large-en', p_text) AS ARRAY<FLOAT>) AS v),
  scored AS (
    SELECT k.*, aggregate(zip_with(q.v, r.vector, (a, b) -> a * b), 0D, (s, x) -> s + x)
             / sqrt(aggregate(transform(q.v, a -> a * a), 0D, (s, x) -> s + x)
                    * aggregate(transform(r.vector, a -> a * a), 0D, (s, x) -> s + x)) AS similarity
    FROM {S}.knowledge_base k
    JOIN {S}.reference_vectors r ON r.source = 'KB' AND r.ref_key = k.entry_key
    CROSS JOIN q)
  SELECT entry_key, status, title, explanation, criterion, scope_carrier, scope_item, scope_field_or_category, action,
         round(similarity, 3)
  FROM scored ORDER BY similarity DESC, entry_key LIMIT 5;

CREATE OR REPLACE FUNCTION {S}.value_map_search(p_text STRING COMMENT 'part of a carrier wording, or a standard code',
                                                p_carrier_id STRING DEFAULT NULL COMMENT 'one carrier, or NULL for all')
RETURNS TABLE (map_type STRING, carrier_id STRING, carrier_value STRING, standard_value STRING)
COMMENT 'Approved value map rows whose carrier wording contains the text (any case) or whose standard code equals it, optionally for one carrier (rows for every carrier, *, included).'
RETURN
  SELECT map_type, carrier_id, carrier_value, standard_value FROM {S}.value_map
  WHERE (upper(carrier_value) LIKE concat('%', upper(p_text), '%') OR upper(standard_value) = upper(p_text))
    AND (p_carrier_id IS NULL OR carrier_id IN (p_carrier_id, '*'))
  ORDER BY map_type, carrier_id, carrier_value;

CREATE OR REPLACE FUNCTION {S}.related_classes(p_class_id STRING COMMENT 'class_id of the class being researched',
                                               p_judge_run_id STRING COMMENT 'the judge run named in the question')
RETURNS TABLE (class_label STRING, finding_count BIGINT, amount_at_stake DECIMAL(18,2), judge STRING)
COMMENT 'The other difference classes of the same carrier or the same charge item, with what the given judge run said about each.'
RETURN
  WITH me AS (SELECT carrier_id, item FROM {S}.gold_difference_classes WHERE class_id = p_class_id)
  SELECT c.class_label, c.finding_count, c.amount_at_stake,
         concat_ws('; ', collect_list(concat(v.judge_kind, ' ', v.verdict, coalesce(concat(' ', v.choice), ''))))
  FROM {S}.gold_difference_classes c
  CROSS JOIN me
  LEFT JOIN {S}.judge_verdicts v ON v.class_id = c.class_id AND v.run_id = p_judge_run_id
  WHERE c.class_id <> p_class_id AND (c.carrier_id = me.carrier_id OR array_contains(c.items, me.item))
  GROUP BY c.class_label, c.finding_count, c.amount_at_stake
  ORDER BY c.finding_count DESC;
