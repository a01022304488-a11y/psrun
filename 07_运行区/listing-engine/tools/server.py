"""start/stop/status/serve for this checkout's localhost service."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import urlopen
import webbrowser

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "web"))
import config
from material_access import required_material_drives, visible_drives

URL = f"http://{config.HOST}:{config.PORT}"
RECORD = config.RUNTIME_DIR / "server.json"


def identity():
    try:
        with urlopen(URL + "/api/workspace", timeout=2) as response:
            data = json.load(response)
        if Path(data["root"]).resolve() != ROOT:
            raise RuntimeError("Port belongs to a different checkout")
        return data
    except (OSError, ValueError, KeyError):
        return None


def start(open_browser=False):
    current = identity()
    if current:
        # A server launched by an agent sandbox can be reachable on localhost
        # while missing the desktop user's mapped drives. Do not keep reusing it.
        restored = (set(visible_drives()) & required_material_drives()) - set(current.get("visible_drives", []))
        if restored:
            print("Restarting this checkout's server to restore drive access: " + ", ".join(sorted(restored)))
            stop()
            for _ in range(50):
                if identity() is None:
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("Previous server has not stopped")
            current = None
    if current:
        print(f"Already running: {URL}")
    else:
        log_file = config.RUNTIME_DIR / "server.log"
        with log_file.open("ab") as log:
            child = subprocess.Popen(
                [sys.executable, str(Path(__file__).resolve()), "serve"], cwd=str(ROOT),
                stdin=subprocess.DEVNULL, stdout=log, stderr=log, close_fds=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        for _ in range(60):
            current = identity()
            if current:
                break
            if child.poll() is not None:
                raise RuntimeError(f"Server exited; see {log_file}")
            time.sleep(0.25)
        else:
            raise RuntimeError(f"Server did not become ready; see {log_file}")
        RECORD.write_text(json.dumps({"pid": current["pid"], "root": str(ROOT), "url": URL}), encoding="utf-8")
        print(f"Started: {URL}")
    if open_browser:
        webbrowser.open(URL)


def stop():
    current = identity()
    if not current:
        print("This checkout's server is not running.")
        return
    if not RECORD.is_file():
        raise RuntimeError("Missing local server record; refusing to stop another process")
    record = json.loads(RECORD.read_text(encoding="utf-8"))
    if record.get("pid") != current["pid"] or Path(record["root"]).resolve() != ROOT:
        raise RuntimeError("Server identity changed; refusing to stop another process")
    import signal
    os.kill(current["pid"], signal.SIGTERM)
    RECORD.unlink(missing_ok=True)
    print("Stopped this checkout's web server.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("start", "stop", "status", "serve"))
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    if args.action == "serve":
        import uvicorn
        uvicorn.run("bridge_app:app", host=config.HOST, port=config.PORT, workers=1)
    elif args.action == "start":
        start(args.open)
    elif args.action == "stop":
        stop()
    else:
        data = identity()
        print(json.dumps({"running": bool(data), "url": URL, "root": str(ROOT)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
