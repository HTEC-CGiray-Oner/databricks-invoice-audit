-- Setup: business meaning in Unity Catalog, so every consumer reads it (Genie One, Genie Agents, people), not only
-- one agent's config. Layers 1 and 2 of the context-layer guide: table and column comments, informational keys.
-- Authority is stated in the table comment (AUTHORITATIVE / WORKING DATA), as certification is not scripted here.
-- Re-run after 01_shipper_tables.sql (CREATE OR REPLACE drops comments and keys) and after a full refresh of the
-- pipeline (it may reset the comments of its materialized views). Comments never name a planted cause.

-- ---------------------------------------------------------------------------------------------- the shipper's data
COMMENT ON TABLE poc_workspace.sbx_cihan_giray_oner_logistics.carriers IS 'AUTHORITATIVE. The ocean carriers the shipper contracts with: one row per carrier, its port of discharge and service contract.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.carriers.carrier_id IS 'Short carrier code used in every other table (ANATOLIA, RHEIN, BLUEMERIDIAN).';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.carriers.service_contract IS 'The service contract number that governs this carrier''s rates and free time.';

COMMENT ON TABLE poc_workspace.sbx_cihan_giray_oner_logistics.bookings IS 'AUTHORITATIVE. The shipper''s own bookings: one row per container, with its bill of lading, carrier, container type and route. A container or bill of lading that is not here is not the shipper''s.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.bookings.container_no IS 'ISO 6346 container number, 11 characters including the check digit.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.bookings.bl_number IS 'Bill of lading number; one bill of lading covers one or more containers.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.bookings.container_type IS 'The shipper''s standard container type (20DV, 40DV, 40HC, ...), as booked.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.bookings.service_contract IS 'Service contract the booking was made under.';

COMMENT ON TABLE poc_workspace.sbx_cihan_giray_oner_logistics.container_events IS 'AUTHORITATIVE. Container milestones reported to the shipper. Demurrage runs from DISCHARGE to GATE_OUT_FULL (inside the terminal); detention from GATE_OUT_FULL to EMPTY_RETURN (outside it). A missing event means the shipper has no record yet, not that it did not happen.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.container_events.event_type IS 'DISCHARGE, GATE_OUT_FULL or EMPTY_RETURN.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.container_events.event_date IS 'Calendar date of the event at the port of discharge.';

COMMENT ON TABLE poc_workspace.sbx_cihan_giray_oner_logistics.contract_terms IS 'AUTHORITATIVE. Contract terms checked and approved by a person: per carrier, charge item and container type, the basis, free days, rate, rate tier and validity period. The expected charges are computed from these rows only. silver_contract_terms_proposed is the unchecked draft; do not use it for answers.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.contract_terms.basis IS 'How the rate applies: per container, per bill of lading, or per container per day.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.contract_terms.free_days IS 'Calendar days without demurrage or detention before the daily rate starts.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.contract_terms.tier IS 'Rate tier of a tiered daily charge (e.g. days 1-10); NULL for a flat rate.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.contract_terms.valid_from IS 'First day the term applies; compare with the container''s discharge date.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.contract_terms.valid_to IS 'Last day the term applies.';

COMMENT ON TABLE poc_workspace.sbx_cihan_giray_oner_logistics.charge_catalogue IS 'AUTHORITATIVE. The shipper''s standard charge items and their definitions; every mapped carrier wording points to one of these items.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.charge_catalogue.item IS 'Standard charge code (BOF, BAF, THC, DEM, DET, ...).';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.charge_catalogue.definition IS 'What the charge is for, in the shipper''s words.';

COMMENT ON TABLE poc_workspace.sbx_cihan_giray_oner_logistics.value_map IS 'AUTHORITATIVE. Approved translations from a carrier''s own wording or code to the shipper''s standard value. A wording missing here is unmapped until a person approves a mapping.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.value_map.map_type IS 'CHARGE (a charge wording to a charge item) or CONTAINER_TYPE (a carrier container code to a standard type).';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.value_map.carrier_id IS 'The carrier the mapping belongs to; * means every carrier.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.value_map.carrier_value IS 'The wording or code exactly as the carrier prints it.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.value_map.standard_value IS 'The shipper''s charge item or container type it means.';

COMMENT ON TABLE poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base IS 'AUTHORITATIVE for status APPROVED. Known causes of invoice differences, each reviewed by a person: what it is, when it applies (scope) and whether the charge is accepted or disputed. REJECTED entries are known to be wrong and must never be cited.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base.entry_key IS 'Stable key of the entry (KB-Onn).';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base.status IS 'APPROVED (explains differences) or REJECTED (known to be wrong).';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base.scope_carrier IS 'Carrier the entry applies to; NULL means any carrier.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base.scope_item IS 'Charge item the entry applies to; NULL means any item.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base.scope_field_or_category IS 'Compared field (days, rate, ...) or row-presence category (DUPLICATE, ...) the entry applies to; NULL means any.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base.criterion IS 'Machine-readable rule (JSON) the lines must satisfy for the entry to apply.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base.action IS 'ACCEPT (the charge is right as billed) or DISPUTE (claim it back).';

-- ---------------------------------------------------------------------------------------------- the comparison (gold)
COMMENT ON TABLE poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges IS 'AUTHORITATIVE (computed). Every billed invoice line in the shipper''s terms: charge item from the value map, matched container and match key. One row per printed line.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges.section IS 'The invoice section the line is printed in (main part, correction or re-issue part, ...), as read from the document.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges.wording IS 'Charge description exactly as printed by the carrier.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges.item IS 'The shipper''s charge item for the wording, from value_map; NULL when the wording is unmapped.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges.container_no IS 'Container number as printed; may lack the check digit.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges.matched_container IS 'The shipper''s container this line was matched to (exact, or by the near key without the check digit); NULL when no booked container matches.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges.near_key IS 'True when the container matched only after ignoring a missing check digit.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges.bl_known IS 'True when the printed bill of lading is one of the shipper''s.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges.dup_rank IS '1 for the first line of a match key on all invoices, 2 and up for each further copy of the same charge.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges.container_type_std IS 'Printed container type translated to the shipper''s standard type.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges.booked_container_type IS 'Container type in the shipper''s booking, for comparison with container_type_std.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges.days IS 'Chargeable days as printed (demurrage and detention).';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_billed_charges.amount IS 'Line amount as printed; negative for a credit.';

COMMENT ON TABLE poc_workspace.sbx_cihan_giray_oner_logistics.gold_expected_charges IS 'AUTHORITATIVE (computed). What the shipper expects to be billed, from its bookings, container events and approved contract terms, never from the invoice. One uniform rule for all carriers: calendar days, free time starting the day after discharge or gate-out, the flat or first-tier rate.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_expected_charges.key_type IS 'CONTAINER for per-container charges, BL for per-bill-of-lading charges.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_expected_charges.days IS 'Expected chargeable days: elapsed days minus the contract''s free days.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_expected_charges.charge_end_date IS 'Last day the charge accrued (gate-out for demurrage, empty return for detention).';

COMMENT ON TABLE poc_workspace.sbx_cihan_giray_oner_logistics.gold_differences IS 'AUTHORITATIVE (computed). One row per difference between billed and expected charges (a finding); class_id groups findings with the same shape.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_differences.scope_level IS 'ROW_PRESENCE (a line or charge missing or extra), UNMAPPED (unknown wording) or FIELD_VALUE (a compared field differs).';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_differences.category IS 'For row presence: EXPECTED_ONLY, BILLED_ONLY, DUPLICATE or ORPHAN; UNMAPPED_WORDING for unknown wording.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_differences.field_name IS 'For field differences, the compared field: container_no, container_type, days, rate, currency or invoice_within_30_days.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_differences.expected_value IS 'The shipper''s value of the compared field.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_differences.billed_value IS 'The carrier''s value of the compared field.';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_differences.amount_at_stake IS 'Billed minus expected amount for this finding (negative when the shipper was billed less).';
COMMENT ON COLUMN poc_workspace.sbx_cihan_giray_oner_logistics.gold_differences.paired_expected_items IS 'Unmapped wording: charge items expected on the same container that no mapped line covers.';

-- ---------------------------------------------------------------------------------------------- informational keys
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.carriers ALTER COLUMN carrier_id SET NOT NULL;
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.carriers ADD CONSTRAINT carriers_pk PRIMARY KEY (carrier_id);
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.charge_catalogue ALTER COLUMN item SET NOT NULL;
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.charge_catalogue ADD CONSTRAINT charge_catalogue_pk PRIMARY KEY (item);
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base ALTER COLUMN entry_key SET NOT NULL;
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base ADD CONSTRAINT knowledge_base_pk PRIMARY KEY (entry_key);
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.value_map ALTER COLUMN map_type SET NOT NULL;
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.value_map ALTER COLUMN carrier_id SET NOT NULL;
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.value_map ALTER COLUMN carrier_value SET NOT NULL;
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.value_map ADD CONSTRAINT value_map_pk PRIMARY KEY (map_type, carrier_id, carrier_value);
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.bookings ALTER COLUMN container_no SET NOT NULL;
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.bookings ADD CONSTRAINT bookings_pk PRIMARY KEY (container_no);
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.bookings ADD CONSTRAINT bookings_carrier_fk FOREIGN KEY (carrier_id) REFERENCES poc_workspace.sbx_cihan_giray_oner_logistics.carriers;
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.container_events ADD CONSTRAINT container_events_booking_fk FOREIGN KEY (container_no) REFERENCES poc_workspace.sbx_cihan_giray_oner_logistics.bookings;
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.contract_terms ADD CONSTRAINT contract_terms_carrier_fk FOREIGN KEY (carrier_id) REFERENCES poc_workspace.sbx_cihan_giray_oner_logistics.carriers;
ALTER TABLE poc_workspace.sbx_cihan_giray_oner_logistics.contract_terms ADD CONSTRAINT contract_terms_item_fk FOREIGN KEY (item) REFERENCES poc_workspace.sbx_cihan_giray_oner_logistics.charge_catalogue;
