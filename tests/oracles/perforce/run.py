"""Capture P4IGNORE behavior with disposable local P4 clients and servers."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import Any, Final

from tests.oracles.cases import load_inventory


def _run(
    executable: str,
    arguments: Sequence[str],
    *,
    cwd: Path,
    environment: Mapping[str, str],
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    env = dict(environment)
    env["PWD"] = str(cwd)
    return subprocess.run(
        [executable, *arguments],
        cwd=cwd,
        env=env,
        input=input_text,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )


def _write_files(root: Path, files: Mapping[str, str]) -> None:
    for relative, contents in files.items():
        path = (root / relative).resolve()
        try:
            path.relative_to(root.resolve())
        except ValueError as error:
            raise ValueError(f"fixture path escapes its temporary workspace: {relative}") from error
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as stream:
            stream.write(contents)


# P4 2026.1 exposes these diagnostic codes via -e. Keep the historical fixture
# labels separate from the client's localized rendering of each diagnostic.
_FILENAME_ERRORS: Final = MappingProxyType(
    {
        822155270: "Non-printable characters not allowed",
        805378130: "wildcards",
    }
)
_OUTSIDE_VIEW: Final = 554768751


def _add_ignored(
    command: subprocess.CompletedProcess[str],
    *,
    expected_error: str | None,
    expect_unmapped: bool,
) -> bool | None:
    """Classify one add preview. A rejected path has no ignore decision."""
    output = command.stdout + "\n" + command.stderr
    tags = {line.strip() for line in output.splitlines()}
    codes = {int(code) for code in re.findall(r"^\.\.\. code0 (\d+)$", output, re.MULTILINE)}
    if expected_error is not None:
        if command.returncode == 1 and any(
            _FILENAME_ERRORS.get(c) == expected_error for c in codes
        ):
            return None
    elif expect_unmapped:
        if command.returncode == 0 and _OUTSIDE_VIEW in codes:
            return None
    elif command.returncode == 1 and "... type ignored" in tags:
        # An ignored preview can also contain an earlier provisional add action.
        return True
    elif command.returncode == 0 and "... action add" in tags and "... type ignored" not in tags:
        return False
    raise RuntimeError(f"Unexpected p4 add preview ({command.returncode}): {output}")


def _platform_key() -> str:
    """Return the stable platform key used by platform-dependent oracle cases."""
    if os.name == "nt":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _normalize_client_info(output: str, workspace: Path) -> str:
    """Normalize temporary paths and the developer machine name in tagged info output."""
    output = output.replace(str(workspace), "<workspace>")
    output = re.sub(r"(?m)^(\.\.\. serverRoot )[^\r\n]*", r"\1<temp>/server", output)
    return re.sub(r"(?m)^(\.\.\. clientHost )[^\r\n]*", r"\1<local-client>", output)


def _capture_case(case: Mapping[str, Any], p4: str, p4d: str) -> dict[str, Any]:
    if _platform_key() == "windows" and "\n" in case["query"]:
        return {
            "id": case["id"],
            "native_status": "skipped",
            "reason": "Windows cannot create a filename containing a newline.",
        }
    setup = case["setup"]
    with tempfile.TemporaryDirectory(prefix="gitignore-walk-p4-oracle-") as temporary:
        temp = Path(temporary).resolve()
        server_root = temp / "server"
        home = temp / "home"
        workspace = temp / "workspace"
        server_root.mkdir()
        home.mkdir()
        workspace.mkdir()
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        address = f"127.0.0.1:{port}"
        password = "temporary-oracle-password"
        client_name = "ignore-oracle"
        environment = {
            "HOME": str(home),
            "USERPROFILE": str(home),
            "PATH": os.environ.get("PATH", ""),
            "P4PORT": address,
            "P4USER": "super",
            "P4CLIENT": client_name,
            "P4CONFIG": setup.get("P4CONFIG", ""),
            "P4TICKETS": str(temp / "tickets"),
            "P4TRUST": str(temp / "trust"),
            "LC_ALL": "C",
            "TZ": "UTC",
        }
        # Keep Windows system DLL and socket discovery available to the isolated client.
        if os.name == "nt":
            for name in ("SystemRoot", "WINDIR", "TEMP", "TMP"):
                if name in os.environ:
                    environment[name] = os.environ[name]
        if "P4IGNORE" in setup:
            environment["P4IGNORE"] = setup["P4IGNORE"]
        _write_files(temp, setup.get("parent_files", {}))
        _write_files(workspace, setup.get("files", {}))
        target = (workspace / case["query"]).resolve()
        try:
            target.relative_to(workspace.resolve())
        except ValueError as error:
            raise ValueError(
                f"fixture query escapes its temporary workspace: {case['query']}"
            ) from error
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch(exist_ok=True)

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
                    raise RuntimeError(f"p4d exited during startup: {server.returncode}")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                        break
                except OSError:
                    time.sleep(0.1)
            else:
                raise TimeoutError(f"local p4d did not accept connections for {case['id']}")

            info = _run(p4, ["info"], cwd=workspace, environment=environment)
            if info.returncode != 0:
                raise RuntimeError(
                    f"p4 info failed for {case['id']} after p4d started: {info.stderr.strip()}"
                )

            password_result = _run(
                p4,
                ["passwd"],
                cwd=workspace,
                environment=environment,
                input_text=f"{password}\n{password}\n",
            )
            login = _run(
                p4,
                ["login"],
                cwd=workspace,
                environment=environment,
                input_text=f"{password}\n",
            )
            depot_spec = "\n".join(
                [
                    "Depot: depot",
                    "Owner: super",
                    "Description:",
                    "\toracle",
                    "Type: local",
                    "Map: depot/...",
                    "",
                ]
            )
            depot = _run(
                p4,
                ["depot", "-i"],
                cwd=workspace,
                environment=environment,
                input_text=depot_spec,
            )
            client_spec = (
                f"Client: {client_name}\n"
                "Owner: super\n"
                f"Root: {workspace}\n"
                "Options: noallwrite noclobber nocompress unlocked nomodtime normdir\n"
                "LineEnd: local\n"
                "View:\n"
                + "".join(
                    f"\t{view.format(client=client_name)}\n"
                    for view in setup.get("client_view", ["//depot/... //{client}/..."])
                )
            )
            client = _run(
                p4,
                ["client", "-i"],
                cwd=workspace,
                environment=environment,
                input_text=client_spec,
            )
            if any(result.returncode != 0 for result in (password_result, login, depot, client)):
                raise RuntimeError(
                    "failed to prepare disposable P4 server: "
                    + repr([result.stderr for result in (password_result, login, depot, client)])
                )

            query_cwd = workspace
            query_argument = case["query"]
            if case.get("query_cwd") == "parent":
                query_cwd = (workspace / Path(case["query"]).parent).resolve()
                query_argument = Path(case["query"]).name
            command = _run(
                p4,
                ["-e", "add", "-n", query_argument],
                cwd=query_cwd,
                environment=environment,
            )
            ignore_check = _run(
                p4,
                ["ignores", "-i", query_argument],
                cwd=query_cwd,
                environment=environment,
            )
            client_root_result = (
                _run(p4, ["-ztag", "info"], cwd=query_cwd, environment=environment)
                if case.get("capture_client_root")
                else None
            )
            client_root = None
            if client_root_result is not None:
                for line in client_root_result.stdout.splitlines():
                    fields = line.split(None, 2)
                    if len(fields) == 3 and fields[:2] == ["...", "clientRoot"]:
                        client_root = fields[2]
                        break
                if client_root is not None:
                    client_root = client_root.replace(str(workspace), "<workspace>")
                expected_client_root = case.get("expected_client_root")
                if client_root_result.returncode != 0 or client_root != expected_client_root:
                    raise RuntimeError(
                        f"native client-root observation changed for {case['id']}: "
                        f"{client_root_result.returncode}, {client_root!r}"
                    )
            walk_preview = (
                _run(p4, ["add", "-n", "..."], cwd=workspace, environment=environment)
                if case.get("capture_walk")
                else None
            )
            where_results = {
                path: (
                    _run(p4, ["where", path], cwd=workspace, environment=environment),
                    _run(p4, ["-ztag", "where", path], cwd=workspace, environment=environment),
                )
                for path in case.get("capture_where", [])
            }
            expected_native_error = case.get("expected_native_error")
            ignored_result = _add_ignored(
                command,
                expected_error=expected_native_error,
                expect_unmapped=case.get("expected_candidate") is None and bool(where_results),
            )
            expected = case["expected_candidate"]
            # Without -v, ignores lists matching paths only. Never treat a failed
            # invocation as evidence that the queried path was visible.
            if ignore_check.returncode != 0:
                raise RuntimeError(f"p4 ignores failed for {case['id']}: {ignore_check.stderr}")
            observed_rule_match = bool(ignore_check.stdout.strip())
            expected_rule_match = case.get("expected_ignore_match")
            rule_match_matches = (
                observed_rule_match is expected_rule_match
                if isinstance(expected_rule_match, bool)
                else None
            )
            expected_platform_ignored = case.get("expected_by_platform", {}).get(_platform_key())
            platform_matches = (
                ignored_result is expected_platform_ignored
                if isinstance(expected_platform_ignored, bool)
                else None
            )
            client_version = _run(
                p4, ["-V"], cwd=workspace, environment=environment
            ).stdout.splitlines()
            config_result = (
                _run(p4, ["set"], cwd=query_cwd, environment=environment)
                if setup.get("P4CONFIG")
                else None
            )
            server_version = next(
                (
                    line.partition(": ")[2]
                    for line in info.stdout.splitlines()
                    if line.startswith("Server version: ")
                ),
                "unknown",
            )
            return {
                "id": case["id"],
                "dimension": case["dimension"],
                "evidence_status": case["evidence_status"],
                "native_status": "captured",
                "query": case["query"],
                "expected_candidate": expected,
                "observed_ignored": ignored_result,
                "candidate_matches": (
                    ignored_result is expected
                    if isinstance(expected, bool) and ignored_result is not None
                    else None
                ),
                **(
                    {
                        "expected_platform_ignored": expected_platform_ignored,
                        "platform_matches": platform_matches,
                    }
                    if isinstance(expected_platform_ignored, bool)
                    else {}
                ),
                **(
                    {
                        "expected_ignore_match": expected_rule_match,
                        "observed_ignore_match": observed_rule_match,
                        "ignore_check_matches": rule_match_matches,
                    }
                    if isinstance(expected_rule_match, bool)
                    else {}
                ),
                **(
                    {"native_error": expected_native_error}
                    if expected_native_error is not None
                    else {}
                ),
                "server_version": server_version,
                "client_version": next(
                    (line[5:] for line in client_version if line.startswith("Rev. ")), "unknown"
                ),
                "command": ["p4", "-e", "add", "-n", query_argument],
                "command_cwd": query_cwd.relative_to(workspace).as_posix() or ".",
                "exit_code": command.returncode,
                "stdout": command.stdout.replace(str(workspace), "<workspace>").replace(
                    str(temp), "<temp>"
                ),
                "stderr": command.stderr.replace(str(workspace), "<workspace>").replace(
                    str(temp), "<temp>"
                ),
                "ignore_check": {
                    "command": ["p4", "ignores", "-i", query_argument],
                    "exit_code": ignore_check.returncode,
                    "observed_ignored": observed_rule_match,
                    "stdout": ignore_check.stdout.replace(str(workspace), "<workspace>").replace(
                        str(temp), "<temp>"
                    ),
                    "stderr": ignore_check.stderr.replace(str(workspace), "<workspace>").replace(
                        str(temp), "<temp>"
                    ),
                },
                "isolated_configuration": True,
                "p4_set_exit_code": config_result.returncode if config_result else None,
                "p4_set_output": (
                    (config_result.stdout + config_result.stderr)
                    .replace(str(workspace), "<workspace>")
                    .replace(str(temp), "<temp>")
                    if config_result
                    else None
                ),
                "server_root": "<temp>/server",
                "workspace_root": "<temp>/workspace",
                "client_root_probe": (
                    {
                        "command": ["p4", "-ztag", "info"],
                        "command_cwd": query_cwd.relative_to(workspace).as_posix() or ".",
                        "exit_code": client_root_result.returncode,
                        "client_root": client_root,
                        "stdout": _normalize_client_info(client_root_result.stdout, workspace),
                        "stderr": client_root_result.stderr.replace(str(workspace), "<workspace>"),
                    }
                    if client_root_result is not None
                    else None
                ),
                "walk_preview": (
                    {
                        "command": ["p4", "add", "-n", "..."],
                        "exit_code": walk_preview.returncode,
                        "stdout": walk_preview.stdout.replace(str(workspace), "<workspace>"),
                        "stderr": walk_preview.stderr.replace(str(workspace), "<workspace>"),
                    }
                    if walk_preview
                    else None
                ),
                "where_results": {
                    path: {
                        "command": ["p4", "where", path],
                        "exit_code": result.returncode,
                        "stdout": result.stdout.replace(str(workspace), "<workspace>").replace(
                            str(temp), "<temp>"
                        ),
                        "stderr": result.stderr.replace(str(workspace), "<workspace>").replace(
                            str(temp), "<temp>"
                        ),
                        "tagged": {
                            "command": ["p4", "-ztag", "where", path],
                            "exit_code": tagged.returncode,
                            "stdout": tagged.stdout.replace(str(workspace), "<workspace>").replace(
                                str(temp), "<temp>"
                            ),
                            "stderr": tagged.stderr.replace(str(workspace), "<workspace>").replace(
                                str(temp), "<temp>"
                            ),
                        },
                    }
                    for path, (result, tagged) in where_results.items()
                },
            }
        finally:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)


def capture(cases_path: Path, output_path: Path, p4_name: str, p4d_name: str) -> int:
    cases = load_inventory(cases_path)["cases"]
    p4 = shutil.which(p4_name)
    p4d = shutil.which(p4d_name)
    if p4 is None or p4d is None:
        missing = [name for name, path in ((p4_name, p4), (p4d_name, p4d)) if path is None]
        result: dict[str, Any] = {
            "schema_version": 1,
            "status": "skipped",
            "reason": f"Perforce oracle executable(s) not found: {', '.join(missing)}",
            "client": None,
            "cases": [],
        }
    else:
        observations = [_capture_case(case, p4, p4d) for case in cases]
        captured: list[dict[str, Any]] = []
        for observation in observations:
            if observation.get("native_status") == "skipped":
                print(f"Skipped {observation['id']}: {observation['reason']}")
            else:
                captured.append(observation)
        walk_failed = any(
            case["walk_preview"] is not None and case["walk_preview"]["exit_code"] != 0
            for case in captured
        )
        result = {
            "schema_version": 1,
            "status": "captured"
            if captured
            and not walk_failed
            and all(case["candidate_matches"] is not False for case in captured)
            and all(case.get("platform_matches") is not False for case in captured)
            and all(case.get("ignore_check_matches") is not False for case in captured)
            else "failed",
            "client": {
                "p4": p4,
                "p4d": p4d,
                "version": subprocess.run(
                    [p4, "-V"], capture_output=True, text=True, check=False, timeout=30
                )
                .stdout.split("Rev. ", maxsplit=1)[-1]
                .splitlines()[0],
                "platform": platform.platform(),
                "runner_python": sys.version.split()[0],
            },
            "cases": observations,
        }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Perforce cases: {len(result['cases'])}, status: {result['status']}")
    if result["status"] == "captured":
        compared = [case for case in result["cases"] if case.get("candidate_matches") is not None]
        matched = sum(case["candidate_matches"] is True for case in compared)
        print(f"Boolean candidates matching: {matched}/{len(compared)}")
    print(f"Capture: {output_path}")
    return 0 if result["status"] in {"captured", "skipped"} else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path(__file__).with_name("cases.json"))
    parser.add_argument(
        "--output", type=Path, default=Path(__file__).with_name("capture.local.json")
    )
    parser.add_argument("--p4", default="p4")
    parser.add_argument("--p4d", default="p4d")
    args = parser.parse_args(argv)
    return capture(args.cases, args.output, args.p4, args.p4d)


if __name__ == "__main__":
    raise SystemExit(main())
