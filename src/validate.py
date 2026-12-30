import json
from pathlib import Path
import duckdb

DB_PATH = Path("data/civicpulse.duckdb")
PII_COLUMNS = {"RESIDENT", "MOBILE"}
REQUIRED_TABLES = (
    "service_requests",
    "rejected_service_records",
    "pipeline_run_log",
    "site_sla_targets",
)


def run_validate(db_path: Path = DB_PATH) -> None:
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB file not found: {db_path}")

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        existing_tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        missing = [t for t in REQUIRED_TABLES if t not in existing_tables]
        if missing:
            raise RuntimeError(f"Missing required DuckDB tables: {missing}")

        # 1. Privacy check: no PII columns in service_requests or keys in raw_payload
        sr_cols = {
            r[0].upper()
            for r in con.execute("DESCRIBE service_requests").fetchall()
        }
        leaked_cols = sorted(sr_cols & PII_COLUMNS)
        assert not leaked_cols, f"PII columns found in service_requests: {leaked_cols}"

        payload_rows = con.execute(
            "SELECT reject_key, raw_payload FROM rejected_service_records WHERE raw_payload IS NOT NULL"
        ).fetchall()
        for reject_key, raw_payload in payload_rows:
            payload = raw_payload if isinstance(raw_payload, dict) else json.loads(raw_payload)
            leaked_keys = sorted({k.upper() for k in payload.keys()} & PII_COLUMNS)
            assert not leaked_keys, (
                f"PII keys {leaked_keys} found in rejected_service_records ({reject_key})"
            )

        # 2. Run-log reconciliation
        run_count, rows_read, rows_loaded, rows_set_aside = con.execute(
            """
            SELECT
                COUNT(*),
                COALESCE(SUM(rows_read), 0),
                COALESCE(SUM(rows_loaded), 0),
                COALESCE(SUM(rows_set_aside), 0)
            FROM pipeline_run_log
            """
        ).fetchone()
        assert run_count > 0, "pipeline_run_log is empty!"

        bad_runs = con.execute(
            """
            SELECT source_file, rows_read, rows_loaded, rows_set_aside
            FROM pipeline_run_log
            WHERE rows_read != rows_loaded + rows_set_aside
            """
        ).fetchall()
        assert not bad_runs, f"Per-file reconciliation mismatch: {bad_runs}"

        sr_count = con.execute("SELECT COUNT(*) FROM service_requests").fetchone()[0]
        rej_count = con.execute("SELECT COUNT(*) FROM rejected_service_records").fetchone()[0]

        assert rows_read == rows_loaded + rows_set_aside, (
            f"Run-log sum mismatch: {rows_read} != {rows_loaded} + {rows_set_aside}"
        )
        assert sr_count == rows_loaded, (
            f"service_requests count ({sr_count}) != run-log rows_loaded ({rows_loaded})"
        )
        assert rej_count == rows_set_aside, (
            f"rejected_service_records count ({rej_count}) != run-log rows_set_aside ({rows_set_aside})"
        )

        # 3. Core data-quality checks
        bad_required = con.execute(
            """
            SELECT COUNT(*)
            FROM service_requests
            WHERE req_no IS NULL OR raised_on IS NULL OR category IS NULL OR site IS NULL
            """
        ).fetchone()[0]
        assert bad_required == 0, f"Found {bad_required} rows with NULL required fields."

        bad_order = con.execute(
            """
            SELECT COUNT(*)
            FROM service_requests
            WHERE completed_on IS NOT NULL AND completed_on < raised_on
            """
        ).fetchone()[0]
        assert bad_order == 0, f"Found {bad_order} rows with completed_on < raised_on."

        sla_count = con.execute("SELECT COUNT(*) FROM site_sla_targets").fetchone()[0]
        if sla_count == 0:
            print("[VALIDATE] WARN: site_sla_targets is empty (check data/raw/AEFS_requests_targets.csv).")
        else:
            unmatched_sites = con.execute(
                """
                SELECT DISTINCT sr.site
                FROM service_requests sr
                LEFT JOIN site_sla_targets t ON sr.site = t.site
                WHERE t.site IS NULL
                """
            ).fetchall()
            assert not unmatched_sites, f"Sites missing from site_sla_targets: {unmatched_sites}"

        print(
            f"[VALIDATE] Passed: files={run_count} | in={rows_read} | "
            f"loaded={sr_count} | rejected={rej_count} | sla_sites={sla_count} | PII=0"
        )
    finally:
        con.close()


if __name__ == "__main__":
    run_validate()
