-- Judge, step 4: one ai_query per class and judge kind; each run appends its rows under a new run_id.
--   KB judge    a class with knowledge base candidates: does one of them explain it? (today's three verdicts)
--                 EXPLAINS_VALUES  the entry covers this field or category and these values, and the samples agree
--                 EXPLAINS_BROADLY it could apply only in general terms
--                 NO_MATCH
--   CODE judge  a class with code candidates: which standard code does the carrier's wording or code mean?
--                 MAPS_TO (with the code) / NEW_CODE (none of them: a charge the shipper does not know) / UNSURE
-- The guard (as today's): the model may only name one of its own candidates.
--   KB:   EXPLAINS_VALUES at confidence >= 0.75 -> KB_MATCH; below it, or EXPLAINS_BROADLY -> UNCERTAIN
--   CODE: MAPS_TO at confidence >= 0.75 -> VALUE_MAP_PROPOSAL; below it, or UNSURE -> UNCERTAIN; NEW_CODE -> NEW_CODE
--   a class with no candidates of either kind: NO_CANDIDATES, no model call
-- Chat endpoint: databricks-claude-sonnet-5-5, as today. No temperature or responseFormat (the endpoint rejects
-- both); the prompt asks for JSON and from_json reads it. failOnError => false: one failed call is one FAILED row.

CREATE TABLE IF NOT EXISTS poc_workspace.sbx_cihan_giray_oner_logistics.judge_verdicts (
  run_id        STRING,
  judged_at     TIMESTAMP,
  class_id      STRING,
  class_label   STRING,
  judge_kind    STRING COMMENT 'KB, CODE or NONE (no candidates)',
  verdict       STRING COMMENT 'KB_MATCH, VALUE_MAP_PROPOSAL, NEW_CODE, UNCERTAIN, NO_MATCH, NO_CANDIDATES or FAILED',
  model_verdict STRING COMMENT 'what the model said, before the guard',
  choice        STRING COMMENT 'the kb_entry_id or standard code the model named',
  confidence    DOUBLE,
  rationale     STRING,
  candidates    ARRAY<STRING>,
  model         STRING,
  prompt        STRING,
  answer        STRING,
  error         STRING
) COMMENT 'The judge''s verdicts per run, class and judge kind, with the prompt and the raw answer.';

INSERT INTO poc_workspace.sbx_cihan_giray_oner_logistics.judge_verdicts
WITH run AS (
  SELECT concat('JUDGE-', date_format(current_timestamp(), 'yyyyMMdd-HHmmss')) AS run_id, current_timestamp() AS judged_at
),
e AS (SELECT * FROM poc_workspace.sbx_cihan_giray_oner_logistics.class_evidence),
asked AS (
  SELECT e.class_id, e.class_label, 'KB' AS judge_kind,
         transform(e.kb_candidates, k -> k.ref_key) AS candidates,
         concat(
           'You review one class of differences found when an ocean carrier''s invoice lines were compared with the ',
           'charges the shipper expects from its own bookings, container events and approved contract terms ',
           '(container events and other companies'' bookings from outside sources a person approved count as evidence). ',
           'Decide whether one of the knowledge base entries below explains it.\n\n',
           'Difference: ', e.search_text, '\n',
           'Lines affected: ', CAST(e.finding_count AS STRING),
           '; amount at stake: ', coalesce(CAST(e.amount_at_stake AS STRING), 'none'),
           '; matched lines of the same carrier and charge without this difference: ', CAST(e.matched_count AS STRING), '\n\n',
           'Sample lines:\n', coalesce(nullif(array_join(transform(e.samples, s -> concat('- ', s)), '\n'), ''), '(none)'), '\n\n',
           'Knowledge base candidates, the narrowest rule first:\n',
           array_join(transform(e.kb_candidates, k -> concat(
             '- kb_entry_id: ', k.ref_key, '\n',
             '  Title: ', k.title, '\n',
             '  Explanation: ', k.explanation, '\n',
             '  Scope: carrier ', coalesce(k.scope_carrier, 'any'), ', charge ', coalesce(k.scope_item, 'any'),
             ', field or category ', coalesce(k.scope_field_or_category, 'any'),
             CASE WHEN k.criterion NOT LIKE '%"note"%' THEN concat('\n  Criterion: ', k.criterion) ELSE '' END)), '\n'),
           '\n\n',
           'Classify how well the best candidate explains this difference:\n',
           '- EXPLAINS_VALUES: the entry is about this field or category and this charge (its explanation or criterion ',
           'covers exactly this difference), and the sample lines show it.\n',
           '- EXPLAINS_BROADLY: the entry could apply only in general terms (for example a general rule about how a ',
           'charge is counted that names neither this difference nor these values); nothing in it ties it to these lines.\n',
           '- NO_MATCH: no candidate fits.\n',
           'Similarity alone is not evidence; do not guess. For EXPLAINS_VALUES or EXPLAINS_BROADLY give that entry''s ',
           'kb_entry_id; for NO_MATCH give null. Give a confidence from 0 to 1 and a rationale of at most three ',
           'sentences that cites the sample values.\n\n',
           'Reply with only this JSON object, no other text: {"verdict": "EXPLAINS_VALUES" or "EXPLAINS_BROADLY" or ',
           '"NO_MATCH", "kb_entry_id": string or null, "confidence": number, "rationale": string}') AS prompt
  FROM e WHERE size(e.kb_candidates) > 0
  UNION ALL
  SELECT e.class_id, e.class_label, 'CODE',
         transform(e.code_candidates, k -> k.ref_key),
         concat(
           'An ocean carrier''s invoice uses a ',
           CASE WHEN e.category = 'UNMAPPED_WORDING' THEN 'charge wording' ELSE 'container type code' END,
           ' that the shipper''s value map does not know. Decide which of the shipper''s standard codes it means. ',
           'Carriers write in their own language and with their own codes.\n\n',
           'Carrier: ', e.carrier_id, '\n',
           CASE WHEN e.category = 'UNMAPPED_WORDING' THEN 'Carrier wording: "' ELSE 'Carrier code: "' END,
           e.code_text, '"\n',
           'Lines affected: ', CAST(e.finding_count AS STRING), '\n',
           'Evidence from the shipper''s data: ', e.code_evidence, '\n\n',
           'Sample lines:\n', coalesce(nullif(array_join(transform(e.samples, s -> concat('- ', s)), '\n'), ''), '(none)'), '\n\n',
           'Candidate standard codes:\n',
           array_join(transform(e.code_candidates, k -> concat(
             '- ', k.ref_key,
             CASE WHEN k.name <> k.ref_key THEN concat(' (', k.name, ')') ELSE '' END,
             coalesce(concat(': ', k.definition), ''))), '\n'),
           '\n\n',
           'Classify:\n',
           '- MAPS_TO: the carrier''s ', CASE WHEN e.category = 'UNMAPPED_WORDING' THEN 'wording' ELSE 'code' END,
           ' is a name for exactly one of these codes, and the evidence and sample lines agree.\n',
           '- NEW_CODE: it is something none of these codes covers.\n',
           '- UNSURE: the evidence does not settle it.\n',
           'A similar-looking word is not evidence on its own; do not guess. For MAPS_TO give that code; otherwise ',
           'give null. Give a confidence from 0 to 1 and a rationale of at most three sentences.\n\n',
           'Reply with only this JSON object, no other text: {"verdict": "MAPS_TO" or "NEW_CODE" or "UNSURE", ',
           '"code": string or null, "confidence": number, "rationale": string}')
  FROM e WHERE size(e.code_candidates) > 0
),
answered AS (
  SELECT a.*, ai_query('databricks-claude-sonnet-5-5', a.prompt, failOnError => false) AS reply
  FROM asked a
),
parsed AS (
  SELECT *,
         from_json(regexp_extract(reply.result, '(?s)[{].*[}]', 0),
                   'verdict STRING, kb_entry_id STRING, code STRING, confidence DOUBLE, rationale STRING') AS j
  FROM answered
)
SELECT
  run.run_id, run.judged_at, p.class_id, p.class_label, p.judge_kind,
  CASE
    WHEN p.reply.errorMessage IS NOT NULL OR p.j IS NULL OR p.j.verdict IS NULL THEN 'FAILED'
    WHEN p.j.verdict IN ('NO_MATCH') THEN 'NO_MATCH'
    WHEN p.j.verdict = 'NEW_CODE' THEN 'NEW_CODE'
    WHEN p.j.verdict = 'UNSURE' THEN 'UNCERTAIN'
    WHEN NOT array_contains(p.candidates, coalesce(p.j.kb_entry_id, p.j.code, '')) THEN 'NO_MATCH'
    WHEN p.j.verdict = 'EXPLAINS_BROADLY' THEN 'UNCERTAIN'
    WHEN p.j.verdict = 'EXPLAINS_VALUES' AND p.judge_kind = 'KB' AND p.j.confidence >= 0.75 THEN 'KB_MATCH'
    WHEN p.j.verdict = 'MAPS_TO' AND p.judge_kind = 'CODE' AND p.j.confidence >= 0.75 THEN 'VALUE_MAP_PROPOSAL'
    WHEN p.j.verdict IN ('EXPLAINS_VALUES', 'MAPS_TO') THEN 'UNCERTAIN'
    ELSE 'FAILED'
  END AS verdict,
  p.j.verdict AS model_verdict,
  coalesce(p.j.kb_entry_id, p.j.code) AS choice,
  least(greatest(p.j.confidence, 0D), 1D) AS confidence,
  CASE
    WHEN p.j.verdict IN ('EXPLAINS_VALUES', 'EXPLAINS_BROADLY', 'MAPS_TO')
         AND NOT array_contains(p.candidates, coalesce(p.j.kb_entry_id, p.j.code, ''))
      THEN concat('Guard: the model named ', coalesce(p.j.kb_entry_id, p.j.code, 'nothing'),
                  ', which is not among its candidates. ', coalesce(p.j.rationale, ''))
    WHEN p.j.verdict = 'EXPLAINS_BROADLY' THEN concat('Broad: ', coalesce(p.j.rationale, ''))
    ELSE p.j.rationale
  END AS rationale,
  p.candidates,
  'databricks-claude-sonnet-5-5' AS model,
  p.prompt, p.reply.result AS answer, p.reply.errorMessage AS error
FROM parsed p CROSS JOIN run
UNION ALL
SELECT run.run_id, run.judged_at, e.class_id, e.class_label, 'NONE', 'NO_CANDIDATES', NULL, NULL, NULL, NULL,
       CAST(array() AS ARRAY<STRING>), NULL, NULL, NULL, NULL
FROM e CROSS JOIN run
WHERE size(e.kb_candidates) = 0 AND size(e.code_candidates) = 0;
