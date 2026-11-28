-- When each rule fired. Until now the rules table only said that a rule fired
-- (is_active = 0), and the time was only in alert_events.
--
-- The table already holds rules on Azure, so it is changed in place: a new
-- column that may be empty, filled for every rule that has already fired from
-- its row in alert_events. Rules that have not fired keep NULL. No row is
-- dropped or recreated. Both tables belong to this service, so reading
-- alert_events here crosses no seam.
--
-- Never edit this file once it has run. A correction is a new file.

ALTER TABLE alert_rules ADD fired_at NVARCHAR(32) NULL;
GO

-- A rule fires once, so it has one event at most. MIN keeps this safe anyway.
UPDATE alert_rules
SET fired_at = (
    SELECT MIN(e.triggered_at)
    FROM alert_events AS e
    WHERE e.rule_id = alert_rules.id
)
WHERE is_active = 0;
