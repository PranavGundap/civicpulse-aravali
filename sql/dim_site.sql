-- One row per site with SLA targets and penalty rules.

CREATE OR REPLACE TABLE dim_site AS
SELECT
    site,
    p1_hrs,
    p2_hrs,
    p3_hrs,
    hours_basis,
    p1_rate,
    p2_rate,
    p3_rate,
    monthly_cap_rs
FROM site_sla_targets
ORDER BY site;
