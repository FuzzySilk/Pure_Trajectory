"""Open an existing instance or start a hidden local server, with a readiness check."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:8741"


def ready():
    try:
        with urllib.request.urlopen(URL + "/api/health", timeout=1) as response:
            return json.load(response).get("application") == "pure-trajectory"
    except Exception:
        return False


def main():
    if ready():
        webbrowser.open(URL)
        return
    try:
        import fastapi, uvicorn, pydantic, httpx  # noqa: F401
    except ImportError:
        print("Install dependencies first: python -m pip install -r requirements.txt")
        input("Press Enter to close.")
        raise SystemExit(1)
    data = ROOT / "data"
    data.mkdir(exist_ok=True)
    with (data / "server.log").open("a", encoding="utf-8") as log:
        options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        child = subprocess.Popen([sys.executable, str(ROOT / "run.py")], cwd=str(ROOT), stdout=log, stderr=log, **options)
    for _ in range(50):
        if ready():
            webbrowser.open(URL)
            return
        if child.poll() is not None:
            break
        time.sleep(0.2)
    print("The server did not become ready. Inspect data/server.log. Another app may be using port 8741.")
    input("Press Enter to close.")
    raise SystemExit(1)


if __name__ == "__main__":
    main()
