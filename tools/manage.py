#!/usr/bin/env python3
"""Inspect, run, or package a local CAPITOL INTEL checkout."""

import argparse
from dataclasses import dataclass
import errno
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
DEFAULT_PORT = 8000
SETUP_NEEDED = 3
PORT_UNAVAILABLE = 4
FAILED = 5
MIN_PYTHON = (3, 12)
DEMO_IDS = ("20019995", "20030622", "20030647", "20030711")
SNAPSHOTS = (
    "data/snapshots/2021-2025.json.gz",
    "data/snapshots/2025-07.json",
    "data/snapshots/fec-2024-aipac.json",
    "data/snapshots/influence-2023-25.json",
    "data/snapshots/stage01.json",
    "data/snapshots/hf-house-2021-2025.json.gz",
)
FILES = (
    ".gitignore", "README.md", "DEMO.md", "RELEASE.md", "Start CAPITOL INTEL.command",
    "LICENSE", "DATA_NOTICE.md", "tools/validate_research.py", "tools/run_validation_studies.py",
    "tools/manage.py", "backend/requirements.lock", "frontend/index.html",
    "frontend/package.json", "frontend/package-lock.json", "frontend/tsconfig.json", "frontend/tsconfig.app.json", "frontend/tsconfig.node.json", "frontend/vite.config.ts",
    *SNAPSHOTS,
)
TREES = {
    "docs": {".md", ".json"},
    "backend/app": {".py"},
    "backend/tests": {".py"},
    "backend/tests/fixtures": {".txt"},
    "tools/tests": {".py", ".mjs"},
    "frontend/src": {".ts", ".tsx", ".css", ".json"},
    "frontend/public": {".avif", ".gif", ".jpg", ".jpeg", ".png", ".svg", ".webp", ".woff2"},
    "frontend/dist": {".avif", ".css", ".gif", ".html", ".jpg", ".jpeg", ".js", ".png", ".svg", ".webp", ".woff2"},
}
PRIVATE_NAME = re.compile(r"(?:^|[_.-])(?:credentials?|secrets?|passwords?|tokens?|private[_-]?keys?|api[_-]?keys?|access[_-]?tokens?)(?:$|[_.-])", re.I)
PORT_LABEL = {errno.EADDRINUSE: "in use", errno.EACCES: "permission denied", errno.EPERM: "permission denied"}
LOCK_LINE = re.compile(r"^([A-Za-z0-9_.-]+)==([A-Za-z0-9_.+-]+)$")
DISPLAY_PACKAGES = {"fastapi", "uvicorn", "httpx", "pydantic", "pypdf", "scikit-learn"}


class ManageError(Exception):
    pass


@dataclass(frozen=True)
class Check:
    label: str
    result: str
    blocker: int = 0


def safe_file(root: Path, path: Path) -> bool:
    relative = path.relative_to(root)
    if any(part.startswith(".") and part != ".gitignore" for part in relative.parts):
        return False
    if any(PRIVATE_NAME.search(Path(part).stem) for part in relative.parts):
        return False
    return path.is_file() and not any(item.is_symlink() for item in (path, *path.parents) if item != root and item.is_relative_to(root))


def archive_source(root: Path) -> tuple[Path, list[dict]]:
    for name in SNAPSHOTS[:2]:
        path = root / name
        if not safe_file(root, path):
            continue
        try:
            data = path.read_bytes()
            raw = json.loads(gzip.decompress(data) if path.suffix == ".gz" else data)
            entries = raw["entries"]
            if not isinstance(entries, list) or not entries:
                raise ValueError("missing entries")
            if any(not isinstance(entry, dict) or not isinstance(entry.get("filing_id"), str) or
                   not re.fullmatch(r"[0-9]{1,16}", entry["filing_id"]) for entry in entries):
                raise ValueError("invalid filing entry")
            if len({entry["filing_id"] for entry in entries}) != len(entries):
                raise ValueError("duplicate filing entry")
        except (OSError, EOFError, ValueError, TypeError, KeyError) as exc:
            raise ManageError(f"{path.name} is unreadable or invalid. Restore the release snapshot.") from exc
        return path, entries
    raise ManageError("No House archive release found in data/snapshots. Restore a release snapshot.")


def demo_pdfs(root: Path, entries: list[dict]):
    by_id = {entry["filing_id"]: entry for entry in entries}
    for filing_id in DEMO_IDS:
        entry = by_id.get(filing_id)
        if not entry:
            yield filing_id, None, "not in this release", None
            continue
        year = entry.get("index_year") or str(entry.get("filed", ""))[:4]
        expected = entry.get("sha256") or (entry.get("filing") or {}).get("source_sha256")
        if not re.fullmatch(r"20[0-9]{2}", str(year)) or not re.fullmatch(r"[a-f0-9]{64}", expected or ""):
            yield filing_id, None, "missing verified archive metadata", None
            continue
        path = root / "data" / "raw" / f"house-{year}-{filing_id}.pdf"
        if not safe_file(root, path):
            yield filing_id, None, "optional local copy missing", None
            continue
        data = path.read_bytes()
        if not data.startswith(b"%PDF-") or hashlib.sha256(data).hexdigest() != expected:
            yield filing_id, None, "local copy failed its fingerprint check", None
            continue
        yield filing_id, path, "verified", data


def port_status(port: int) -> Check:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind((HOST, port))
    except OSError as exc:
        return Check(f"Local port {port}", PORT_LABEL.get(exc.errno, "could not be checked"), PORT_UNAVAILABLE)
    return Check(f"Local port {port}", "available")


def venv_path(root: Path) -> Path:
    return root / ".venv" / "bin" / "python"


def locked_dependencies(root: Path) -> dict[str, str]:
    lock = root / "backend" / "requirements.lock"
    if not safe_file(root, lock):
        raise ManageError("The dependency lock file is missing. Restore backend/requirements.lock.")
    try:
        lines = lock.read_text().splitlines()
        pins = [LOCK_LINE.fullmatch(line) for raw in lines if (line := raw.strip()) and not line.startswith("#")]
        if not pins or any(pin is None for pin in pins):
            raise ValueError("invalid dependency lock")
        return {pin[1]: pin[2] for pin in pins}
    except (OSError, ValueError) as exc:
        raise ManageError("The dependency lock file could not be read as exact version pins.") from exc


def venv_dependencies(root: Path) -> Check:
    try:
        locked = locked_dependencies(root)
    except ManageError as exc:
        return Check("Dependency lock", str(exc), FAILED)
    python = venv_path(root)
    if not python.is_file():
        return Check("Private Python environment", "missing", SETUP_NEEDED)
    code = """
import importlib.metadata as metadata, json, sys
found = {}
for name in sys.argv[1:]:
    try:
        found[name] = metadata.version(name)
    except metadata.PackageNotFoundError:
        found[name] = None
print(json.dumps([list(sys.version_info[:3]), found]))
"""
    try:
        result = subprocess.run([str(python), "-B", "-c", code, *locked], capture_output=True, text=True, timeout=5, check=True)
        version, installed = json.loads(result.stdout)
        if tuple(version[:2]) < MIN_PYTHON:
            return Check("Private Python environment", "Python 3.12 or newer is required", SETUP_NEEDED)
        missing = [name for name, value in installed.items() if not value]
        if missing:
            return Check("Private Python environment", f"missing {', '.join(missing)}", SETUP_NEEDED)
        differences = [name for name, value in installed.items() if value != locked[name]]
        if differences:
            return Check("Private Python environment", f"lock version differs for {', '.join(differences)}", SETUP_NEEDED)
        core = ", ".join(f"{name} {value}" for name, value in installed.items() if name in DISPLAY_PACKAGES)
        return Check("Private Python environment", f"Python {'.'.join(map(str, version))} · {len(locked)} locked dependencies · {core}")
    except (OSError, ValueError, TypeError, IndexError, subprocess.SubprocessError):
        return Check("Private Python environment", "could not read installed dependencies", SETUP_NEEDED)


def frontend_path(root: Path) -> Path:
    return root / "frontend" / "dist" / "index.html"


def launch_checks(root: Path, port: int) -> list[Check]:
    checks = [port_status(port), venv_dependencies(root)]
    if safe_file(root, frontend_path(root)):
        checks.append(Check("Built interface", "present"))
    else:
        checks.append(Check("Built interface", "missing", SETUP_NEEDED))
    try:
        snapshot, entries = archive_source(root)
    except ManageError as exc:
        checks.append(Check("House archive", str(exc), FAILED))
    else:
        checks.append(Check("House archive", f"{snapshot.name} · {len(entries):,} indexed reports"))
    return checks


def tool_version(command: str) -> str:
    executable = shutil.which(command)
    if not executable:
        return "not found"
    try:
        result = subprocess.run([executable, "--version"], capture_output=True, text=True, timeout=4)
    except (OSError, subprocess.SubprocessError):
        return "version unavailable"
    match = re.search(r"\bv?(\d+\.\d+(?:\.\d+)?)\b", result.stdout)
    return match[1] if match else "version unavailable"


def print_checks(checks: list[Check]) -> None:
    for check in checks:
        print(f"{check.label}: {check.result}")


def doctor(root: Path, port: int) -> int:
    mac_version = platform.mac_ver()[0]
    host = f"macOS {mac_version}" if mac_version else f"{platform.system()} {platform.release()}"
    print(f"Host: {host} · {platform.machine()}")
    print(f"Launcher Python: {platform.python_version()}")
    checks = launch_checks(root, port)
    print_checks(checks)
    print(f"Node: {tool_version('node')} · npm: {tool_version('npm')}")
    print(f"Ollama CLI: {tool_version('ollama')} (optional for archive browsing)")
    try:
        with socket.create_connection((HOST, 11434), timeout=0.4):
            print("Ollama local port 11434: accepting connections")
    except OSError:
        print("Ollama local port 11434: unavailable")
    try:
        _, entries = archive_source(root)
        copies = list(demo_pdfs(root, entries))
    except (ManageError, OSError):
        pass
    else:
        for filing_id, _, status, _ in copies:
            print(f"Demo PDF {filing_id}: {status}")
    return int(any(check.blocker for check in checks))


def setup(root: Path) -> None:
    if sys.version_info < MIN_PYTHON:
        raise ManageError("Install Python 3.12 or newer before setup.")
    locked_dependencies(root)
    needs_build = not safe_file(root, frontend_path(root))
    npm = shutil.which("npm") if needs_build else None
    if needs_build and (not npm or not shutil.which("node")):
        raise ManageError("A source build needs Node and npm. Use a prebuilt release or install Node first.")
    python = venv_path(root)
    try:
        if not python.is_file():
            subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")], cwd=root, check=True)
        subprocess.run([str(python), "-m", "pip", "install", "-r", "backend/requirements.lock"], cwd=root, check=True)
        if npm:
            subprocess.run([npm, "--prefix", "frontend", "ci"], cwd=root, check=True)
            subprocess.run([npm, "--prefix", "frontend", "run", "build"], cwd=root, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ManageError("Setup did not finish. Review the dependency installer’s message above.") from exc


def serve(root: Path, port: int, allow_setup: bool) -> int:
    check = port_status(port)
    if check.blocker:
        print_checks([check])
        print(f"If CAPITOL INTEL is already running, open http://{HOST}:{port}/. Otherwise select another local port.")
        return PORT_UNAVAILABLE
    if allow_setup:
        archive_source(root)
        setup(root)
    blockers = [check for check in launch_checks(root, port) if check.blocker]
    if blockers:
        print_checks(blockers)
        if any(check.blocker == SETUP_NEEDED for check in blockers):
            print("Run the launcher with --setup to install the locked dependencies and build the interface if needed.")
        return max(check.blocker for check in blockers)
    python = venv_path(root)
    environment = {**os.environ, "PYTHONPATH": str(root / "backend")}
    command = [str(python), "-m", "uvicorn", "app.main:app", "--host", HOST, "--port", str(port), "--app-dir", str(root / "backend")]
    print(f"CAPITOL INTEL is starting at http://{HOST}:{port}/", flush=True)
    os.chdir(root)
    os.execve(python, command, environment)
    return FAILED


def release_files(root: Path) -> list[Path]:
    permitted = {root / path for path in FILES if safe_file(root, root / path)}
    for name, extensions in TREES.items():
        directory = root / name
        for path in directory.rglob("*"):
            if path.suffix.lower() in extensions and safe_file(root, path):
                permitted.add(path)
    return sorted(permitted, key=lambda path: path.relative_to(root).as_posix())


def write_member(archive: zipfile.ZipFile, name: str, data: bytes, executable: bool = False) -> None:
    info = zipfile.ZipInfo(f"CAPITOL-INTEL/{name}", (1980, 1, 1, 0, 0, 0))
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | (0o755 if executable else 0o644)) << 16
    archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)


def bundle(root: Path, output: Path, include_pdfs: bool) -> tuple[int, str]:
    _, entries = archive_source(root)
    if not safe_file(root, frontend_path(root)):
        raise ManageError("Build frontend/dist before creating a distributable release.")
    paths = release_files(root)
    verified = {}
    if include_pdfs:
        for filing_id, path, result, data in demo_pdfs(root, entries):
            if path:
                paths.append(path)
                verified[path] = data
            else:
                raise ManageError(f"Demo PDF {filing_id}: {result}. Use the default bundle or restore the verified local copy.")
    output = output.expanduser().absolute()
    if os.path.lexists(output):
        raise ManageError("A file already exists at the output path. Choose a new ZIP path.")
    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=output.parent, suffix=".zip") as temporary:
            with zipfile.ZipFile(temporary, "w") as archive:
                manifest = {}
                for path in sorted(paths, key=lambda item: item.relative_to(root).as_posix()):
                    name = path.relative_to(root).as_posix()
                    data = verified[path] if path in verified else path.read_bytes()
                    write_member(archive, name, data, name == "Start CAPITOL INTEL.command")
                    manifest[name] = hashlib.sha256(data).hexdigest()
                inventory = json.dumps({"format": 1, "sha256": manifest}, ensure_ascii=False, indent=2).encode() + b"\n"
                write_member(archive, "release-manifest.json", inventory)
            temporary.flush()
            with open(temporary.name, "rb") as handle:
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
            os.link(temporary.name, output)
    except FileExistsError as exc:
        raise ManageError("A file already exists at the output path. Choose a new ZIP path.") from exc
    except OSError as exc:
        raise ManageError("Could not write the release ZIP. Check that the output directory is writable.") from exc
    return len(paths), digest


def port_number(value: str) -> int:
    number = int(value)
    if not 1024 <= number <= 65535:
        raise argparse.ArgumentTypeError("choose a port from 1024 through 65535")
    return number


def main(argv=None, root: Path = ROOT) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name, description in (("doctor", "Report local versions, dependencies and archive readiness"),
                              ("serve", "Start the app on this computer")):
        command = sub.add_parser(name, help=description)
        command.add_argument("--port", type=port_number, default=DEFAULT_PORT)
        if name == "serve":
            command.add_argument("--setup", action="store_true", help="Explicitly allow dependency installation")
    package = sub.add_parser("bundle", help="Build a reproducible release ZIP from the checkout")
    package.add_argument("--output", type=Path, default=Path(tempfile.gettempdir()) / "capitol-intel-dist" / "CAPITOL-INTEL.zip")
    package.add_argument("--include-demo-pdfs", action="store_true")
    options = parser.parse_args(argv)
    try:
        if options.command == "doctor":
            return doctor(root, options.port)
        if options.command == "serve":
            return serve(root, options.port, options.setup)
        count, digest = bundle(root, options.output, options.include_demo_pdfs)
        print(f"Release: {options.output.expanduser().absolute()}\nFiles: {count:,} plus manifest\nSHA-256: {digest}")
        return 0
    except ManageError as exc:
        print(f"CAPITOL INTEL: {exc}", file=sys.stderr)
        return FAILED


if __name__ == "__main__":
    sys.exit(main())
