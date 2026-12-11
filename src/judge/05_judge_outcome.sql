-- Judge, step 5: one outcome per class from the latest judge run; what the agents start from.
--   KB_MATCH            an approved entry explains the class (detail: the entry, action: the entry's ACCEPT/DISPUTE)
--   VALUE_MAP_PROPOSAL  the carrier's wording or code means a standard code (detail: the code); a person adds the
--                       value map row
--   UNEXPLAINED         anything else; judge_detail keeps what the judge said (UNCERTAIN, NEW_CODE, NO_MATCH, ...)

CREATE OR REPLACE VIEW poc_workspace.sbx_cihan_giray_oner_logistics.judge_outcome
COMMENT 'Per difference class, the latest judge run''s outcome: KB_MATCH, VALUE_MAP_PROPOSAL or UNEXPLAINED.'
AS
WITH latest AS (
  SELECT * FROM poc_workspace.sbx_cihan_giray_oner_logistics.judge_verdicts
  WHERE run_id = (SELECT max(run_id) FROM poc_workspace.sbx_cihan_giray_oner_logistics.judge_verdicts)
),
per_class AS (
  SELECT class_id, first(run_id) AS run_id, first(class_label) AS class_label,
         max_by(choice, CASE verdict WHEN 'KB_MATCH' THEN 2 WHEN 'VALUE_MAP_PROPOSAL' THEN 1 ELSE 0 END) AS best_choice,
         max(CASE verdict WHEN 'KB_MATCH' THEN 2 WHEN 'VALUE_MAP_PROPOSAL' THEN 1 ELSE 0 END) AS best,
         concat_ws('; ', collect_list(concat(judge_kind, ' ', verdict,
                                            coalesce(concat(' ', choice), ''),
                                            coalesce(concat(' @', CAST(round(confidence, 2) AS STRING)), '')))) AS judge_detail
  FROM latest GROUP BY class_id
)
SELECT p.run_id, p.class_id, p.class_label,
       CASE p.best WHEN 2 THEN 'KB_MATCH' WHEN 1 THEN 'VALUE_MAP_PROPOSAL' ELSE 'UNEXPLAINED' END AS outcome,
       CASE WHEN p.best > 0 THEN p.best_choice END                                                AS detail,
       CASE WHEN p.best = 2 THEN k.action END                                                     AS action,
       p.judge_detail
FROM per_class p
LEFT JOIN poc_workspace.sbx_cihan_giray_oner_logistics.knowledge_base k
  ON p.best = 2 AND k.entry_key = p.best_choice;
