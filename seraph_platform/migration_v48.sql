-- Semantic format fence: older hosts do not apply structural promotion holds.
-- No knowledge, acceptance or permission rows are rewritten by migration.
INSERT INTO platform_meta(key,value) VALUES ('promotion_structural_guard','promotion-structural-hold/v1');
