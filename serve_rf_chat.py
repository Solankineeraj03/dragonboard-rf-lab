"""Serve the RF chat and forward numeric queries to the local DragonBoard."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import shlex
import subprocess


WEB_ROOT = Path(__file__).resolve().with_name("docs")
PA_FALLBACK = Path(__file__).resolve().with_name("pa_search_fallback.py")
NUMERIC_FIELDS = ("frequency", "inputPower", "supply", "minOutput")
DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")
MISSING_POINT = "No converged sweep rows at this operating point."


class ChatHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, board, board_script, falcomm_root, **kwargs):
        self.board = board
        self.board_script = board_script
        self.falcomm_root = falcomm_root
        super().__init__(*args, directory=str(WEB_ROOT), **kwargs)

    def send_json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def query_board(self, values, explain):
        args = ["sh", self.board_script, *values]
        if explain:
            args.append("--explain")
        remote = " ".join(shlex.quote(arg) for arg in args)
        result = subprocess.run(
            ["adb", "-s", self.board, "shell", remote],
            capture_output=True,
            text=True,
            timeout=70,
            check=False,
        )
        reply = result.stdout.strip()
        if result.returncode not in (0, 1) or not reply.startswith("Dataset:"):
            raise RuntimeError("The DragonBoard or its load-pull database is unavailable.")
        return reply

    def fill_missing_point(self, values):
        result = subprocess.run(
            [
                self.falcomm_root / ".venv/bin/python", "-B", PA_FALLBACK,
                "--falcomm-root", self.falcomm_root, "--board", self.board,
                "--board-script", self.board_script, "--", *values,
            ],
            env={**os.environ, "PYTHONPATH": str(self.falcomm_root)},
            capture_output=True,
            text=True,
            timeout=150,
            check=False,
        )
        if result.returncode:
            lines = result.stderr.strip().splitlines()
            raise ValueError(lines[-1] if lines else "The Mac search could not complete.")
        return json.loads(result.stdout)

    def do_POST(self):
        if self.path != "/api/query":
            return self.send_json(404, {"error": "Unknown endpoint."})
        host = f"127.0.0.1:{self.server.server_port}"
        origin = self.headers.get("Origin")
        if self.headers.get("Host") != host or (origin and origin != f"http://{host}"):
            return self.send_json(403, {"error": "Use the local RF chat address."})
        if self.headers.get_content_type() != "application/json":
            return self.send_json(415, {"error": "Send a JSON query."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 2048:
                raise ValueError
            payload = json.loads(self.rfile.read(length))
            values = [payload[field] for field in NUMERIC_FIELDS]
            if any(not isinstance(v, str) or len(v) > 24 or not DECIMAL.fullmatch(v) for v in values):
                raise ValueError
            explain = payload.get("explain", False)
            if not isinstance(explain, bool):
                raise ValueError
        except (KeyError, TypeError, ValueError):
            return self.send_json(400, {"error": "Enter four decimal values for the PA operating point and output requirement."})

        try:
            reply = self.query_board(values, explain)
            if self.falcomm_root and MISSING_POINT in reply:
                search = self.fill_missing_point(values)
                reply = self.query_board(values, explain)
                reply = (
                    f"Fresh search on the Mac: {search['method']}. "
                    f"{search['converged']} of {search['tested']} loads converged.\n\n{reply}"
                )
        except FileNotFoundError:
            return self.send_json(503, {"error": "The local ADB or Falcomm Python executable is unavailable."})
        except subprocess.TimeoutExpired:
            return self.send_json(504, {"error": "The board lookup or Mac simulation timed out."})
        except RuntimeError as error:
            return self.send_json(503, {"error": str(error)})
        except ValueError as error:
            return self.send_json(422, {"error": str(error)})
        return self.send_json(200, {"answer": reply})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--board", required=True, help="ADB device serial, such as BOARD_IP:5555")
    parser.add_argument("--board-script", default="/data/local/tmp/rf-lab-smoke-0MgKfr/pa_load_pull.sh")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--falcomm-root", type=Path, help="Enable Mac simulation for missing operating points")
    args = parser.parse_args()
    falcomm_root = args.falcomm_root.expanduser().resolve() if args.falcomm_root else None
    if falcomm_root and not (falcomm_root / ".venv/bin/python").is_file():
        parser.error("The Falcomm checkout must have its Python environment in .venv.")
    handler = partial(ChatHandler, board=args.board, board_script=args.board_script, falcomm_root=falcomm_root)
    with HTTPServer(("127.0.0.1", args.port), handler) as server:
        print(f"RF lab chat at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
