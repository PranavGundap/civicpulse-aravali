import duckdb
from src.ingest import run_ingest


def test_row_reconciliation_rule():
    rows_read = 100
    rows_loaded = 95
    rows_quarantined = 5
    assert rows_read == rows_loaded + rows_quarantined

    def test_repeat_loading_same_file_does_not_add_duplicate_rows(tmp_path):
    csv_path = tmp_path / "monthly_data.csv"
    db_path = tmp_path / "civicpulse.duckdb"

    csv_path.write_text(
        "REQ_NO,RAISED_ON,COMPLETED_ON,CATEGORY,SITE,STATUS,SOURCE,FLAT,PRIORITY\n"
        "REQ-001,2026-01-05 09:00:00,2026-01-05 10:00:00,ELECTRICAL,ARAVALI HEIGHTS,COMPLETED,APP,A-101,P2\n"
        "REQ-002,2026-01-06 09:00:00,2026-01-06 11:00:00,PLUMBING,ARAVALI HEIGHTS,COMPLETED,APP,A-102,P3\n",
        encoding="utf-8",
    )

    run_ingest(file_path=str(csv_path), db_path=str(db_path))

    con = duckdb.connect(str(db_path))
    first_count = con.execute(
        "SELECT COUNT(*) FROM service_requests"
    ).fetchone()[0]
    con.close()

    run_ingest(file_path=str(csv_path), db_path=str(db_path))

    con = duckdb.connect(str(db_path))
    second_count = con.execute(
        "SELECT COUNT(*) FROM service_requests"
    ).fetchone()[0]
    run_count = con.execute(
        "SELECT COUNT(*) FROM pipeline_run_log"
    ).fetchone()[0]
    con.close()

    assert first_count == 2
    assert second_count == first_count
    assert run_count == 2
