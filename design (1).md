# CivicPulse – Database Design Document

**Project:** CivicPulse Phase 1: Data Foundation and Service Analytics  
**Client context in repository:** Aravali Estates Facility Services Private Limited  
**Status:** Proposed design – mentor/client review required  
**Database:** DuckDB  

## 1. Purpose and scope

This document proposes the initial DuckDB table structure and row-check reason codes for the CivicPulse service and SLA analytics pipeline. The repository currently contains ingestion and validation stubs; it does not yet define executable DuckDB schemas, source-data columns, or validation reason-code constants. Therefore, the table names, columns, and reason codes below are a proposal for review, not a description of already implemented database objects. Confirm the source-file fields, business definitions, and SLA rules with the mentor/client before treating this design as approved.

## 2. Tables

The following six logical table groups are proposed. Names use lowercase snake_case. Types are DuckDB SQL types.

- **Raw table – `raw_service_records`**: stores each source record as received, preserving the original payload for traceability.
  - `raw_record_id BIGINT` – generated unique identifier for the ingested record.
  - `run_id BIGINT` – ingestion run that received the record.
  - `source_file_name VARCHAR` – original input filename.
  - `source_row_number BIGINT` – row number within the source file, where available.
  - `ingested_at TIMESTAMP` – time the record was ingested.
  - `raw_payload JSON` – original record content without business-field transformation.

- **Rejects table – `rejected_service_records`**: stores records that fail one or more row-level checks, together with the reason for rejection.
  - `reject_id BIGINT` – generated unique identifier for the rejected record.
  - `raw_record_id BIGINT` – identifier of the corresponding raw record.
  - `run_id BIGINT` – processing run that evaluated the record.
  - `reason_code VARCHAR` – stable validation code from Section 3.
  - `reason_message VARCHAR` – human-readable detail, if available.
  - `rejected_at TIMESTAMP` – time the record was rejected.
  - `raw_payload JSON` – original record content retained for investigation.

- **Run log table – `pipeline_run_log`**: records the outcome and row counts for each pipeline execution.
  - `run_id BIGINT` – unique identifier for a pipeline run.
  - `started_at TIMESTAMP` – run start time.
  - `finished_at TIMESTAMP` – run completion time; NULL while the run is in progress.
  - `run_status VARCHAR` – proposed values: `RUNNING`, `SUCCESS`, `FAILED`.
  - `source_name VARCHAR` – source or dataset processed.
  - `rows_read BIGINT` – number of rows read.
  - `rows_loaded BIGINT` – number of rows accepted and loaded.
  - `rows_quarantined BIGINT` – number of rows rejected/quarantined.
  - `error_message VARCHAR` – run-level error detail, if any.

- **Fact table – `fact_service_requests`**: stores validated service-request/work-order events for service and SLA analysis. Confirm that these fields exist in the agreed source data.
  - `service_request_id VARCHAR` – source/business identifier for the service request.
  - `site_id VARCHAR` – site identifier, linked to the site dimension.
  - `service_type_id VARCHAR` – service category identifier, linked to the service-type dimension.
  - `created_at TIMESTAMP` – request creation time.
  - `assigned_at TIMESTAMP` – assignment time, when available.
  - `resolved_at TIMESTAMP` – resolution/completion time, when available.
  - `due_at TIMESTAMP` – SLA due time, when supplied or derived by an approved rule.
  - `priority VARCHAR` – source priority value, when available.
  - `status VARCHAR` – normalized request status.
  - `source_file_name VARCHAR` – source filename for lineage.
  - `run_id BIGINT` – pipeline run that loaded the fact row.

- **Dimension table – `dim_site`**: stores descriptive site/location attributes used to group service requests.
  - `site_id VARCHAR` – unique site business key.
  - `site_name VARCHAR` – site display name.
  - `site_location VARCHAR` – site address/area, if provided.
  - `is_active BOOLEAN` – whether the site is active, if the source/business rules provide this value.

- **Daily table – `daily_service_sla_summary`**: stores daily aggregated service and SLA measures for reporting. The aggregation grain is one row per date, site, and service type.
  - `service_date DATE` – reporting date.
  - `site_id VARCHAR` – site grouping key.
  - `service_type_id VARCHAR` – service category grouping key.
  - `requests_created BIGINT` – number of requests created on the date.
  - `requests_resolved BIGINT` – number of requests resolved on the date.
  - `requests_within_sla BIGINT` – resolved requests meeting the agreed SLA rule.
  - `requests_breached_sla BIGINT` – requests breaching the agreed SLA rule.
  - `average_resolution_minutes DOUBLE` – average elapsed resolution time in minutes, where calculable.
  - `refreshed_at TIMESTAMP` – time the daily summary was generated.

### 2.1 Table relationships and processing flow

1. Source rows are copied into `raw_service_records` with their original payload and ingestion metadata.
2. Row-level checks are applied to raw records.
3. Records that fail checks are written to `rejected_service_records`, with one reason-code entry per failed check (subject to confirmation of whether the implementation stores one or multiple reject rows per raw record).
4. Valid records are transformed and loaded into `fact_service_requests`.
5. `dim_site` provides descriptive site attributes for analysis. A service-type dimension may also be required if the source contains a service taxonomy; confirm whether it should be added as a separate dimension table.
6. `daily_service_sla_summary` is generated from validated facts using mentor/client-approved definitions of reporting date and SLA compliance.
7. `pipeline_run_log` records run status and reconciliation counts. The expected reconciliation rule, already reflected in `tests/test_pipeline.py`, is `rows_read = rows_loaded + rows_quarantined`.

## 3. Row-check reason codes

The repository currently does not implement named reason codes. The following codes are proposed candidates for review. Keep only checks that match the actual source fields and agreed business rules; add any additional checks required by the mentor/client.

| Reason code | One-line meaning |
|---|---|
| `MISSING_SERVICE_REQUEST_ID` | The record does not contain the required service-request identifier. |
| `MISSING_SITE_ID` | The record does not contain the required site identifier. |
| `MISSING_SERVICE_TYPE` | The record does not contain a required service-type/category value. |
| `INVALID_CREATED_AT` | The request creation timestamp is missing or cannot be parsed as a valid timestamp. |
| `INVALID_ASSIGNED_AT` | The assignment timestamp is present but cannot be parsed as a valid timestamp. |
| `INVALID_RESOLVED_AT` | The resolution timestamp is present but cannot be parsed as a valid timestamp. |
| `INVALID_DUE_AT` | The SLA due timestamp is present but cannot be parsed as a valid timestamp. |
| `INVALID_TIMESTAMP_ORDER` | Available event timestamps violate the approved chronological order (for example, resolution before creation). |
| `INVALID_PRIORITY` | The priority value is not in the approved set of priority values. |
| `INVALID_STATUS` | The status value is not in the approved set of service-request statuses. |
| `DUPLICATE_SERVICE_REQUEST_ID` | The same service-request identifier occurs more than once where uniqueness is required. |
| `UNKNOWN_SITE_ID` | The site identifier does not match an approved site record or site reference list. |
| `UNKNOWN_SERVICE_TYPE` | The service type does not match the approved service-type reference list. |

**Reason-code handling proposal:** use the exact uppercase code as a stable machine-readable value; store explanatory detail separately in `reason_message`. Do not silently change a code after it has been used in stored rejects or reports. Confirm whether a row with multiple failures should create multiple reject entries or one entry containing multiple codes.

## 4. Data-quality and reconciliation rules

- Preserve the original source payload in the raw table so rejected or transformed records can be traced back to input.
- Retain source filename and source row number where the input format makes them available.
- Record each pipeline run and its read, loaded, and quarantined counts.
- Enforce the reconciliation invariant: `rows_read = rows_loaded + rows_quarantined`.
- Do not calculate SLA compliance until the client/mentor confirms the SLA target, start event, stop event, pause/exclusion rules, and treatment of open requests.
- Confirm date/time timezone handling and whether source timestamps are local time or UTC.

## 5. Decisions required for approval

The mentor/client or project lead should confirm:

1. The actual source files and their complete column names and data types.
2. Whether the proposed business fields (`service_request_id`, `site_id`, service type, status, priority, and timestamps) are present and correctly interpreted.
3. Whether the dimension layer needs additional tables, such as `dim_service_type`, `dim_status`, or a calendar dimension.
4. The official allowed values for status and priority.
5. The exact SLA calculation rules and reporting-date definition.
6. The final row-check reason-code list and whether multiple failures produce multiple reject rows.
7. Primary keys, uniqueness rules, nullability, and any retention requirements.

## 6. Approval record

| Reviewer | Role | Decision | Date | Comments / reference |
|---|---|---|---|---|
| Pending | Mentor / client contact | Pending review | — | Record approval link, email, or written confirmation here. |

**Approval status:** Not yet approved. The team lead should obtain explicit mentor/client approval by Day 7 and update this section with the reviewer, date, decision, and evidence reference.

## 7. Implementation status and source references

This document is a proposed design based on the repository snapshot reviewed for this task. In that snapshot:

- `src/ingest.py` contains an ingestion stub and does not create or insert into DuckDB tables.
- `src/validate.py` contains a validation stub and a row-count reconciliation assertion; it does not define row-level reason codes.
- `sql/` contains only `.gitkeep`; no SQL table definitions are present.
- `tests/test_pipeline.py` tests the reconciliation rule using sample counts.
- `README.md` identifies the project as CivicPulse Phase 1: Data Foundation and Service Analytics for Aravali Estates Facility Services Private Limited.

Consequently, the proposed columns and reason codes must be checked against the actual source data and approved requirements before implementation. Once confirmed, update this document and implement the matching DuckDB DDL and validation logic.
