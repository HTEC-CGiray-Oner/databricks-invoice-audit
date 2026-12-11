-- Judge, step 1: what each class is about, in words, for retrieval and for the judge's prompt.
--   search_text  the class as a sentence (charge names from the shipper's catalogue): matched against the
--                knowledge base's entries
--   code_text    only for a class whose billed value is a carrier code the value map does not know (unmapped
--                wording, container type code): the code itself, matched against the shipper's standard codes
-- A view: no model call here; 02_vectors.sql embeds these texts once each.

CREATE OR REPLACE VIEW poc_workspace.sbx_cihan_giray_oner_logistics.class_text
COMMENT 'Each difference class described in words, for retrieval and the judge.'
AS
SELECT
  c.class_id,
  CASE
    WHEN c.category = 'ORPHAN' THEN
      concat('Invoice lines on bills of lading and containers the shipper never booked, billed by ',
             array_join(c.carriers, ', '))
    WHEN c.category = 'UNMAPPED_WORDING' THEN
      concat('Carrier ', c.carrier_id, ' bills a charge worded "', c.wording,
             '" that the shipper''s value map does not know')
    WHEN c.category = 'EXPECTED_ONLY' THEN
      concat('Expected ', c.item, ' (', k.name, ') charges that carrier ', coalesce(c.carrier_id, 'several carriers'),
             ' did not bill')
    WHEN c.category = 'BILLED_ONLY' THEN
      concat(c.item, ' (', k.name, ') charges billed by carrier ', coalesce(c.carrier_id, 'several carriers'),
             ' that the shipper does not expect')
    WHEN c.category = 'DUPLICATE' THEN
      concat(c.item, ' (', k.name, ') charges that carrier ', coalesce(c.carrier_id, 'several carriers'),
             ' billed more than once for the same container or bill of lading')
    WHEN c.field_name = 'container_no' THEN
      concat('Container numbers on carrier ', c.carrier_id, ' invoices differ from the shipper''s container numbers')
    WHEN c.field_name = 'container_type' THEN
      concat('Carrier ', c.carrier_id, ' gives container type ', c.billed_value, ' where the shipper''s booking says ',
             c.expected_value)
    WHEN c.field_name = 'invoice_within_30_days' THEN
      concat(c.item, ' (', k.name, ') charges of carrier ', c.carrier_id,
             ' invoiced more than 30 days after the charge last accrued')
    ELSE
      concat('The ', CASE c.field_name WHEN 'days' THEN 'number of chargeable days' ELSE c.field_name END,
             ' on ', c.item, ' (', k.name, ') lines of carrier ', c.carrier_id, ' differs from the expected ',
             CASE c.field_name WHEN 'days' THEN 'days' ELSE c.field_name END,
             coalesce(concat(': expected ', c.expected_value, ', billed ', c.billed_value), ''))
  END AS search_text,
  CASE
    WHEN c.category = 'UNMAPPED_WORDING' THEN c.wording
    WHEN c.field_name = 'container_type' THEN c.billed_value
  END AS code_text
FROM poc_workspace.sbx_cihan_giray_oner_logistics.gold_difference_classes c
LEFT JOIN poc_workspace.sbx_cihan_giray_oner_logistics.charge_catalogue k ON k.item = c.item;
