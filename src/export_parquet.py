from pathlib import Path
import duckdb

DB_PATH = Path("data/civicpulse.duckdb")
OUT_DIR = Path("data/processed")
REQUIRED_TABLES = (
    "fact_service_requests",
    "dim_site",
    "dim_category",
    "daily_service_requests",
    "pipeline_run_log",
    "rejected_service_records",
)


def export_parquets(db_path: Path = DB_PATH, out_dir: Path = OUT_DIR) -> None:
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB file not found: {db_path}")

    out_dir.mkdir(parents=True, exist_ok=True)
    clean_out = (out_dir / "service_requests_clean.parquet").resolve().as_posix().replace("'", "''")
    run_out = (out_dir / "pipeline_summary.parquet").resolve().as_posix().replace("'", "''")
    rej_out = (out_dir / "reject_summary.parquet").resolve().as_posix().replace("'", "''")

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        existing_tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
        missing = [t for t in REQUIRED_TABLES if t not in existing_tables]
        if missing:
            raise RuntimeError(
                f"Missing required DuckDB tables: {missing}. Run build_tables() from run.py first."
            )

        # Read from SQL mart tables; strictly exclude PII & identifiers (no RESIDENT, MOBILE, FLAT, REQ_NO)
        con.execute(f"""
            COPY (
                SELECT
                    CAST(sr.raised_on AS DATE) AS request_date,
                    strftime(sr.raised_on, '%Y-%m') AS year_month,
                    CASE
                        WHEN COALESCE(dc.category, sr.category) IN (
                            'ELECTRICAL',
                            'ELECTRICAL - NO POWER IN FLAT',
                            'MCB TRIPPING',
                            'POWER FAILURE'
                        ) THEN 'ELECTRICAL'
                        WHEN COALESCE(dc.category, sr.category) IN (
                            'LIFT',
                            'LIFT NOT WORKING',
                            'LIFT STUCK'
                        ) THEN 'LIFT'
                        WHEN COALESCE(dc.category, sr.category) IN (
                            'PLUMBING',
                            'PLUMBING - LEAKAGE',
                            'TAP LEAK'
                        ) THEN 'PLUMBING'
                        ELSE COALESCE(dc.category, sr.category)
                    END AS category_group,
                    COALESCE(dc.category, sr.category) AS raw_category,
                    sr.site,
                    sr.status,
                    COALESCE(sr.source, 'UNKNOWN') AS source,
                    COALESCE(sr.priority, 'UNSPECIFIED') AS priority,
                    (sr.completed_on IS NOT NULL) AS is_completed,
                    CASE
                        WHEN sr.completed_on IS NOT NULL
                        THEN ROUND((epoch(sr.completed_on) - epoch(sr.raised_on)) / 3600.0, 2)
                        ELSE NULL
                    END AS resolution_hrs,
                    COALESCE(t.hours_basis, 'UNSPECIFIED') AS hours_basis
                FROM fact_service_requests sr
                LEFT JOIN dim_category dc
                    ON sr.category = dc.category
                LEFT JOIN dim_site t
                    ON sr.site = t.site
            ) TO '{clean_out}' (FORMAT parquet)
        """)

        con.execute(f"""
            COPY (
                SELECT
                    source_file,
                    rows_read,
                    rows_loaded,
                    rows_set_aside
                FROM pipeline_run_log
                ORDER BY run_id
            ) TO '{run_out}' (FORMAT parquet)
        """)

        con.execute(f"""
            COPY (
                SELECT
                    reason_code,
                    COUNT(*) AS row_count
                FROM rejected_service_records
                GROUP BY reason_code
                ORDER BY row_count DESC
            ) TO '{rej_out}' (FORMAT parquet)
        """)

        # Reconcile exported Parquet directly against daily_service_requests
        clean_stats = tuple(int(x or 0) for x in con.execute(f"""
            SELECT
                COUNT(*),
                COUNT(*) FILTER (WHERE is_completed),
                COUNT(*) FILTER (WHERE NOT is_completed)
            FROM read_parquet('{clean_out}')
        """).fetchone())
        daily_stats = tuple(int(x or 0) for x in con.execute("""
            SELECT
                SUM(total_requests),
                SUM(closed_requests),
                SUM(open_requests)
            FROM daily_service_requests
        """).fetchone())

        if clean_stats != daily_stats:
            raise RuntimeError(
                f"Reconciliation mismatch: parquet={clean_stats} vs daily_service_requests={daily_stats}"
            )

        run_totals = con.execute(f"""
            SELECT COUNT(*), SUM(rows_read), SUM(rows_loaded), SUM(rows_set_aside)
            FROM read_parquet('{run_out}')
        """).fetchone()
        rej_total = con.execute(f"SELECT SUM(row_count) FROM read_parquet('{rej_out}')").fetchone()[0]
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{clean_out}')").fetchall()]

        print(f"[EXPORT] service_requests_clean.parquet: {clean_stats[0]} rows (closed={clean_stats[1]}, open={clean_stats[2]})")
        print(f"[EXPORT] Reconciled with daily_service_requests: {daily_stats}")
        print(f"[EXPORT] columns: {cols}")
        print(f"[EXPORT] pipeline_summary.parquet: {run_totals[0]} files | read={run_totals[1]} | loaded={run_totals[2]} | set_aside={run_totals[3]}")
        print(f"[EXPORT] reject_summary.parquet total: {rej_total}")
    finally:
        con.close()


if __name__ == "__main__":
    export_parquets()
