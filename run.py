import subprocess
import sys
from pathlib import Path
import duckdb


BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "civicpulse.duckdb"
SQL_DIR = BASE_DIR / "sql"

COMMANDS = {
    "ingest": [sys.executable, "-m", "src.ingest"],
    "validate": [sys.executable, "-m", "src.validate"],
    "export": [sys.executable, "-m", "src.export_parquet"],
    "dashboard": ["streamlit", "run", "src/app.py"],
    "test": [sys.executable, "-m", "pytest"],
}


def build_tables():
    con = duckdb.connect(str(DB_PATH))

    try:
        sql_files = [
            "dim_category.sql",
            "dim_site.sql",
            "fact_service_requests.sql",
            "daily_service_requests.sql",
        ]

        for filename in sql_files:
            sql_path = SQL_DIR / filename
            sql_code = sql_path.read_text(encoding="utf-8")
            con.execute(sql_code)
            print(f"[SQL] Successfully created: {filename}")

    finally:
        con.close()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python run.py [ingest | validate | export | pipeline | dashboard | test]")
        sys.exit(1)

    cmd = sys.argv[1]

    if cmd == "pipeline":
        subprocess.run(COMMANDS["ingest"], check=True)
        subprocess.run(COMMANDS["validate"], check=True)
        build_tables()
        subprocess.run(COMMANDS["export"], check=True)

    elif cmd in COMMANDS:
        subprocess.run(COMMANDS[cmd], check=True)

    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)