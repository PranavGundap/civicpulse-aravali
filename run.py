import subprocess
import sys

COMMANDS = {
    "ingest": [sys.executable, "-m", "src.ingest"],
    "validate": [sys.executable, "-m", "src.validate"],
    "dashboard": ["streamlit", "run", "src/app.py"],
    "test": ["pytest"],
}

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python run.py [ingest | validate | pipeline | dashboard | test]")
        sys.exit(1)

    cmd = sys.argv[1]
    if cmd == "pipeline":
        subprocess.run(COMMANDS["ingest"], check=True)
        subprocess.run(COMMANDS["validate"], check=True)
    elif cmd in COMMANDS:
        subprocess.run(COMMANDS[cmd], check=True)
    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)