import contextlib
import importlib.util
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location("healthcheck", Path(__file__).parents[1] / "healthcheck.py")
health = importlib.util.module_from_spec(spec)
sys.modules["healthcheck"] = health  # dataclass looks its module up here
spec.loader.exec_module(health)


def row(state="running", status="Up 1 hour", ports=""):
    return json.dumps({"Names": "patfixit_x", "State": state, "Status": status, "Ports": ports})


class NotFound(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(404)
        self.end_headers()


class Containers(unittest.TestCase):
    def test_running_is_ok(self):
        self.assertEqual(health.containers([row()])[0].level, "ok")

    def test_exited_container_is_broken(self):
        self.assertEqual(health.containers([row("exited", "Exited (1) 2 minutes ago")])[0].level, "broken")

    def test_finished_job_is_no_failure(self):
        self.assertEqual(health.containers([row("exited", "Exited (0) 2 hours ago")])[0].level, "warn")

    def test_unhealthy_is_broken(self):
        self.assertEqual(health.containers([row(status="Up 1 hour (unhealthy)")])[0].level, "broken")

    def test_docker_denied_is_broken(self):
        with mock.patch.object(health, "command", side_effect=OSError("permission denied")):
            found = health.docker()
        self.assertEqual([f.level for f in found], ["broken"])
        self.assertIn("permission denied", found[0].text)

    def test_published_ports(self):
        ports = "0.0.0.0:8031->80/tcp, [::]:8031->80/tcp, 127.0.0.1:9292->8080/tcp, 5432/tcp, 0.0.0.0:53->53/udp"
        self.assertEqual(health.published([row(ports=ports)]), [("127.0.0.1", 8031), ("127.0.0.1", 9292)])

    def test_ranges_and_ipv6(self):
        """Docker writes neighbouring ports as one range."""
        ports = "0.0.0.0:80-82->80-82/tcp, [::]:80-82->80-82/tcp, [::]:9000->9000/tcp, [::1]:9100->9100/tcp"
        self.assertEqual(health.published([row(ports=ports)]), [
            ("127.0.0.1", 80), ("127.0.0.1", 81), ("127.0.0.1", 82), ("::1", 9000), ("::1", 9100)])


class Ports(unittest.TestCase):
    def test_404_counts_as_answering(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), NotFound)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        found = health.port("127.0.0.1", server.server_address[1])
        self.assertEqual(found.level, "ok")
        self.assertIn("404", found.text)

    def test_database_port_without_web_is_ok(self):
        with socket.create_server(("127.0.0.1", 0)) as quiet:
            self.assertEqual(health.port("127.0.0.1", quiet.getsockname()[1], timeout=0.3).level, "ok")

    def test_closed_port_is_broken(self):
        with socket.create_server(("127.0.0.1", 0)) as gone:
            number = gone.getsockname()[1]
        self.assertEqual(health.port("127.0.0.1", number).level, "broken")


class Report(unittest.TestCase):
    def test_unreadable_fleet_installer_is_skipped(self):
        with tempfile.NamedTemporaryFile() as local:
            found = health.installer(Path(local.name), Path("/nonexistent/patfixit.sh"))
        self.assertEqual(found.level, "warn")
        self.assertIn("not checked", found.text)

    def test_exit_code(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(health.run([health.Finding("warn", "a", "b")]), 0)
            self.assertEqual(health.run([health.Finding("broken", "a", "b")]), 1)


class Backups(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        (self.base / "backups").mkdir()

    def archive(self, stamp, hours, *lines):
        path = self.base / "backups" / f"patfixit_{stamp}.tar.gz"
        path.write_bytes(b"x")
        Path(f"{path}.manifest").write_text("\n".join(lines) + "\n")
        then = time.time() - hours * 3600
        os.utime(path, (then, then))

    def check(self, *apps):
        return {f.level: f.text for f in health.backups({a: self.base for a in apps})}

    def test_fresh_old_and_missing(self):
        self.archive("2026-12-01_000000", 500, "data=grafana")
        self.archive("2026-12-25_000000", 48, "data=ntfy")
        self.archive("2026-12-27_000000", 2, "data=redis")
        found = self.check("redis", "ntfy", "grafana", "immich")
        self.assertIn("redis", found["ok"])
        self.assertIn("ntfy (2 days)", found["warn"])
        self.assertIn("grafana (20 days)", found["broken"])
        self.assertIn("immich (no backup)", found["broken"])

    def test_the_newest_good_copy_counts(self):
        self.archive("2026-12-25_000000", 48, "data=postgres")
        self.archive("2026-12-27_000000", 2, "data=postgres", "dump_failed=patfixit_postgres")
        self.archive("2026-12-27_010000", 1, "data=postgres", "live=postgres")
        self.assertIn("postgres (2 days)", self.check("postgres")["warn"])

    def test_apps_with_nothing_to_restore_are_left_out(self):
        self.assertEqual(health.backups({"dozzle": self.base}), [])

    def test_no_backup_folder_is_broken(self):
        (self.base / "backups").rmdir()
        self.assertIn("redis", self.check("redis")["broken"])

    def test_locked_folder_is_not_called_fine(self):
        with mock.patch.object(health.os, "listdir", side_effect=PermissionError):
            found = self.check("redis", "ntfy")
        self.assertEqual(list(found), ["warn"])
        self.assertIn("sudo", found["warn"])

    def test_apps_and_their_folders(self):
        projects = [{"Name": "redis", "ConfigFiles": "/root/patfixit/data/redis/docker-compose.yml"},
                    {"Name": "ntfy", "ConfigFiles": "/home/me/patfixit/data/ntfy/docker-compose.yml"},
                    {"Name": "patfixit-fleet", "ConfigFiles": "/root/patfixit-fleet/deploy/docker-compose.yml"}]
        self.assertEqual(health.app_folders(projects),
                         {"redis": Path("/root/patfixit"), "ntfy": Path("/home/me/patfixit")})


class Judge(unittest.TestCase):
    """Only what any sensible rule agrees on. Where the lines are is the owner's choice."""

    def test_disk(self):
        self.assertEqual(health.judge("disk", "10"), "ok")
        self.assertEqual(health.judge("disk", "99"), "broken")

    def test_memory(self):
        self.assertEqual(health.judge("memory", "60"), "ok")
        self.assertNotEqual(health.judge("memory", "1"), "ok")

    def test_firewall(self):
        self.assertEqual(health.judge("firewall", "yes"), "ok")
        self.assertNotEqual(health.judge("firewall", "no"), "ok")

    def test_chosen_limits(self):
        for kind, value, level in (("disk", "79", "ok"), ("disk", "80", "warn"), ("disk", "89", "warn"),
                                   ("disk", "90", "broken"), ("memory", "10", "ok"), ("memory", "9", "warn"),
                                   ("memory", "5", "warn"), ("memory", "4", "broken"), ("firewall", "no", "warn")):
            self.assertEqual(health.judge(kind, value), level, f"{kind} {value}")


if __name__ == "__main__":
    unittest.main()
