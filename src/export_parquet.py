from pathlib import Path
import duckdb

DB_PATH = Path("data/civicpulse.duckdb")
OUT_DIR = Path("data/processed")


def export_parquets(db_path: Path = DB_PATH, out_dir: Path = OUT_DIR) -> None:
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB file not found: {db_path}")

    out_dir.mkdir(parents=True, exist_ok=True)
    clean_out = (out_dir / "service_requests_clean.parquet").resolve().as_posix().replace("'", "''")
    run_out = (out_dir / "pipeline_summary.parquet").resolve().as_posix().replace("'", "''")
    rej_out = (out_dir / "reject_summary.parquet").resolve().as_posix().replace("'", "''")

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        # Strictly exclude PII & identifiers (no RESIDENT, MOBILE, FLAT, REQ_NO)
        con.execute(f"""
            COPY (
                SELECT
                    CAST(sr.raised_on AS DATE) AS request_date,
                    strftime(sr.raised_on, '%Y-%m') AS year_month,
                    CASE
                        WHEN sr.category IN (
                            'ELECTRICAL',
                            'ELECTRICAL - NO POWER IN FLAT',
                            'MCB TRIPPING',
                            'POWER FAILURE'
                        ) THEN 'ELECTRICAL'
                        WHEN sr.category IN (
                            'LIFT',
                            'LIFT NOT WORKING',
                            'LIFT STUCK'
                        ) THEN 'LIFT'
                        WHEN sr.category IN (
                            'PLUMBING',
                            'PLUMBING - LEAKAGE',
                            'TAP LEAK'
                        ) THEN 'PLUMBING'
                        ELSE sr.category
                    END AS category_group,
                    sr.category AS raw_category,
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
                FROM service_requests sr
                LEFT JOIN site_sla_targets t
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

        # Quick sanity check directly from the exported Parquet files
        clean_cnt = con.execute(f"SELECT COUNT(*) FROM read_parquet('{clean_out}')").fetchone()[0]
        run_totals = con.execute(f"""
            SELECT COUNT(*), SUM(rows_read), SUM(rows_loaded), SUM(rows_set_aside)
            FROM read_parquet('{run_out}')
        """).fetchone()
        rej_total = con.execute(f"SELECT SUM(row_count) FROM read_parquet('{rej_out}')").fetchone()[0]
        cols = [r[0] for r in con.execute(f"DESCRIBE SELECT * FROM read_parquet('{clean_out}')").fetchall()]

        print(f"[EXPORT] service_requests_clean.parquet: {clean_cnt} rows")
        print(f"[EXPORT] columns: {cols}")
        print(f"[EXPORT] pipeline_summary.parquet: {run_totals[0]} files | read={run_totals[1]} | loaded={run_totals[2]} | set_aside={run_totals[3]}")
        print(f"[EXPORT] reject_summary.parquet total: {rej_total}")
    finally:
        con.close()


if __name__ == "__main__":
    export_parquets()
