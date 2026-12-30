import glob
import json
import os
import re
import sys
from datetime import datetime, timezone

import duckdb
import pandas as pd

PII_COLUMNS = {"RESIDENT", "MOBILE"}

OUT_OF_SCOPE_CATEGORIES = {
    "VISITOR PASS",
    "AMENITY BOOKING",
    "AMENITY",
    "CLUBHOUSE BOOKING",
    "GATE PASS",
}

DEFAULT_VALID_SITES = {
    "ARAVALI HEIGHTS",
    "PALM COURT",
    "THE GROVE",
    "ORCHID GARDENS",
    "SILVER OAKS",
    "RIDGE VIEW",
    "EMERALD ENCLAVE",
    "CEDAR CREST",
    "MAPLE RESIDENCY",
    "LAKE VISTA",
    "SUNCITY ARCADE",
    "GREEN MEADOWS",
    "MANESAR HILLS",
    "TULIP TERRACE",
}


def _clean_str(val):
    if val is None or pd.isna(val):
        return None
    s = str(val).strip()
    return s if s and s.lower() != "nan" else None


def _parse_timestamp(val):
    s = _clean_str(val)
    if not s:
        return None
    is_iso = bool(re.match(r"^\d{4}-\d{2}-\d{2}", s))
    ts = pd.to_datetime(s, dayfirst=not is_iso, format="mixed", errors="coerce")
    if pd.isna(ts):
        return "INVALID"
    return ts.to_pydatetime()


def _is_test_record(values):
    for v in values:
        if not v:
            continue
        upper_v = v.upper()
        if upper_v.startswith("TEST") or re.search(r"\bTEST\b", upper_v):
            return True
    return False


def _init_tables(con: duckdb.DuckDBPyConnection):
    con.execute("""
        CREATE TABLE IF NOT EXISTS site_sla_targets (
            site VARCHAR PRIMARY KEY,
            p1_hrs INTEGER,
            p2_hrs INTEGER,
            p3_hrs INTEGER,
            hours_basis VARCHAR,
            p1_rate INTEGER,
            p2_rate INTEGER,
            p3_rate INTEGER,
            monthly_cap_rs INTEGER
        )
    """)

    con.execute("""
        CREATE TABLE IF NOT EXISTS service_requests (
            req_no VARCHAR PRIMARY KEY,
            raised_on TIMESTAMP,
            completed_on TIMESTAMP,
            category VARCHAR,
            site VARCHAR,
            status VARCHAR,
            source VARCHAR,
            flat VARCHAR,
            priority VARCHAR,
            source_file VARCHAR,
            run_id BIGINT,
            ingested_at TIMESTAMP
        )
    """)

    con.execute("""
        CREATE TABLE IF NOT EXISTS rejected_service_records (
            reject_key VARCHAR PRIMARY KEY,
            run_id BIGINT,
            source_file VARCHAR,
            source_row_number BIGINT,
            req_no VARCHAR,
            reason_code VARCHAR,
            reason_message VARCHAR,
            rejected_at TIMESTAMP,
            raw_payload JSON
        )
    """)

    con.execute("""
        CREATE TABLE IF NOT EXISTS pipeline_run_log (
            run_id BIGINT PRIMARY KEY,
            started_at TIMESTAMP,
            finished_at TIMESTAMP,
            run_status VARCHAR,
            source_file VARCHAR,
            rows_read BIGINT,
            rows_loaded BIGINT,
            rows_set_aside BIGINT
        )
    """)


def _load_targets(con: duckdb.DuckDBPyConnection, targets_path: str = "data/raw/AEFS_requests_targets.csv"):
    if not os.path.exists(targets_path):
        return DEFAULT_VALID_SITES

    tdf = pd.read_csv(targets_path)
    tdf.columns = [c.strip().upper() for c in tdf.columns]
    tdf["SITE"] = tdf["SITE"].astype(str).str.strip().str.upper()

    for _, row in tdf.iterrows():
        con.execute(
            """
            INSERT OR REPLACE INTO site_sla_targets
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                row["SITE"],
                int(row["P1_HRS"]),
                int(row["P2_HRS"]),
                int(row["P3_HRS"]),
                str(row["HOURS_BASIS"]).strip().upper(),
                int(row["P1_RATE"]),
                int(row["P2_RATE"]),
                int(row["P3_RATE"]),
                int(row["MONTHLY_CAP_RS"]),
            ],
        )

    return set(tdf["SITE"].tolist())


def run_ingest(file_path: str | None = None, db_path: str = "data/civicpulse.duckdb"):
    if file_path is None:
        monthly_files = sorted(glob.glob("data/raw/AEFS_requests_20*.csv"))
        if not monthly_files:
            raise FileNotFoundError("No monthly CSV files found in data/raw/")
        for fp in monthly_files:
            run_ingest(file_path=fp, db_path=db_path)
        return

    source_file = os.path.basename(file_path)
    started_at = datetime.now(timezone.utc).replace(tzinfo=None)

    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    con = duckdb.connect(db_path)
    _init_tables(con)

    next_run_id = con.execute("SELECT COALESCE(MAX(run_id), 0) + 1 FROM pipeline_run_log").fetchone()[0]
    valid_sites = _load_targets(con)

    # Read raw CSV as string to preserve exact values before validation
    df = pd.read_csv(file_path, dtype=str)
    df.columns = [c.strip().upper() for c in df.columns]

    # PRIVACY RULE: Immediately drop PII columns before any storage or logging
    pii_to_drop = [c for c in df.columns if c in PII_COLUMNS]
    df = df.drop(columns=pii_to_drop)

    rows_read = len(df)
    valid_rows = []
    reject_rows = []
    seen_req_nos = set()
    now_ts = datetime.now(timezone.utc).replace(tzinfo=None)

    for idx, row in df.iterrows():
        row_num = int(idx) + 2  # 1-based CSV line number including header
        row_dict = {k: _clean_str(v) for k, v in row.to_dict().items()}
        safe_payload = json.dumps(row_dict, ensure_ascii=False)

        req_no = row_dict.get("REQ_NO")
        category = row_dict.get("CATEGORY")
        site = row_dict.get("SITE")
        status = row_dict.get("STATUS")
        source = row_dict.get("SOURCE")
        flat = row_dict.get("FLAT")
        priority = row_dict.get("PRIORITY")

        reason_code = None
        reason_msg = None

        if not req_no:
            reason_code = "MISSING_REQ_NO"
            reason_msg = "REQ_NO is missing."
        elif _is_test_record([req_no, category, site, flat, source]):
            reason_code = "TEST_RECORD"
            reason_msg = "Test entry excluded from production requests."
        elif req_no.upper() in seen_req_nos:
            reason_code = "DUPLICATE_REQ_NO"
            reason_msg = f"Duplicate REQ_NO '{req_no}' within {source_file}."
        elif not site:
            reason_code = "MISSING_SITE_ID"
            reason_msg = "SITE is missing."
        elif site.upper() not in valid_sites:
            reason_code = "UNKNOWN_SITE_ID"
            reason_msg = f"Unknown site '{site}'."
        elif not category:
            reason_code = "MISSING_CATEGORY"
            reason_msg = "CATEGORY is missing."
        elif category.upper() in OUT_OF_SCOPE_CATEGORIES:
            reason_code = "OUT_OF_SCOPE_CATEGORY"
            reason_msg = f"Out-of-scope category '{category}'."
        else:
            raised_dt = _parse_timestamp(row_dict.get("RAISED_ON"))
            completed_dt = _parse_timestamp(row_dict.get("COMPLETED_ON"))

            if raised_dt is None or raised_dt == "INVALID":
                reason_code = "INVALID_RAISED_ON"
                reason_msg = f"Invalid RAISED_ON timestamp: {row_dict.get('RAISED_ON')}"
            elif completed_dt == "INVALID":
                reason_code = "INVALID_COMPLETED_ON"
                reason_msg = f"Invalid COMPLETED_ON timestamp: {row_dict.get('COMPLETED_ON')}"
            elif completed_dt is not None and completed_dt < raised_dt:
                reason_code = "INVALID_TIMESTAMP_ORDER"
                reason_msg = "COMPLETED_ON is earlier than RAISED_ON."

        if reason_code:
            reject_rows.append(
                (
                    f"{source_file}:{row_num}",
                    next_run_id,
                    source_file,
                    row_num,
                    req_no,
                    reason_code,
                    reason_msg,
                    now_ts,
                    safe_payload,
                )
            )
        else:
            seen_req_nos.add(req_no.upper())
            norm_priority = "P1" if priority and priority.upper() == "URGENT" else (priority.upper() if priority else None)
            valid_rows.append(
                (
                    req_no.upper(),
                    raised_dt,
                    completed_dt,
                    category.strip().upper(),
                    site.strip().upper(),
                    status.strip().upper() if status else "OPEN",
                    source.strip().upper() if source else None,
                    flat,
                    norm_priority,
                    source_file,
                    next_run_id,
                    now_ts,
                )
            )

    rows_loaded = len(valid_rows)
    rows_set_aside = len(reject_rows)
    assert rows_read == rows_loaded + rows_set_aside, (
        f"Reconciliation mismatch: {rows_read} != {rows_loaded} + {rows_set_aside}"
    )

    finished_at = datetime.now(timezone.utc).replace(tzinfo=None)

    con.execute("BEGIN TRANSACTION")
    try:
        if valid_rows:
            valid_df = pd.DataFrame(valid_rows, columns=[f"c{i}" for i in range(12)])
            con.register("_valid_df", valid_df)
            try:
                con.execute("INSERT OR REPLACE INTO service_requests SELECT * FROM _valid_df")
            finally:
                con.unregister("_valid_df")

        con.execute("DELETE FROM rejected_service_records WHERE source_file = ?", [source_file])
        if reject_rows:
            reject_df = pd.DataFrame(reject_rows, columns=[f"c{i}" for i in range(9)])
            con.register("_reject_df", reject_df)
            try:
                con.execute("INSERT OR REPLACE INTO rejected_service_records SELECT * FROM _reject_df")
            finally:
                con.unregister("_reject_df")

        con.execute("DELETE FROM pipeline_run_log WHERE source_file = ?", [source_file])
        con.execute(
            """
            INSERT INTO pipeline_run_log
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                next_run_id,
                started_at,
                finished_at,
                "SUCCESS",
                source_file,
                rows_read,
                rows_loaded,
                rows_set_aside,
            ],
        )
        con.execute("COMMIT")
    except Exception:
        try:
            con.execute("ROLLBACK")
        except Exception:
            pass
        raise

    print(f"[INGEST] File: {source_file}", flush=True)
    print(f"[INGEST] PII columns dropped: {pii_to_drop}", flush=True)
    print(f"[INGEST] rows_read={rows_read} | rows_loaded={rows_loaded} | rows_set_aside={rows_set_aside}", flush=True)
    print("[INGEST] Run log entry:", flush=True)
    print(con.execute("SELECT * FROM pipeline_run_log WHERE run_id = ?", [next_run_id]).fetchdf().to_string(index=False), flush=True)

    con.close()


if __name__ == "__main__":
    arg_file = sys.argv[1] if len(sys.argv) > 1 else None
    run_ingest(file_path=arg_file)