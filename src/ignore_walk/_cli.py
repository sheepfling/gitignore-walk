"""Command-line interface to workspace discovery, traversal and rule queries."""

from __future__ import annotations

import json
import os
import sys
from argparse import ArgumentParser, Namespace
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict
from fnmatch import fnmatchcase
from importlib.metadata import version
from itertools import islice
from pathlib import Path
from types import MappingProxyType
from typing import Final, get_args

from pydantic import ValidationError

from ignore_walk import IgnoreDecision, IgnoreError, IgnorePolicy, IgnoreWalker, WalkSelection
from ignore_walk.diagnostics import PolicyReady, check_policy, inspect_workspace
from ignore_walk.discovery import WorkspaceDiscoveryError, WorkspaceScheme
from ignore_walk.selection import PolicyConfig, load_policy_config

_COMMANDS: Final = MappingProxyType(
    {
        "walk": "List files (default)",
        "filter": "Select paths from stdin without walking",
        "check": "Print paths matching ignore rules (exit 1 if none)",
        "explain": "Show the effective rule and tracking status",
        "trace": "Show matching rules where available",
        "inspect": "Find enclosing workspace markers offline",
        "doctor": "Test a policy and report client problems",
        "backends": "List supported modes and client availability",
    }
)


def _parse(argv: Sequence[str]) -> Namespace:
    parser = ArgumentParser(
        prog="ignore-walk" if Path(sys.argv[0]).stem == "ignore-walk" else "igw",
        description="Walk [ROOT] or inspect a workspace. Omit 'walk' to list files.",
    )
    parser.add_argument("--version", action="version", version=version("ignore-walk"))
    parser.set_defaults(include=(), null=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in _COMMANDS.items():
        sub = commands.add_parser(name, help=help_text, description=help_text)
        if name in {"walk", "inspect", "doctor"}:
            sub.add_argument("root", nargs="?", default=".", type=Path)
        elif name != "backends":
            sub.add_argument(
                "--root", type=Path, default=".", help="Base directory for input paths"
            )
        if name in {"check", "explain", "trace"}:
            sub.add_argument("paths", nargs="+")
        if name not in {"inspect", "backends"}:
            sub.add_argument(
                "--backend",
                "--dialect",
                default="auto",
                help="auto, a scheme, or an explicit mode (see backends)",
            )
        output = sub.add_mutually_exclusive_group()
        output.add_argument("--json", action="store_true", help="Print one JSON array")
        output.add_argument("--jsonl", action="store_true", help="Print one JSON value per line")
        if name in {"walk", "filter", "check"}:
            output.add_argument(
                "-0", "--null", action="store_true", help="NUL-terminate output paths"
            )
        if name in {"walk", "filter"}:
            group = sub.add_mutually_exclusive_group()
            group.add_argument(
                "--ignored",
                dest="selection",
                action="store_const",
                const="ignored",
                help="Only ignored paths",
            )
            group.add_argument(
                "--all",
                dest="selection",
                action="store_const",
                const="all",
                help="Both included and ignored paths",
            )
            sub.set_defaults(selection="included")
            sub.add_argument(
                "--include",
                action="append",
                default=[],
                metavar="GLOB",
                help="Match a basename (repeatable)",
            )
        if name == "walk":
            sub.add_argument(
                "--directories", action="store_true", help="List directories instead of files"
            )
        if name == "filter":
            sub.add_argument("--read0", action="store_true", help="Read NUL-delimited paths")
    if not argv or argv[0] not in {*_COMMANDS, "-h", "--help", "--version"}:
        argv = ["walk", *argv]
    return parser.parse_args(argv)


def _config(mode: str) -> PolicyConfig:
    if mode in get_args(WorkspaceScheme):
        mode += "-portable"
    settings: dict[str, object] = {"mode": mode}
    if mode in {"git-native", "git-prefer-native"}:
        settings["allow-subdirectory"] = True
    try:
        return load_policy_config(settings)
    except ValidationError as error:
        raise ValueError(f"Invalid backend {mode!r}. Run 'igw backends' for choices.") from error


def _stdin(read0: bool) -> Iterator[str]:
    if not read0:
        for line in sys.stdin:
            if path := line.removesuffix("\n"):
                yield path
        return
    pending = bytearray()
    while block := os.read(sys.stdin.fileno(), 65536):
        parts = block.split(b"\0")
        pending.extend(parts[0])
        for part in parts[1:]:
            if pending:
                yield os.fsdecode(bytes(pending))
            pending = bytearray(part)
    if pending:
        yield os.fsdecode(bytes(pending))


def _filter(policy: IgnorePolicy, paths: Iterator[str], selection: WalkSelection) -> Iterator[str]:
    # Preserve the caller's spelling, order and duplicates while batching client calls.
    while batch := list(islice(paths, 256)):
        for path, decision in zip(batch, policy.explain_many(batch), strict=True):
            if selection == "all" or decision.ignored_for_walk == (selection == "ignored"):
                yield path


def _paths(policy: IgnorePolicy, args: Namespace) -> Iterator[str]:
    if args.command == "filter":
        yield from _filter(policy, _stdin(args.read0), args.selection)
    elif args.command == "check":
        for path, decision in zip(args.paths, policy.iter_explain(args.paths), strict=True):
            if decision.ignored:
                yield path
    else:
        for row in IgnoreWalker(policy).walk(selection=args.selection):
            parent = args.root / row.directory.relative_to(policy.root)
            for name in row.dir_names if args.directories else row.file_names:
                yield str(parent / name)


def _describe(decision: IgnoreDecision, backend: str) -> str:
    source = decision.source or "-"
    if decision.line is not None:
        source += f":{decision.line}"
    return "\n".join(
        [
            str(decision.path),
            f"  Backend    {backend}",
            f"  Ignored    {'yes' if decision.ignored else 'no'}",
            f"  Membership {decision.membership or 'unknown'}",
            f"  Walk       {'ignored' if decision.ignored_for_walk else 'included'}",
            f"  Source     {source}",
            f"  Pattern    {decision.pattern or '-'}",
            f"  Reason     {decision.reason or '-'}",
            *(f"  {issue.code}  {issue.message}" for issue in decision.diagnostics),
        ]
    )


def _diagnostics(args: Namespace, emit: Callable[[object, str], None]) -> int:
    status = 0
    if args.command == "backends":
        for item in inspect_workspace(".").backends:
            mode = item.config.mode
            if mode == item.scheme:
                continue
            client = item.client or "-"
            state = "available" if item.available else "missing"
            emit(
                dict(mode=mode, available=item.available, client=item.client),
                f"{mode:24} {state:10} {client}",
            )
    elif args.command == "inspect":
        for ws in inspect_workspace(args.root).workspaces:
            emit(
                dict(scheme=ws.scheme, root=ws.root, marker=ws.marker), f"{ws.scheme}  {ws.marker}"
            )
    elif args.command == "doctor":
        result = check_policy(args.root, _config(args.backend))
        backend = result.selection.backend if isinstance(result, PolicyReady) else args.backend
        diagnostics = result.diagnostics
        state = "ready" if result.available else "unavailable"
        emit(
            dict(
                backend=backend,
                available=result.available,
                diagnostics=[asdict(d) for d in diagnostics],
            ),
            "\n".join([f"{backend}  {state}", *(f"{d.code}  {d.message}" for d in diagnostics)]),
        )
        status = 0 if result.available else 1
    return status


def _query(args: Namespace, emit: Callable[[object, str], None]) -> int:
    status = 0
    selected = _config(args.backend).select(args.root)
    if selected.fallback_reason:
        print(f"Using {selected.backend} ({selected.fallback_reason})", file=sys.stderr)
    policy = selected.policy
    if args.command in {"explain", "trace"}:
        for path in args.paths:
            trace = policy.trace(path) if args.command == "trace" else None
            decision = trace.decision if trace else policy.explain(path)
            record = asdict(decision)
            record.update(backend=selected.backend, ignored_for_walk=decision.ignored_for_walk)
            text = _describe(decision, selected.backend)
            if trace:
                record.update(matches=[asdict(m) for m in trace.matches], complete=trace.complete)
                for match in trace.matches:
                    text += (
                        f"\n  {'*' if match.effective else '-'} {match.source}:"
                        f"{match.line or '?'}  {match.pattern}"
                    )
                if not trace.complete:
                    text += "\n  Incomplete trace"
            emit(record, text)
    else:
        status = int(args.command == "check")
        for path in _paths(policy, args):
            if args.include and not any(fnmatchcase(Path(path).name, g) for g in args.include):
                continue
            emit(path, path)
            status = 0
    return status


def _run(args: Namespace) -> int:
    records: list[object] = []

    def emit(value: object, text: str) -> None:
        if args.json:
            records.append(value)
        elif args.jsonl:
            print(json.dumps(value, default=str))
        elif args.null:
            sys.stdout.buffer.write(os.fsencode(text) + b"\0")
        else:
            print(text)

    if args.command in {"inspect", "doctor", "backends"}:
        status = _diagnostics(args, emit)
    else:
        status = _query(args, emit)
    if args.json:
        print(json.dumps(records, default=str))
    return status


def main(argv: Sequence[str] | None = None) -> int:
    """Run a CLI command and return its process exit status."""
    args = _parse(sys.argv[1:] if argv is None else argv)
    try:
        status = _run(args)
        sys.stdout.flush()
        return status
    except BrokenPipeError:
        # Prevent another failed flush at interpreter shutdown.
        with open(os.devnull, "w") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        return 0
    except WorkspaceDiscoveryError as error:
        print(f"{error} Try --backend git-portable or run 'igw backends'.", file=sys.stderr)
    except (IgnoreError, OSError, ValueError) as error:
        print(f"igw: {error}", file=sys.stderr)
    return 2
