"""Exercise rendered health reporting against a real local HTTP boundary."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))


class WatchdogTests(unittest.TestCase):
    def setUp(self):
        from stagebox_render import first_host, host_variables, render

        self.healthy = True
        self.failures = ["QLC connection unavailable", "MQTT connection unavailable"]
        self.health_code = None
        self.health_body = None
        self.disconnect_health = False
        self.ping_code = 200
        self.received = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                if owner.disconnect_health:
                    self.close_connection = True
                    return
                code = owner.health_code if owner.health_code is not None else (200 if owner.healthy else 503)
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                body = owner.health_body
                if body is None:
                    body = json.dumps(
                        {"ok": owner.healthy, "failures": [] if owner.healthy else owner.failures}
                    ).encode()
                self.wfile.write(body)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                owner.received.append((self.headers["Content-Type"], body))
                self.send_response(owner.ping_code)
                self.end_headers()

            def log_message(self, *_args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join)
        self.addCleanup(server.shutdown)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.state = root / "state"
        (root / "logger").write_text("#!/bin/sh\nexit 0\n")
        (root / "logger").chmod(0o755)
        url = f"http://127.0.0.1:{server.server_port}"
        variables = host_variables(first_host("stagebox"))
        variables.update(
            stagebox_lib_script=str(root / "lib"),
            stagebox_stack_health_script=str(root / "health"),
            stagebox_stack_health_url=url + "/stagebox/health",
            stagebox_updown_ping_url=url + "/ping",
        )
        for name, template in {
            "lib": "roles/common/templates/stagebox-lib.sh.j2",
            "health": "roles/kiosk/templates/stagebox-stack-health.sh.j2",
            "watchdog": "roles/watchdog/templates/stagebox-updown-watchdog.sh.j2",
        }.items():
            target = root / name
            target.write_text(render(REPO / template, variables).replace("/run/stagebox-watchdog", str(self.state)))
            target.chmod(0o755)
        self.script = root / "watchdog"
        self.env = {**os.environ, "PATH": str(root) + os.pathsep + os.environ["PATH"], "NO_PROXY": "127.0.0.1"}

    @property
    def error_body(self):
        return "\n".join(self.failures).encode()

    def run_report(self, *args, expected=0):
        result = subprocess.run(
            ["bash", str(self.script), *args], env=self.env, capture_output=True, text=True, timeout=10
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def test_exact_http_bodies_and_retries_preserve_last_delivered_state(self):
        self.run_report("--on-change")
        self.run_report("--on-change")
        self.assertEqual(self.received, [("text/plain", b"OK")])

        self.healthy = False
        self.ping_code = 503
        self.run_report("--on-change", expected=1)
        self.assertEqual((self.state / "status").read_text(), "OK\n")
        self.ping_code = 200
        self.run_report("--on-change")
        self.run_report("--on-change")
        self.run_report()  # Scheduled heartbeats still report unchanged ERROR.
        self.healthy = True
        self.run_report("--on-change")
        self.assertEqual(
            self.received,
            [("text/plain", body) for body in [b"OK", self.error_body, self.error_body, self.error_body, b"OK"]],
        )

    def test_failed_scheduled_heartbeat_retries_unchanged_health(self):
        for healthy, body in [(True, b"OK"), (False, self.error_body)]:
            with self.subTest(healthy=healthy):
                self.received.clear()
                self.healthy = healthy
                self.ping_code = 200
                self.run_report()

                self.ping_code = 503
                self.run_report(expected=1)
                self.run_report("--on-change", expected=1)
                self.assertEqual((self.state / "status").read_text(), "OK\n" if healthy else "ERROR\n")

                self.ping_code = 200
                self.run_report("--on-change")
                self.run_report("--on-change")
                self.assertEqual(self.received, [("text/plain", body)] * 4)

    def test_recovery_reports_current_state_after_failed_change(self):
        self.run_report()
        self.healthy = False
        self.ping_code = 503
        self.run_report("--on-change", expected=1)

        self.healthy = True
        self.ping_code = 200
        self.run_report("--on-change")
        self.run_report("--on-change")
        self.assertEqual(self.received, [("text/plain", body) for body in [b"OK", self.error_body, b"OK"]])

    def test_status_readers_see_complete_previous_state_during_update(self):
        self.run_report()
        observed = self.script.parent / "observed-status"
        observer = self.script.parent / "observe-write.sh"
        # Inspect status after the output file opens, before printf writes any bytes.
        observer.write_text("""printf() {
  cat -- "$WATCHDOG_STATUS_FILE" >>"$WATCHDOG_OBSERVED_FILE"
  builtin printf "$@"
}
""")
        self.env.update(
            BASH_ENV=str(observer),
            WATCHDOG_STATUS_FILE=str(self.state / "status"),
            WATCHDOG_OBSERVED_FILE=str(observed),
        )
        self.healthy = False
        self.run_report("--on-change")

        self.assertEqual(observed.read_text(), "OK\n")
        self.assertEqual((self.state / "status").read_text(), "ERROR\n")

    def test_unavailable_application_reports_failure_and_recovers(self):
        self.disconnect_health = True
        self.run_report("--on-change")
        self.run_report("--on-change")
        self.disconnect_health = False
        self.run_report("--on-change")
        self.assertEqual(
            self.received,
            [("text/plain", b"Stagebox health report unavailable"), ("text/plain", b"OK")],
        )

    def test_invalid_health_reports_never_send_ok(self):
        for code, body in [
            (200, b"not JSON"),
            (200, b"{}"),
            (200, b"null"),
            (200, b'{"ok": "false", "failures": []}'),
            (503, b'{"ok": false, "failures": []}'),
            (503, b'{"ok": false, "failures": [null]}'),
            (503, b'{"ok": false, "failures": [""]}'),
            (503, b'{"ok": true, "failures": []}'),
            (500, b'{"ok": true, "failures": []}'),
        ]:
            with self.subTest(code=code, body=body):
                self.health_code, self.health_body = code, body
                self.run_report()
                self.assertEqual(self.received[-1], ("text/plain", b"Stagebox health report invalid"))
                self.assertEqual((self.state / "status").read_text(), "ERROR\n")

    def test_single_failure_preserves_unicode_without_trailing_newline(self):
        self.healthy = False
        self.failures = ["Café power heartbeat unavailable"]
        self.run_report("--on-change")
        self.assertEqual(self.received, [("text/plain", self.error_body)])

    def test_empty_health_failure_still_sends_diagnostic(self):
        (self.script.parent / "health").write_text("#!/bin/sh\nexit 1\n")
        self.run_report("--on-change")
        self.assertEqual(self.received, [("text/plain", b"Stagebox health check failed")])

    def test_concurrent_change_checks_send_one_report(self):
        processes = [
            subprocess.Popen(["bash", str(self.script), "--on-change"], env=self.env, stderr=subprocess.PIPE)
            for _ in range(4)
        ]
        for process in processes:
            _, error = process.communicate(timeout=10)
            self.assertEqual(process.returncode, 0, error)
        self.assertEqual(self.received, [("text/plain", b"OK")])


if __name__ == "__main__":
    unittest.main()
