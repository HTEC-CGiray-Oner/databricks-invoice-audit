-- Bronze, step 2 (first test, run by hand on the SQL warehouse): XML e-invoices (UBL 2.1, EN 16931 shape) are
-- read without AI, one row per InvoiceLine, with the invoice header joined on. Same router as DESIGN.md.

CREATE OR REPLACE TABLE poc_workspace.sbx_cihan_giray_oner_logistics.bronze_einvoice_lines
COMMENT 'One row per InvoiceLine of an XML e-invoice, read without AI.'
AS
WITH lines AS (
  SELECT _metadata.file_path AS path, *
  FROM read_files('/Volumes/poc_workspace/sbx_cihan_giray_oner_logistics/carrier_documents/inbox/*.xml',
                  format => 'xml', rowTag => 'cac:InvoiceLine')
),
headers AS (
  SELECT _metadata.file_path AS path, `cbc:ID` AS invoice_no, `cbc:IssueDate` AS invoice_date,
         `cac:ContractDocumentReference`.`cbc:ID` AS service_contract,
         `cac:AccountingSupplierParty`.`cac:Party`.`cac:PartyName`.`cbc:Name` AS supplier_name
  FROM read_files('/Volumes/poc_workspace/sbx_cihan_giray_oner_logistics/carrier_documents/inbox/*.xml',
                  format => 'xml', rowTag => 'Invoice')
)
SELECT
  l.path,
  regexp_extract(l.path, '([^/]+)$', 1)                                   AS file_name,
  'ubl_xml'                                                               AS source_format,
  'xml'                                                                   AS parse_method,
  h.invoice_no, h.invoice_date, h.service_contract, h.supplier_name,
  l.`cbc:ID`                                                              AS line_no,
  l.`cac:Item`.`cbc:Description`                                          AS wording,
  l.`cbc:InvoicedQuantity`._VALUE                                         AS quantity,
  l.`cbc:InvoicedQuantity`._unitCode                                      AS unit,
  l.`cac:Price`.`cbc:PriceAmount`._VALUE                                  AS rate,
  l.`cbc:LineExtensionAmount`._VALUE                                      AS amount,
  l.`cbc:LineExtensionAmount`._currencyID                                 AS currency,
  l.`cac:InvoicePeriod`.`cbc:StartDate`                                   AS from_date,
  l.`cac:InvoicePeriod`.`cbc:EndDate`                                     AS to_date,
  map_from_entries(transform(l.`cac:Item`.`cac:AdditionalItemProperty`,
                             p -> struct(p.`cbc:Name`, cast(p.`cbc:Value` AS STRING)))) AS properties
FROM lines l JOIN headers h USING (path);
