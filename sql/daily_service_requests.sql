-- One row per raised date, site and category.

CREATE OR REPLACE TABLE daily_service_requests AS
SELECT
    CAST(raised_on AS DATE) AS request_date,
    site,
    category,
    COUNT(*) AS total_requests,
    COUNT(completed_on) AS closed_requests,
    COUNT(*) - COUNT(completed_on) AS open_requests
FROM service_requests
GROUP BY
    CAST(raised_on AS DATE),
    site,
    category
ORDER BY
    request_date,
    site,
    category;