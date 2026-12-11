-- Review: what is waiting for a decision, the largest classes first, with the judge's or agent's reason.

SELECT p.proposal_id, p.proposed_by, p.kind, p.carrier_id,
       CASE p.kind WHEN 'VALUE_MAP' THEN concat(p.carrier_value, ' -> ', p.standard_value, ' (', lower(p.map_type), ')')
                   ELSE concat(p.title, ' [', p.action, ']') END AS proposal,
       c.finding_count, c.amount_at_stake, round(p.confidence, 2) AS confidence, p.rationale
FROM poc_workspace.sbx_cihan_giray_oner_logistics.proposals p
LEFT JOIN poc_workspace.sbx_cihan_giray_oner_logistics.gold_difference_classes c USING (class_id)
WHERE p.status = 'PROPOSED'
ORDER BY c.finding_count DESC NULLS LAST, p.proposal_id;
