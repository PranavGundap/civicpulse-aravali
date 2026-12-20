
import glob
import duckdb
from src.ingest import run_ingest


def get_counts(db_path):
    con = duckdb.connect(db_path, read_only=True)

    tables = [
        "site_sla_targets",
        "service_requests",
        "rejected_service_records",
    ]

    counts = {
        table: con.execute(
            f"SELECT COUNT(*) FROM {table}"
        ).fetchone()[0]
        for table in tables
    }

    con.close()
    return counts


def get_run_stats(db_path):
    con = duckdb.connect(db_path, read_only=True)

    stats = con.execute("""
        SELECT rows_read, rows_loaded, rows_set_aside
        FROM pipeline_run_log
        ORDER BY run_id DESC
        LIMIT 1
    """).fetchone()

    con.close()
    return stats


def test_repeat_load(tmp_path):
    files = sorted(glob.glob("data/raw/AEFS_requests_20*.csv"))
    assert files, "No monthly CSV file found"

    monthly_file = files[0]
    db_path = str(tmp_path / "test.duckdb")

    # First load
    run_ingest(monthly_file, db_path)
    first_counts = get_counts(db_path)
    first_stats = get_run_stats(db_path)

    # Second load
    run_ingest(monthly_file, db_path)
    second_counts = get_counts(db_path)
    second_stats = get_run_stats(db_path)

    print("First load:", first_stats)
    print("Second load:", second_stats)
    print("First table counts:", first_counts)
    print("Second table counts:", second_counts)

    assert first_counts == second_counts
    assert first_stats == second_stats
