-- One row per valid service request.

CREATE OR REPLACE TABLE fact_service_requests AS
SELECT
    req_no,
    raised_on,
    completed_on,
    category,
    site,
    status,
    source,
    priority,
    source_file,
    run_id
FROM service_requests;