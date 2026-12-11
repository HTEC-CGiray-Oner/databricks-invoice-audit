-- Setup, once: the person-checked contract terms the gold layer computes the expected side from. Starts empty;
-- filled by 03_approve_contract_terms.sql after a person has checked silver_contract_terms_proposed.
-- Kept outside the pipeline on purpose: the pipeline proposes, a person approves.

CREATE TABLE IF NOT EXISTS poc_workspace.sbx_cihan_giray_oner_logistics.contract_terms (
  carrier_id       STRING,
  item             STRING,
  container_type   STRING,
  basis            STRING,
  free_days        INT,
  rate             DECIMAL(18,2),
  tier             STRING,
  currency         STRING,
  valid_from       DATE,
  valid_to         DATE,
  service_contract STRING,
  file_name        STRING,
  approved_by      STRING,
  approved_at      TIMESTAMP
)
COMMENT 'Contract terms checked and approved by a person; the reference for the expected charges.';
