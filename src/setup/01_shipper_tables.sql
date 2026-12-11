-- Setup: the shipper's own tables, loaded from the CSVs that data_gen/generate.py writes and that are uploaded to
-- /Volumes/poc_workspace/sbx_cihan_giray_oner_logistics/carrier_documents/shipper_tables/.
-- escape => '"': the CSV writer doubles quotes inside fields (the knowledge base's JSON criteria).
-- The truth files (billed_lines_truth, expected_charges_truth, contract_terms_truth, answer_key) are never uploaded.

CREATE OR REPLACE TABLE poc_workspace.sbx_cihan_giray_oner_logistics.bookings AS
SELECT * EXCEPT (_rescued_data)
FROM read_files('/Volumes/poc_workspace/sbx_cihan_giray_oner_logistics/carrier_documents/shipper_tables/bookings.csv',
                format => 'csv', header => true, inferSchema => true, multiLine => true, escape => '"');

CREATE OR REPLACE TABLE poc_workspace.sbx_cihan_giray_oner_logistics.container_events AS
SELECT * EXCEPT (_rescued_data)
FROM read_files('/Volumes/poc_workspace/sbx_cihan_giray_oner_logistics/carrier_documents/shipper_tables/container_events.csv',
                format => 'csv', header => true, inferSchema => true, multiLine => true, escape => '"');

CREATE OR REPLACE TABLE poc_workspace.sbx_cihan_giray_oner_logistics.carriers AS
SELECT * EXCEPT (_rescued_data)
FROM read_files('/Volumes/poc_workspace/sbx_cihan_giray_oner_logistics/carrier_documents/shipper_tables/carriers.csv',
                format => 'csv', header => true, inferSchema => true, multiLine => true, escape => '"');

CREATE OR REPLACE TABLE poc_workspace.sbx_cihan_giray_oner_logistics.charge_catalogue AS
SELECT * EXCEPT (_rescued_data)
FROM read_files('/Volumes/poc_workspace/sbx_cihan_giray_oner_logistics/carrier_documents/shipper_tables/charge_catalogue.csv',
                format => 'csv', header => true, inferSchema => true, multiLine => true, escape => '"');

CREATE OR REPLACE TABLE poc_workspace.sbx_cihan_giray_oner_logistics.value_map AS
SELECT * EXCEPT (_rescued_data)
FROM read_files('/Volumes/poc_workspace/sbx_cihan_giray_oner_logistics/carrier_documents/shipper_tables/value_map.csv',
                format => 'csv', header => true, inferSchema => true, multiLine => true, escape => '"');

CREATE OR REPLACE TABLE poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base AS
SELECT * EXCEPT (_rescued_data)
FROM read_files('/Volumes/poc_workspace/sbx_cihan_giray_oner_logistics/carrier_documents/shipper_tables/knowledge_base.csv',
                format => 'csv', header => true, inferSchema => true, multiLine => true, escape => '"');
