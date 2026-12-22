-- One row per unique service request category.
-- One row per unique service request category.

CREATE OR REPLACE TABLE dim_category AS
SELECT DISTINCT
    category
FROM service_requests
WHERE category IS NOT NULL
ORDER BY category;