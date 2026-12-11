-- Silver: what each column of each table means. Carriers head their columns in their own language and
-- abbreviations (Gun, Tutar, Dvz, Tage, Betrag, Whg, ...). One ai_extract call per table sees ALL its headings
-- together and returns the column number of each standard field (-1 if absent), so a heading is read in context
-- ("Tip" next to "Konteyner" is the container type). A table that is not a charge table (e.g. the invoice's
-- header block) gets no amount column and its rows are dropped in silver_charge_lines. Once per new file.

CREATE OR REFRESH STREAMING TABLE silver_table_columns
COMMENT 'One row per table in each invoice PDF: its headings and the column number of each standard field.'
AS SELECT
  path, file_name, table_idx, headings,
  map_from_entries(transform(filter(array(
      named_struct('k', 'container_no', 'v', try_cast(cast(x:response:container_no AS STRING) AS INT)),
      named_struct('k', 'container_type', 'v', try_cast(cast(x:response:container_type AS STRING) AS INT)),
      named_struct('k', 'bl_number', 'v', try_cast(cast(x:response:bl_number AS STRING) AS INT)),
      named_struct('k', 'description', 'v', try_cast(cast(x:response:description AS STRING) AS INT)),
      named_struct('k', 'from_date', 'v', try_cast(cast(x:response:from_date AS STRING) AS INT)),
      named_struct('k', 'to_date', 'v', try_cast(cast(x:response:to_date AS STRING) AS INT)),
      named_struct('k', 'days', 'v', try_cast(cast(x:response:days AS STRING) AS INT)),
      named_struct('k', 'rate', 'v', try_cast(cast(x:response:rate AS STRING) AS INT)),
      named_struct('k', 'amount', 'v', try_cast(cast(x:response:amount AS STRING) AS INT)),
      named_struct('k', 'currency', 'v', try_cast(cast(x:response:currency AS STRING) AS INT))),
    s -> s.v IS NOT NULL AND s.v >= 0 AND s.v < size(headings)), s -> struct(s.k, s.v)))      AS field_columns,
  current_timestamp()                                                          AS classified_at
FROM (
  SELECT *,
    ai_extract(
      concat('Column headings of one table, numbered from 0: ',
             concat_ws(' | ', transform(headings, (h, i) -> concat(i, ' = ', h)))),
      '{"container_no":   {"type": "integer", "description": "Number of the column with the container number (owner code + digits), -1 if none"},
        "container_type": {"type": "integer", "description": "Number of the column with the container type or size code, -1 if none"},
        "bl_number":      {"type": "integer", "description": "Number of the column with the bill of lading number, -1 if none"},
        "description":    {"type": "integer", "description": "Number of the column describing the charge or service, -1 if none"},
        "from_date":      {"type": "integer", "description": "Number of the column with the start date of the charge period, -1 if none"},
        "to_date":        {"type": "integer", "description": "Number of the column with the end date of the charge period, -1 if none"},
        "days":           {"type": "integer", "description": "Number of the column with the number of days charged, -1 if none"},
        "rate":           {"type": "integer", "description": "Number of the column with the unit price or daily rate, -1 if none"},
        "amount":         {"type": "integer", "description": "Number of the column with the line amount, -1 if none"},
        "currency":       {"type": "integer", "description": "Number of the column with the currency code, -1 if none"}}',
      map('version', '2.0',
          'instructions', 'The table comes from an ocean carrier invoice. Headings may be Turkish, German, French '
                          'or English, often abbreviated (e.g. Gun = days, Tutar = amount, Dvz = currency, '
                          'Whg = Waehrung = currency). If the table is not a table of charges, answer -1 for every '
                          'field.')) AS x
  FROM (
    SELECT d.path, d.file_name, t.table_idx,
      transform(slice(split(regexp_extract(cast(t.el:content AS STRING), '(?s)<tr[^>]*>(.*?)</tr>', 1), '</t[dh]>'), 1, size(split(regexp_extract(cast(t.el:content AS STRING), '(?s)<tr[^>]*>(.*?)</tr>', 1), '</t[dh]>')) - 1),
                c -> trim(regexp_replace(c, '<[^>]+>', '')))                     AS headings
    FROM STREAM(bronze_documents) d
    LATERAL VIEW posexplode(filter(cast(d.parsed:document:elements AS ARRAY<VARIANT>),
                                   e -> cast(e:type AS STRING) = 'table')) t AS table_idx, el
  )
);
