"""Start a built package in simulator mode and check that it really works.

    python packaging/smoke_test.py [--drivers] COMMAND [ARGS...]

Checks the version, the pages, and that measurements are being recorded.
--drivers also checks that the bundled SDR drivers load.
"""
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = 18080
URL = f"http://127.0.0.1:{PORT}"


def get(path):
    with urllib.request.urlopen(URL + path, timeout=5) as r:
        return r.read()


def main():
    cmd = sys.argv[1:]
    drivers = cmd[:1] == ["--drivers"]
    if drivers:
        cmd = cmd[1:]
    cmd[0] = os.path.abspath(cmd[0]) if os.path.exists(cmd[0]) else cmd[0]
    with open(os.path.join(ROOT, "rfi_heatmap", "__init__.py")) as fh:
        want = re.search(r'"(.+?)"', fh.read()).group(1)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
        env = dict(os.environ, HOME=home, USERPROFILE=home)

        def text(*args):
            r = subprocess.run(cmd + list(args), env=env, cwd=home, capture_output=True, text=True, timeout=120)
            assert r.returncode == 0, r.stdout + r.stderr
            return r.stdout
        out = text("--version")
        assert out.split()[-1] == want, f"version is {out!r}, expected {want}"
        if drivers:
            out = text("--list")
            print(out)
            line = next(ln for ln in out.splitlines() if ln.startswith("SDR drivers:"))
            for d in ("rtlsdr", "airspy", "airspyhf", "hackrf"):
                assert d in re.split(r"[ ,]+", line), f"driver {d} missing: {line}"
            assert "HackRF tools: OK" in out, "hackrf tools missing or not working"
        p = subprocess.Popen(cmd + ["--sim", "--port", str(PORT)], env=env, cwd=home,
                             start_new_session=os.name != "nt")
        try:
            end = time.time() + 90
            points = []
            while time.time() < end and not points:
                assert p.poll() is None, f"app exited with {p.returncode}"
                time.sleep(1)
                try:
                    points = json.loads(get("/api/points"))["points"]
                except OSError:
                    pass
            assert points, "no measurements recorded within 90 s"
            assert b"<html" in get("/").lower() and b"<html" in get("/spot").lower()
            assert len(get("/static/vendor/leaflet.js")) > 100_000
            if os.name == "nt":     # on Linux this would close real kiosk browser windows
                req = urllib.request.Request(URL + "/api/exit-ui", method="POST")
                assert urllib.request.urlopen(req, timeout=10).status == 200
        finally:
            # Windows/AppImage start child processes: end the whole tree
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
            else:
                os.killpg(p.pid, signal.SIGTERM)
            p.wait(20)
    print(f"SMOKE TEST OK: rfi-heatmap {want}, {len(points)} measurement(s)")


if __name__ == "__main__":
    main()
