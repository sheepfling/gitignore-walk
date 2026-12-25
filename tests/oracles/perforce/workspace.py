"""Disposable loopback server shared by membership tests and walk benchmarks."""

import os
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True, slots=True, kw_only=True)
class PerforceWorkspace:
    """A configured client for a temporary test depot."""

    root: Path
    executable: str
    environment: dict[str, str] = field(repr=False)

    def run(
        self,
        *arguments: str,
        input_text: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run an authenticated command in this workspace."""
        result = subprocess.run(
            [self.executable, *arguments],
            cwd=self.root,
            env=self.environment,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        result.check_returncode()
        return result


@contextmanager
def perforce_workspace(tmp_path: Path) -> Iterator[PerforceWorkspace]:
    """Start an isolated server and stop it on context exit."""
    p4 = shutil.which("p4")
    p4d = shutil.which("p4d")
    if p4 is None or p4d is None:
        raise FileNotFoundError("Install both p4 and p4d to run Perforce checks")
    temporary = tmp_path.resolve()
    server_root = temporary / "server"
    workspace = temporary / "workspace"
    home = temporary / "home"
    for directory in (server_root, workspace, home):
        directory.mkdir()
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    address = f"127.0.0.1:{port}"
    client_name = "membership-test"
    password = "temporary-membership-password"
    environment = os.environ.copy()
    for name in tuple(environment):
        if name.upper().startswith("P4"):
            del environment[name]
    environment.pop("PWD", None)
    environment.update(
        {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "P4PORT": address,
            "P4USER": "super",
            "P4CLIENT": client_name,
            "P4CONFIG": "",
            "P4TICKETS": str(temporary / "tickets"),
            "P4TRUST": str(temporary / "trust"),
            "LC_ALL": "C",
            "TZ": "UTC",
        }
    )

    server = subprocess.Popen(
        [
            p4d,
            "-r",
            str(server_root),
            "-p",
            address,
            "-L",
            str(server_root / "log"),
            "-J",
            str(server_root / "journal"),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if server.poll() is not None:
                log_path = server_root / "log"
                log = (
                    log_path.read_text(encoding="utf-8", errors="replace")
                    if log_path.exists()
                    else "<p4d exited before creating its log>"
                )
                raise RuntimeError(
                    f"disposable p4d exited during startup ({server.returncode}): {log[-2000:]}"
                )
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.1)
        else:
            log_path = server_root / "log"
            log = (
                log_path.read_text(encoding="utf-8", errors="replace")
                if log_path.exists()
                else "<p4d has not created its log>"
            )
            raise RuntimeError(f"disposable p4d did not accept connections: {log[-2000:]}")
        client = PerforceWorkspace(root=workspace, executable=p4, environment=environment)
        run = client.run
        run("info")

        run(
            "passwd",
            input_text=f"{password}\n{password}\n",
        )
        run("login", input_text=f"{password}\n")
        run(
            "depot",
            "-i",
            input_text=(
                "Depot: depot\nOwner: super\nDescription:\n\tdisposable test\n"
                "Type: local\nMap: depot/...\n"
            ),
        )
        run(
            "client",
            "-i",
            input_text=(
                f"Client: {client_name}\nOwner: super\nRoot: {workspace}\n"
                "Options: noallwrite noclobber nocompress unlocked nomodtime normdir\n"
                "LineEnd: local\nView:\n\t//depot/... //membership-test/...\n"
            ),
        )

        yield client
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=5)
