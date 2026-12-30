"""The fleet command against a fake Fleet with a real certificate."""
import contextlib
import http.client
import importlib.util
import io
import json
import ssl
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location("fleet_cli", Path(__file__).parents[1] / "fleet.py")
fleet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fleet)

TOKEN = "pfleet_test_secret_value"


def certificate(folder: Path, name: str) -> tuple[Path, Path, Path]:
    """A CA and a server certificate for 127.0.0.1, as Fleet makes them."""
    def openssl(*args: str) -> None:
        subprocess.run(["openssl", *args], cwd=folder, check=True, capture_output=True)

    new = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes"]
    openssl("req", "-x509", *new, "-subj", f"/CN={name} CA", "-days", "2", "-keyout", f"{name}-ca.key",
            "-out", f"{name}-ca.crt", "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    openssl("req", *new, "-subj", "/CN=127.0.0.1", "-keyout", f"{name}.key", "-out", f"{name}.csr")
    (folder / f"{name}.ext").write_text(
        "subjectAltName=IP:127.0.0.1\nbasicConstraints=CA:FALSE\nextendedKeyUsage=serverAuth\n"
        "keyUsage=critical,digitalSignature\nauthorityKeyIdentifier=keyid\n")
    openssl("x509", "-req", "-in", f"{name}.csr", "-CA", f"{name}-ca.crt", "-CAkey", f"{name}-ca.key",
            "-set_serial", "1", "-days", "2", "-extfile", f"{name}.ext", "-out", f"{name}.crt")
    return folder / f"{name}-ca.crt", folder / f"{name}.crt", folder / f"{name}.key"


class Fake(BaseHTTPRequestHandler):
    routes: dict = {}
    seen: list = []

    def log_message(self, *args):
        pass

    def answer(self):
        length = int(self.headers.get("content-length") or 0)
        body = json.loads(self.rfile.read(length)) if length else None
        Fake.seen.append((self.command, self.path, body, self.headers.get("authorization")))
        missing = (404, {"code": "not_found", "message": "This API address doesn't exist."})
        status, payload = Fake.routes.get((self.command, self.path.split("?")[0]), missing)
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = do_POST = answer


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        root = Path(cls.folder.name)
        cls.ca, crt, key = certificate(root, "right")
        cls.other_ca = certificate(root, "wrong")[0]
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        cls.server.handle_error = lambda *args: None  # refused handshakes are expected in one test
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(crt, key)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.folder.cleanup()

    def setUp(self):
        Fake.seen = []
        Fake.routes = {
            ("GET", "/api/v1/hosts"): (200, [{
                "id": 1, "name": "server1", "status": "active", "online": True, "control": True,
                "containers_running": 41, "containers_total": 41, "problems": []}]),
            ("GET", "/api/v1/running"): (200, [{
                "host_id": 1, "host": "server1", "name": "patfixit_jellyfin", "state": "running",
                "health": "healthy", "kind": "container"}]),
            ("GET", "/api/v1/hosts/1/containers/patfixit_jellyfin/logs"): (200, {"text": "hello from jellyfin"}),
        }
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.config = Path(self.home.name) / "fleet.env"
        self.write_config()

    def write_config(self, ca=None, port=None, mode=0o600):
        port = port or self.server.server_address[1]
        self.config.write_text(f"FLEET_URL=https://127.0.0.1:{port}\nFLEET_TOKEN={TOKEN}\n")
        self.config.chmod(mode)
        (self.config.parent / "fleet-ca.crt").write_bytes((ca or self.ca).read_bytes())

    def run_cli(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = fleet.main(list(argv), config=self.config)
        self.assertNotIn(TOKEN, out.getvalue())  # holds for every command that is run here
        return code, out.getvalue()


class Reading(Base):
    def test_status_lists_servers(self):
        code, out = self.run_cli("status")
        self.assertEqual(code, 0, out)
        self.assertIn("server1", out)
        self.assertIn("41/41", out)
        self.assertEqual(Fake.seen[0][3], f"Bearer {TOKEN}")

    def test_a_server_that_was_never_read(self):
        Fake.routes[("GET", "/api/v1/hosts")][1][0] |= {
            "online": False, "containers_running": None, "containers_total": None}
        out = self.run_cli("status")[1]
        self.assertNotIn("None", out)
        self.assertIn("OFFLINE", out)

    def test_logs_resolves_short_name(self):
        code, out = self.run_cli("logs", "jellyfin", "--lines", "20")
        self.assertEqual(code, 0, out)
        self.assertIn("hello from jellyfin", out)
        self.assertEqual(Fake.seen[-1][1], "/api/v1/hosts/1/containers/patfixit_jellyfin/logs?lines=20")

    def test_ambiguous_name_asks_for_server(self):
        rows = Fake.routes[("GET", "/api/v1/running")][1]
        rows.append(rows[0] | {"host_id": 2, "host": "lab"})
        code, out = self.run_cli("logs", "jellyfin")
        self.assertEqual(code, 1)
        self.assertIn("server1", out)
        self.assertIn("lab", out)
        self.assertIn("--server", out)

    def test_open_config_refused(self):
        self.write_config(mode=0o644)
        code, out = self.run_cli("status")
        self.assertEqual(code, 1)
        self.assertIn("chmod 600", out)
        self.assertEqual(Fake.seen, [])

    def test_plain_http_refused(self):
        self.config.write_text(f"FLEET_URL=http://127.0.0.1:1\nFLEET_TOKEN={TOKEN}\n")
        code, out = self.run_cli("status")
        self.assertEqual(code, 1)
        self.assertIn("https://", out)

    def test_wrong_certificate_refused(self):
        self.write_config(ca=self.other_ca)
        code, out = self.run_cli("status")
        self.assertEqual(code, 1)
        self.assertIn("certificate", out.lower())
        self.assertEqual(Fake.seen, [])

    def test_fleet_off(self):
        self.write_config(port=1)
        code, out = self.run_cli("status")
        self.assertEqual(code, 1)
        self.assertIn("can't reach Fleet", out)
        self.assertNotIn("Traceback", out)

    def test_answer_cut_off(self):
        cut = http.client.IncompleteRead(b"")
        with mock.patch("urllib.request.OpenerDirector.open", side_effect=cut):
            code, out = self.run_cli("status")
        self.assertEqual(code, 1)
        self.assertIn("broke off", out)

    def test_refusal_shows_message(self):
        message = "This API token is wrong, too old or was deleted."
        Fake.routes[("GET", "/api/v1/hosts")] = (401, {"code": "bad_token", "message": message})
        code, out = self.run_cli("status")
        self.assertEqual(code, 1)
        self.assertIn(message, out)


class Problems(Base):
    def give(self, *problems, name="server1"):
        host = Fake.routes[("GET", "/api/v1/hosts")][1][0]
        host["name"], host["problems"] = name, list(problems)

    def test_says_what_is_wrong_and_what_to_type(self):
        self.give({"level": "warning", "text": "Jellyfin doesn't answer on port 8096", "key": "integration 1",
                   "action": "container.restart", "target": "patfixit_jellyfin"})
        code, out = self.run_cli("problems")
        self.assertEqual(code, 0, out)
        self.assertIn("server1: warning: Jellyfin doesn't answer on port 8096", out)
        self.assertIn("fleet restart patfixit_jellyfin", out)
        self.assertEqual([m for m, *_ in Fake.seen], ["GET"])

    def test_other_fixes_are_left_to_the_fleet_page(self):
        self.give({"level": "info", "text": "Needs a restart", "key": "reboot", "action": "host.reboot", "target": ""})
        out = self.run_cli("problems")[1]
        self.assertIn("Fleet page", out)
        self.assertNotIn("fleet restart", out)

    def test_no_fix_means_no_advice(self):
        self.give({"level": "warning", "text": "Memory is 93% full", "key": "memory"})
        out = self.run_cli("problems")[1]
        self.assertNotIn("Fleet page", out)

    def test_worst_first_across_servers(self):
        first = Fake.routes[("GET", "/api/v1/hosts")][1][0]
        first["problems"] = [{"level": "info", "text": "minor", "key": "a"}]
        Fake.routes[("GET", "/api/v1/hosts")][1].append(
            first | {"id": 2, "name": "lab", "problems": [{"level": "critical", "text": "Offline.", "key": "offline"}]})
        out = self.run_cli("problems")[1]
        self.assertLess(out.index("lab: critical"), out.index("server1: info"))

    def test_nothing_wrong(self):
        self.assertEqual(self.run_cli("problems"), (0, "Nothing needs you.\n"))


class Actions(Base):
    def operation(self, status, note=""):
        op = {"id": "abc", "status": status, "note": note}
        Fake.routes[("POST", "/api/v1/hosts/1/operations")] = (202, {"id": "abc", "status": "queued", "note": ""})
        Fake.routes[("GET", "/api/v1/operations/abc")] = (200, op)

    def posts(self):
        return [(path, body) for method, path, body, _ in Fake.seen if method == "POST"]

    def test_restart_posts_and_waits(self):
        self.operation("succeeded")
        code, out = self.run_cli("restart", "jellyfin")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.posts(), [("/api/v1/hosts/1/operations",
                                         {"action": "container.restart", "target": "patfixit_jellyfin"})])
        self.assertEqual(Fake.seen[-1][1], "/api/v1/operations/abc")

    def test_start_failed_returns_1(self):
        self.operation("failed", "no such image")
        code, out = self.run_cli("start", "jellyfin")
        self.assertEqual(code, 1)
        self.assertIn("no such image", out)
        self.assertEqual(self.posts()[0][1]["action"], "container.start")

    def test_unknown_status_warns(self):
        self.operation("unknown")
        code, out = self.run_cli("restart", "jellyfin")
        self.assertEqual(code, 1)
        self.assertIn("before you try again", out)

    def test_lost_after_the_start_says_so(self):
        """Without this, someone would restart the app a second time."""
        self.operation("succeeded")
        real = fleet.request

        def lost(cfg, method, path, body=None):
            if path.startswith("/operations/"):
                cfg = fleet.Config("https://127.0.0.1:1", cfg.token, cfg.ca)
            return real(cfg, method, path, body)
        with mock.patch.object(fleet, "request", lost):
            code, out = self.run_cli("restart", "jellyfin")
        self.assertEqual(code, 1)
        self.assertIn("was started", out)
        self.assertIn("before you try again", out)

    def test_no_answer_to_a_start_is_not_called_unreachable(self):
        self.operation("succeeded")
        real = urllib.request.OpenerDirector.open

        def silent(opener, req, *args, **kw):
            if req.get_method() == "POST":
                raise TimeoutError("The read operation timed out")
            return real(opener, req, *args, **kw)
        with mock.patch("urllib.request.OpenerDirector.open", silent):
            code, out = self.run_cli("restart", "jellyfin")
        self.assertEqual(code, 1)
        self.assertIn("may have started", out)

    def test_busy_shows_message(self):
        message = "Another action is still running on this server."
        Fake.routes[("POST", "/api/v1/hosts/1/operations")] = (409, {"code": "busy", "message": message})
        code, out = self.run_cli("restart", "jellyfin")
        self.assertEqual(code, 1)
        self.assertIn(message, out)

    def test_backup_all_controlled_servers(self):
        rows = Fake.routes[("GET", "/api/v1/hosts")][1]
        rows.append(rows[0] | {"id": 2, "name": "look-only", "control": False})
        Fake.routes[("POST", "/api/v1/operations")] = (202, [{"id": "abc", "host": "server1", "status": "queued"}])
        Fake.routes[("GET", "/api/v1/operations/abc")] = (200, {"id": "abc", "status": "succeeded", "note": ""})
        code, out = self.run_cli("backup")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.posts(), [("/api/v1/operations", {"action": "apps.backup", "host_ids": [1]})])

    def test_backup_reports_a_server_that_did_not_start(self):
        Fake.routes[("POST", "/api/v1/operations")] = (202, [{"host_id": 1, "error": "Still busy."}])
        code, out = self.run_cli("backup")
        self.assertEqual(code, 1)
        self.assertIn("Still busy.", out)

    def test_install_sends_nothing(self):
        code, out = self.run_cli("install", "paperless")
        self.assertEqual(code, 0, out)
        self.assertIn(f"https://127.0.0.1:{self.server.server_address[1]}", out)
        self.assertIn("Install apps", out)
        self.assertEqual(Fake.seen, [])


if __name__ == "__main__":
    unittest.main()
