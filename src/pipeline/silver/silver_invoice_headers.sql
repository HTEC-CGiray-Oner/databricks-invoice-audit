-- Silver: one row per invoice file with its header. Two sources fan into one table (append flows):
--   PDFs and scans: ai_extract reads the start of the document text (the header block may be parsed as text or
--                   as a small table; labels may be Turkish, German or French; stamps ignored), once per new file.
--                   printed_totals here is the first, narrow rule ("TOTAL EUR ..."), kept for the rows already read;
--                   the totals check reads PDF totals itself (gold_invoice_check), so its rule re-applies on refresh.
--   XML:            the header fields, no AI.

CREATE OR REFRESH STREAMING TABLE silver_invoice_headers (
  CONSTRAINT has_invoice_no EXPECT (invoice_no IS NOT NULL),
  CONSTRAINT has_contract   EXPECT (service_contract IS NOT NULL)
)
COMMENT 'One row per invoice file: number, date, carrier, service contract and printed totals.';

CREATE FLOW pdf_invoice_headers AS INSERT INTO silver_invoice_headers BY NAME
SELECT
  path, file_name, source_format, parse_method,
  cast(x:response:invoice_no AS STRING)                         AS invoice_no,
  coalesce(try_to_date(cast(x:response:invoice_date AS STRING)),
           try_to_date(cast(x:response:invoice_date AS STRING), 'dd.MM.yyyy')) AS invoice_date,
  cast(x:response:carrier_name AS STRING)                       AS carrier_name,
  upper(trim(cast(x:response:service_contract AS STRING)))      AS service_contract,
  transform(regexp_extract_all(doc_text, 'TOTAL (EUR|USD) +[0-9][0-9.,]*', 0),
            s -> named_struct('currency', regexp_extract(s, '(EUR|USD)', 1),
                              'amount', cast(replace(regexp_extract(s, '([0-9][0-9.,]*)$', 1), ',', '') AS DECIMAL(18,2))))
                                                                AS printed_totals,
  current_timestamp()                                           AS extracted_at
FROM (
  SELECT *,
    ai_extract(left(doc_text, 6000),
      '{"invoice_no": {"type": "string", "description": "The invoice number"},
        "invoice_date": {"type": "string", "description": "Invoice date as YYYY-MM-DD"},
        "carrier_name": {"type": "string", "description": "Name of the shipping line that issued the invoice"},
        "service_contract": {"type": "string", "description": "Service contract reference, e.g. NW-SC-2026-014-A"}}',
      map('version', '2.0',
          'instructions', 'Header of an ocean carrier invoice. Field labels may be Turkish, German or French next to '
                          'English. Ignore rubber stamps such as RECEIVED with a date.')) AS x
  FROM (
    SELECT path, file_name, source_format, parse_method,
      concat_ws('\n', transform(filter(cast(parsed:document:elements AS ARRAY<VARIANT>),
                                       e -> cast(e:type AS STRING) NOT IN ('table', 'page_number', 'page_footer')),
                                e -> cast(e:content AS STRING)))                                AS header_text,
      concat_ws(' ', transform(cast(parsed:document:elements AS ARRAY<VARIANT>),
                               e -> regexp_replace(cast(e:content AS STRING), '<[^>]+>', ' '))) AS doc_text
    FROM STREAM(bronze_documents)
  )
);

CREATE FLOW xml_invoice_headers AS INSERT INTO silver_invoice_headers BY NAME
SELECT
  path, file_name,
  'ubl_xml'                                                             AS source_format,
  'xml'                                                                 AS parse_method,
  cast(`cbc:ID` AS STRING)                                              AS invoice_no,
  try_to_date(cast(`cbc:IssueDate` AS STRING))                          AS invoice_date,
  cast(`cac:AccountingSupplierParty`.`cac:Party`.`cac:PartyName`.`cbc:Name` AS STRING) AS carrier_name,
  upper(trim(cast(`cac:ContractDocumentReference`.`cbc:ID` AS STRING))) AS service_contract,
  array(named_struct('currency', cast(`cac:LegalMonetaryTotal`.`cbc:PayableAmount`._currencyID AS STRING),
                     'amount', cast(`cac:LegalMonetaryTotal`.`cbc:PayableAmount`._VALUE AS DECIMAL(18,2))))
                                                                        AS printed_totals,
  current_timestamp()                                                   AS extracted_at
FROM STREAM(bronze_einvoices);
