-- Gold: the billed lines in the shipper's terms, ready to match.
--   wording -> charge item by the value map (per carrier); no entry: item stays NULL (unmapped wording)
--   container type -> standard type by the value map, the carrier's own row first, then the row for all carriers ('*');
--                     no entry: the printed code is kept
--   container: exact match on our bookings, else a near key (the same number without its check digit, on the same
--              bill of lading); neither and the B/L unknown too: an orphan
--   key: container + item, or bill of lading + item for per-B/L charges; dup_rank > 1 marks a repeated key

CREATE OR REFRESH MATERIALIZED VIEW gold_billed_charges
COMMENT 'One row per billed charge line with its charge item, matched container and match key.'
AS
WITH per_bl_items AS (SELECT DISTINCT item AS bl_item FROM contract_terms WHERE basis = 'per bill of lading'),
known_bls AS (SELECT DISTINCT bl_number AS known_bl FROM bookings),
l AS (
  SELECT l.*,
    vm.standard_value                                       AS item,
    coalesce(cc.standard_value, ct.standard_value, l.container_type) AS container_type_std,
    coalesce(bk.container_no, nk.container_no)              AS matched_container,
    bk.container_no IS NULL AND nk.container_no IS NOT NULL AS near_key,
    coalesce(bk.container_type, nk.container_type)          AS booked_container_type,
    kb.known_bl IS NOT NULL                                 AS bl_known
  FROM silver_charge_lines l
  LEFT JOIN value_map vm ON vm.map_type = 'CHARGE' AND vm.carrier_id = l.carrier_id AND vm.carrier_value = l.wording
  LEFT JOIN value_map cc ON cc.map_type = 'CONTAINER_TYPE' AND cc.carrier_id = l.carrier_id AND cc.carrier_value = l.container_type
  LEFT JOIN value_map ct ON ct.map_type = 'CONTAINER_TYPE' AND ct.carrier_id = '*' AND ct.carrier_value = l.container_type
  LEFT JOIN bookings bk ON bk.container_no = l.container_no
  LEFT JOIN bookings nk ON bk.container_no IS NULL AND length(l.container_no) = 10
                       AND left(nk.container_no, 10) = l.container_no AND nk.bl_number = l.bl_number
  LEFT JOIN known_bls kb ON kb.known_bl = l.bl_number
),
k AS (
  SELECT l.*,
    CASE WHEN l.item IS NULL THEN NULL
         WHEN p.bl_item IS NOT NULL THEN concat('BL|', l.bl_number, '|', l.item)
         WHEN l.matched_container IS NOT NULL THEN concat('C|', l.matched_container, '|', l.item)
    END AS match_key
  FROM l LEFT JOIN per_bl_items p ON p.bl_item = l.item
)
SELECT k.*,
  CASE WHEN match_key IS NOT NULL
       THEN row_number() OVER (PARTITION BY match_key ORDER BY invoice_no, line_seq) END AS dup_rank,
  sha2(concat_ws('|', path, CAST(line_seq AS STRING)), 256)                          AS line_id
FROM k;
