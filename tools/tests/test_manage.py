import contextlib
import gzip
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from tools import manage


class ManageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "Workspace with spaces"
        self.pdf = b"%PDF-demo\nContainer test contents"
        self.entries = [{"filing_id": filing_id, "index_year": 2025, "sha256": hashlib.sha256(self.pdf).hexdigest()}
                        for filing_id in manage.DEMO_IDS]
        self.write(manage.SNAPSHOTS[0], gzip.compress(json.dumps({"entries": self.entries}).encode(), mtime=0))
        self.write("frontend/dist/index.html", b"<title>CAPITOL INTEL</title>")
        self.write("frontend/dist/assets/index.js", b"console.log('interface')")
        self.write("Start CAPITOL INTEL.command", b"#!/bin/zsh\n")
        self.write("backend/requirements.lock", b"fastapi==0.165.0\n")

    def write(self, name, data=b"discard me"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_bundle_reproducibility_and_allowlist(self):
        forbidden = [".git/config", ".venv/bin/python", "data/argus-jobs.sqlite3", "data/argus-jobs.sqlite3-wal",
                     "data/raw/private.zip", "frontend/node_modules/index.js", "frontend/dist/.env",
                     "frontend/src/credentials.json", "frontend/src/.env.local.json", "frontend/src/provider-api_key.json",
                     "frontend/dist/access_token.js", "backend/app/__pycache__/cache.pyc"]
        for name in forbidden:
            self.write(name)
        external = self.write("outside.json", b"outside the permitted source tree")
        (self.root / "frontend/src/local.json").symlink_to(external)
        self.write("frontend/src/App.tsx", b"export const release = true;")
        first, second = Path(self.temp.name) / "one.zip", Path(self.temp.name) / "two.zip"
        count, digest = manage.bundle(self.root, first, False)
        self.assertEqual(manage.bundle(self.root, second, False), (count, digest))
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertEqual(hashlib.sha256(first.read_bytes()).hexdigest(), digest)
        with zipfile.ZipFile(first) as archive:
            prefix = "CAPITOL-INTEL/"
            contents = {name.removeprefix(prefix) for name in archive.namelist()}
            self.assertTrue(contents.isdisjoint({*forbidden, "frontend/src/local.json", "outside.json"}))
            index = json.loads(archive.read(prefix + "release-manifest.json"))["sha256"]
            self.assertEqual(contents, {*index, "release-manifest.json"})
            self.assertTrue((archive.getinfo(prefix + "Start CAPITOL INTEL.command").external_attr >> 16) & 0o111)
            for name, expected in index.items():
                self.assertEqual(hashlib.sha256(archive.read(prefix + name)).hexdigest(), expected)
        with self.assertRaisesRegex(manage.ManageError, "already exists"):
            manage.bundle(self.root, first, False)

    def test_demo_pdfs_require_exact_fingerprints(self):
        for filing_id in manage.DEMO_IDS:
            self.write(f"data/raw/house-2025-{filing_id}.pdf", self.pdf)
        self.write("data/raw/extra.pdf", self.pdf)
        output = Path(self.temp.name) / "demo.zip"
        manage.bundle(self.root, output, True)
        with zipfile.ZipFile(output) as archive:
            bundled = {name for name in archive.namelist() if "/data/raw/" in name}
            self.assertEqual(bundled, {f"CAPITOL-INTEL/data/raw/house-2025-{filing_id}.pdf" for filing_id in manage.DEMO_IDS})
        self.write(f"data/raw/house-2025-{manage.DEMO_IDS[0]}.pdf", self.pdf + b"changed")
        failed = Path(self.temp.name) / "bad.zip"
        with self.assertRaisesRegex(manage.ManageError, "fingerprint check"):
            manage.bundle(self.root, failed, True)
        self.assertFalse(failed.exists())

    def test_doctor_reports_missing_environment_without_setup(self):
        stdout = io.StringIO()
        with (contextlib.redirect_stdout(stdout), patch.object(manage, "setup") as setup,
              patch.object(manage, "port_status", return_value=manage.Check("Local port 8000", "available")),
              patch.object(manage, "tool_version", return_value="not found"),
              patch.object(manage.socket, "create_connection", side_effect=OSError)):
            self.assertEqual(manage.main(["doctor"], root=self.root), 1)
        self.assertIn("Private Python environment: missing", stdout.getvalue())
        self.assertIn("4 indexed reports", stdout.getvalue())
        self.assertIn("optional local copy missing", stdout.getvalue())
        setup.assert_not_called()
        self.assertFalse((self.root / ".venv").exists())

    def test_port_collision_stops_before_setup(self):
        with (contextlib.redirect_stdout(io.StringIO()), patch.object(manage, "setup") as setup,
              patch.object(manage, "port_status", return_value=manage.Check("Local port 8000", "in use", manage.PORT_UNAVAILABLE))):
            self.assertEqual(manage.main(["serve", "--setup"], root=self.root), manage.PORT_UNAVAILABLE)
        setup.assert_not_called()

    def test_serve_only_executes_a_loopback_server(self):
        with (contextlib.redirect_stdout(io.StringIO()), patch.object(manage, "setup") as setup,
              patch.object(manage, "port_status", return_value=manage.Check("Local port 8080", "available")),
              patch.object(manage, "launch_checks", return_value=[]), patch.object(manage.os, "chdir"),
              patch.object(manage.os, "execve") as start):
            manage.main(["serve", "--port", "8080"], root=self.root)
        setup.assert_not_called()
        python, command, environment = start.call_args.args
        self.assertEqual(python, self.root / ".venv/bin/python")
        self.assertEqual(command[command.index("--host") + 1], "127.0.0.1")
        self.assertEqual(command[command.index("--port") + 1], "8080")
        self.assertEqual(environment["PYTHONPATH"], str(self.root / "backend"))


if __name__ == "__main__":
    unittest.main()
