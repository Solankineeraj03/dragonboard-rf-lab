"""Serve the RF chat and forward numeric queries to the local DragonBoard."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import shlex
import subprocess


WEB_ROOT = Path(__file__).resolve().with_name("docs")
NUMERIC_FIELDS = ("frequency", "inputPower", "supply", "minOutput")
DECIMAL = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")


class ChatHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, board, board_script, **kwargs):
        self.board = board
        self.board_script = board_script
        super().__init__(*args, directory=str(WEB_ROOT), **kwargs)

    def send_json(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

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

        args = ["sh", self.board_script, *values]
        if explain:
            args.append("--explain")
        remote = " ".join(shlex.quote(arg) for arg in args)
        try:
            result = subprocess.run(
                ["adb", "-s", self.board, "shell", remote],
                capture_output=True,
                text=True,
                timeout=70,
                check=False,
            )
        except FileNotFoundError:
            return self.send_json(503, {"error": "ADB is unavailable. Start the server with ADB on your PATH."})
        except subprocess.TimeoutExpired:
            return self.send_json(504, {"error": "The DragonBoard did not reply in time."})

        reply = result.stdout.strip()
        if result.returncode not in (0, 1) or not reply.startswith("Dataset:"):
            return self.send_json(503, {"error": "The DragonBoard or its load-pull database is unavailable."})
        return self.send_json(200, {"answer": reply})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--board", required=True, help="ADB device serial, such as BOARD_IP:5555")
    parser.add_argument("--board-script", default="/data/local/tmp/rf-lab-smoke-0MgKfr/pa_load_pull.sh")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    handler = partial(ChatHandler, board=args.board, board_script=args.board_script)
    with HTTPServer(("127.0.0.1", args.port), handler) as server:
        print(f"RF lab chat at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
