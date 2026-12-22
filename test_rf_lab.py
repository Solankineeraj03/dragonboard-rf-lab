import json
import os
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


CLI = Path(__file__).with_name("rf_lab.py")
HARD_QUESTION = "How would I distinguish matching network parasitics from a moving fixture?"


class ChatHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((self.path, self.headers.get("Authorization"), payload))
        answer = self.server.answers.get(payload["model"], "MOCK: repeat the calibrated sweep.")
        if answer is None:
            self.send_error(503)
            return
        reply = {"choices": [{"message": {"content": answer}}]}
        body = json.dumps(reply).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


class CLITest(unittest.TestCase):
    def run_cli(self, *args, **config):
        env = {key: value for key, value in os.environ.items() if not key.startswith("RF_LAB_")}
        env.update(config)
        return subprocess.run(
            [sys.executable, str(CLI), *args], env=env, capture_output=True, text=True, timeout=10
        )

    def test_s11_natural_question(self):
        result = self.run_cli("An S11 reading is −10 dB. What percentage of incident power is reflected?")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Reflected incident power: 10%", result.stdout)
        self.assertIn("Return loss: 10 dB", result.stdout)
        self.assertIn("VSWR: 1.92495:1", result.stdout)
        self.assertIn("route=calculation", result.stderr)

    def test_explicit_and_reverse_measurements(self):
        for args, reflected in [
            (("--s11-db", "-3"), "50.1187%"),
            (("--return-loss-db", "20"), "1%"),
            (("How much power is reflected with -20 dB S11?",), "1%"),
            (("What’s the return loss when S11 equals −20 dB?",), "1%"),
            (("--s11-db", "0"), "100%"),
        ]:
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"Reflected incident power: {reflected}", result.stdout)
                if args == ("--s11-db", "0"):
                    self.assertIn("VSWR: infinite", result.stdout)

    def test_invalid_or_ambiguous_values(self):
        for args in [
            ("--s11-db", "10"),
            ("--return-loss-db", "-10"),
            ("--s11-db=nan",),
            ("How much is reflected for an S11 of +10 dB?",),
            ("--s11-db", "-10", "a question"),
        ]:
            with self.subTest(args=args):
                self.assertEqual(self.run_cli(*args).returncode, 2)
        result = self.run_cli("How much is reflected at S11 -10 dB and S11 -20 dB?")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("route=calculation", result.stderr)

    def test_offline_notes_include_sources(self):
        for question, note in [
            ("What’s the difference between S11 in dB and return loss?", "s11-return-loss"),
            ("What could cause a matching network to shift resonance?", "matching-shift"),
            ("Where should I calibrate my VNA?", "vna-reference-plane"),
        ]:
            with self.subTest(note=note):
                result = self.run_cli("--offline", question)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"direct_match:{note}", result.stderr)
                self.assertIn("Source: https://", result.stdout)

    def test_mock_vllm_and_fallback(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), ChatHandler) as server:
            server.calls = []
            server.answers = {}
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                config = {
                    "RF_LAB_API_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
                    "RF_LAB_API_KEY": "mock-key",
                    "RF_LAB_MODEL": "rf-lab-test",
                }
                self.assertEqual(self.run_cli("--s11-db=-10", **config).returncode, 0)
                self.assertEqual(self.run_cli("What is return loss?", **config).returncode, 0)
                self.assertEqual(self.run_cli("--offline", HARD_QUESTION, **config).returncode, 1)
                self.assertEqual(server.calls, [])

                result = self.run_cli(HARD_QUESTION, **config)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("route=gpu", result.stderr)
                self.assertIn("MOCK:", result.stdout)
                self.assertEqual(len(server.calls), 1)
                path, auth, payload = server.calls[0]
                self.assertEqual(path, "/v1/chat/completions")
                self.assertEqual(auth, "Bearer mock-key")
                self.assertEqual(payload["model"], "rf-lab-test")
                self.assertIn("[matching-shift]", payload["messages"][-1]["content"])
                self.assertIn(HARD_QUESTION, payload["messages"][-1]["content"])

                server.answers["rf-lab-test"] = None
                result = self.run_cli(HARD_QUESTION, **config)
                self.assertEqual(result.returncode, 1)
                self.assertIn("endpoint returned HTTP 503", result.stderr)
                self.assertIn("route=unanswered reason=gpu_unavailable", result.stderr)
                self.assertIn("do not answer", result.stdout)
                self.assertIn("Related reading", result.stdout)
            finally:
                server.shutdown()
                thread.join()
        result = self.run_cli(HARD_QUESTION, **config)
        self.assertEqual(result.returncode, 1)
        self.assertIn("connection failed or timed out", result.stderr)

    def test_board_mac_gpu_priority(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), ChatHandler) as server:
            server.calls = []
            server.answers = {"smollm2": "Board answer", "rf-lab-mac": "Mac answer", "gpu": "GPU answer"}
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}/v1"
                config = {
                    "RF_LAB_BOARD_API_BASE_URL": base,
                    "RF_LAB_MAC_API_BASE_URL": base,
                    "RF_LAB_API_BASE_URL": base,
                    "RF_LAB_MODEL": "gpu",
                    "RF_LAB_API_KEY": "gpu-only-key",
                }
                result = self.run_cli("--offline", "What is return loss?", **config)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("route=board", result.stderr)
                self.assertIn("Board answer", result.stdout)
                self.assertEqual(len(server.calls), 1)
                _, auth, payload = server.calls[0]
                self.assertIsNone(auth)
                self.assertEqual(payload["max_tokens"], 32)
                self.assertEqual(payload["model"], "smollm2")
                self.assertEqual(payload["chat_template_kwargs"], {"enable_thinking": False})

                server.calls.clear()
                weak = "What is the noise figure of a cascade of amplifiers with VSWR concerns?"
                result = self.run_cli("--offline", weak, **config)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(server.calls, [], "one shared term must not reach the board model")

                server.answers["smollm2"] = "INSUFFICIENT_EVIDENCE"
                server.calls.clear()
                result = self.run_cli("What is return loss?", **config)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("route=notes", result.stderr)
                self.assertEqual(len(server.calls), 1)

                server.calls.clear()
                result = self.run_cli(HARD_QUESTION, **config)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("route=mac", result.stderr)
                self.assertEqual([payload["model"] for _, _, payload in server.calls], ["smollm2", "rf-lab-mac"])
                self.assertIsNone(server.calls[-1][1])

                server.answers["rf-lab-mac"] = None
                server.calls.clear()
                result = self.run_cli(HARD_QUESTION, **config)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("route=gpu", result.stderr)
                self.assertEqual(
                    [payload["model"] for _, _, payload in server.calls], ["smollm2", "rf-lab-mac", "gpu"]
                )

                server.calls.clear()
                result = self.run_cli("--offline", HARD_QUESTION, **config)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual([payload["model"] for _, _, payload in server.calls], ["smollm2"])

                server.calls.clear()
                config["RF_LAB_BOARD_API_BASE_URL"] = "http://192.0.2.1/v1"
                result = self.run_cli("--offline", HARD_QUESTION, **config)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("requires a loopback IP", result.stderr)
                self.assertEqual(server.calls, [])
            finally:
                server.shutdown()
                thread.join()


if __name__ == "__main__":
    unittest.main()
