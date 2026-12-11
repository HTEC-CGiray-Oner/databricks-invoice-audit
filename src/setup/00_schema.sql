-- Setup, once: this case's own schema (not bundle-managed, so development mode's dev_<user>_ prefix never applies).
-- The bundle then creates the volume carrier_documents in it.

CREATE SCHEMA IF NOT EXISTS poc_workspace.sbx_cihan_giray_oner_logistics
COMMENT 'Ocean freight invoice audit case (synthetic data)';
