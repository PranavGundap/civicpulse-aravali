\# CivicPulse – Privacy and Rebuild Verification Note



\*\*Project:\*\* CivicPulse – Aravali Estates Facility Services  

\*\*Verification Date:\*\* 27 December 2026



\## 1. Personal Data Audit



\- The ingestion script defines `RESIDENT` and `MOBILE` as PII columns.

\- The validation script checks that these columns are not present in service data.

\- No matching PII column references were found in SQL files or `src/app.py`.

\- The analysis notebook contains privacy-related checks and references to these column names.



\## 2. Database Rebuild Verification



\- Created a backup of the existing database.

\- Removed the original database.

\- Executed `python run.py pipeline`.

\- Fresh database was successfully created.

\- All four SQL files executed successfully.

\- Database validation completed with PASS.



\### Verified Results



| Metric | Result |

|---|---:|

| Accepted requests | 24,021 |

| Rejected records retained | 9,493 |

| Pipeline run-log entries | 12 |

| Fact records | 24,021 |

| Daily aggregate records | 18,137 |



\## 3. Observation



The `site\_sla\_targets` table is currently empty. SLA and penalty calculations require approved contract targets.



\## 4. Conclusion



The fresh database rebuild test passed successfully using the pipeline command.



The code includes PII-removal and validation controls. A final manual review of generated report contents is still required before confirming that no personal data appears outside raw files.

