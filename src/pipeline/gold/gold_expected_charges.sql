-- Gold: what the shipper expects to be billed, computed from its own data, never parsed:
-- bookings + container events + the person-checked contract_terms. One uniform rule for every carrier
-- (calendar days; free time starts the day after discharge / gate-out; the tier-1 or flat rate); carrier-specific
-- clauses are what the knowledge base explains. A container without an empty-return event gets no detention.
-- Events come from container_events_all: the shipper's own, plus gaps filled by approved outside sources
-- (src/review/sources.py sync, the first task of logistics_audit_job).

CREATE OR REFRESH MATERIALIZED VIEW gold_expected_charges
COMMENT 'One row per charge the shipper expects: per container, or per bill of lading for per-B/L fees.'
AS
WITH ev AS (
  SELECT container_no,
         max(CASE WHEN event_type = 'DISCHARGE'     THEN event_date END) AS discharge_date,
         max(CASE WHEN event_type = 'GATE_OUT_FULL' THEN event_date END) AS gate_out_date,
         max(CASE WHEN event_type = 'EMPTY_RETURN'  THEN event_date END) AS empty_return_date
  FROM container_events_all GROUP BY container_no   -- ours, gaps filled by approved sources (DESIGN.md 7)
),
b AS (SELECT bk.*, ev.discharge_date, ev.gate_out_date, ev.empty_return_date
      FROM bookings bk JOIN ev USING (container_no)),
t AS (SELECT * FROM contract_terms WHERE tier IS NULL OR tier = 'days 1-10'),
per_container AS (
  SELECT b.carrier_id, b.bl_number, b.container_no, b.container_type, t.item,
         CAST(NULL AS INT) AS days, t.rate, t.currency, t.rate AS amount, b.discharge_date AS charge_end_date
  FROM b JOIN t ON t.carrier_id = b.carrier_id AND t.container_type = b.container_type
               AND t.basis = 'per container' AND b.discharge_date BETWEEN t.valid_from AND t.valid_to
),
dem AS (
  SELECT b.carrier_id, b.bl_number, b.container_no, b.container_type, 'DEM' AS item,
         datediff(b.gate_out_date, b.discharge_date) - t.free_days AS days, t.rate, t.currency,
         (datediff(b.gate_out_date, b.discharge_date) - t.free_days) * t.rate AS amount, b.gate_out_date
  FROM b JOIN t ON t.carrier_id = b.carrier_id AND t.container_type = b.container_type AND t.item = 'DEM'
               AND b.discharge_date BETWEEN t.valid_from AND t.valid_to
  WHERE datediff(b.gate_out_date, b.discharge_date) - t.free_days > 0
),
det AS (
  SELECT b.carrier_id, b.bl_number, b.container_no, b.container_type, 'DET' AS item,
         datediff(b.empty_return_date, b.gate_out_date) - t.free_days AS days, t.rate, t.currency,
         (datediff(b.empty_return_date, b.gate_out_date) - t.free_days) * t.rate AS amount, b.empty_return_date
  FROM b JOIN t ON t.carrier_id = b.carrier_id AND t.container_type = b.container_type AND t.item = 'DET'
               AND b.discharge_date BETWEEN t.valid_from AND t.valid_to
  WHERE b.empty_return_date IS NOT NULL AND datediff(b.empty_return_date, b.gate_out_date) - t.free_days > 0
),
per_bl AS (
  SELECT x.carrier_id, x.bl_number, CAST(NULL AS STRING) AS container_no, CAST(NULL AS STRING) AS container_type,
         t.item, CAST(NULL AS INT) AS days, t.rate, t.currency, t.rate AS amount, x.first_discharge
  FROM (SELECT carrier_id, bl_number, min(discharge_date) AS first_discharge FROM b GROUP BY carrier_id, bl_number) x
  JOIN contract_terms t ON t.carrier_id = x.carrier_id AND t.basis = 'per bill of lading'
                       AND x.first_discharge BETWEEN t.valid_from AND t.valid_to
),
all_exp AS (
  SELECT * FROM per_container UNION ALL SELECT * FROM dem UNION ALL SELECT * FROM det UNION ALL SELECT * FROM per_bl
)
SELECT
  CASE WHEN container_no IS NULL THEN concat('BL|', bl_number, '|', item)
       ELSE concat('C|', container_no, '|', item) END AS match_key,
  CASE WHEN container_no IS NULL THEN 'BL' ELSE 'CONTAINER' END AS key_type,
  carrier_id, bl_number, container_no, container_type, item, days, rate, currency,
  CAST(amount AS DECIMAL(18,2)) AS amount, charge_end_date
FROM all_exp;
