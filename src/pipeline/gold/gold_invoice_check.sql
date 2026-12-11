-- Gold: the quality check of every invoice: do the lines read add up to the total the invoice prints, per currency?
-- A failure shows in the pipeline's data-quality metrics (expectation totals_match) and marks the file for the
-- fallback route (a vision model reading the page images), which is not built yet.
--
-- Printed totals of PDFs and scans are read here, by rule, from the parsed document text (no AI), so a corrected rule
-- applies to every file on the next refresh. The rule takes an amount in EUR or USD that follows TOTAL or AMOUNT DUE
-- within a few words: "TOPLAM / TOTAL EUR 63,694.50", "STATEMENT TOTAL: EUR 5,484.08", "TOTAL CONTAINERS 3 USD
-- 350.00COL". The largest amount per currency counts. XML invoices carry their total as a field (silver header).
-- An invoice with no readable total still shows its file name and number, with check_result FAIL.

CREATE OR REFRESH MATERIALIZED VIEW gold_invoice_check (
  CONSTRAINT totals_match EXPECT (printed_total IS NOT NULL AND lines_total IS NOT NULL
                                  AND abs(lines_total - printed_total) < 0.01)
)
COMMENT 'Per invoice and currency: lines read vs printed total.'
AS
WITH pdf_text AS (
  SELECT path,
    concat_ws(' ', transform(cast(parsed:document:elements AS ARRAY<VARIANT>),
                             e -> regexp_replace(cast(e:content AS STRING), '<[^>]+>', ' '))) AS doc_text
  FROM bronze_documents
),
pdf_totals AS (
  SELECT path, regexp_extract(s, '(EUR|USD) +[0-9]', 1) AS currency,
         CAST(replace(regexp_extract(s, '([0-9][0-9.,]*)$', 1), ',', '') AS DECIMAL(18,2)) AS amount
  FROM pdf_text
  LATERAL VIEW explode(regexp_extract_all(doc_text, '(TOTAL|AMOUNT DUE)[A-Z0-9 :]{0,30}?(EUR|USD) +[0-9][0-9.,]*', 0)) x AS s
),
xml_totals AS (
  SELECT h.path, t.currency, t.amount
  FROM silver_invoice_headers h LATERAL VIEW explode(h.printed_totals) x AS t
  WHERE h.source_format = 'ubl_xml'
),
printed AS (
  SELECT path, currency, max(amount) AS printed_total
  FROM (SELECT * FROM pdf_totals UNION ALL SELECT * FROM xml_totals)
  GROUP BY path, currency
),
lines AS (
  SELECT path, currency, count(*) AS line_count, CAST(sum(amount) AS DECIMAL(18,2)) AS lines_total
  FROM silver_charge_lines GROUP BY path, currency
),
checked AS (
  SELECT coalesce(p.path, l.path) AS path, coalesce(p.currency, l.currency) AS currency,
         l.line_count, l.lines_total, p.printed_total
  FROM printed p FULL JOIN lines l ON l.path = p.path AND l.currency = p.currency
)
SELECT c.path, h.file_name, h.invoice_no, h.source_format, h.parse_method, c.currency, c.line_count, c.lines_total,
       c.printed_total,
       CASE WHEN abs(c.lines_total - c.printed_total) < 0.01 THEN 'PASS' ELSE 'FAIL' END AS check_result
FROM checked c LEFT JOIN silver_invoice_headers h USING (path);
