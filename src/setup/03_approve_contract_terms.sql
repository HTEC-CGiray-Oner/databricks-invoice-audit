-- Run only after a person has checked silver_contract_terms_proposed against the contract PDF:
-- replaces the approved terms with the proposed ones and records who approved them and when.

INSERT OVERWRITE poc_workspace.sbx_cihan_giray_oner_logistics.contract_terms
SELECT carrier_id, item, container_type, basis, free_days, rate, tier, currency, valid_from, valid_to,
       service_contract, file_name, current_user() AS approved_by, current_timestamp() AS approved_at
FROM poc_workspace.sbx_cihan_giray_oner_logistics.silver_contract_terms_proposed;
