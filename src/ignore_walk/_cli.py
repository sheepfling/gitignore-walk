"""Command-line interface to workspace discovery, traversal and rule queries."""

from __future__ import annotations

import json
import os
import sys
from argparse import REMAINDER, ArgumentParser, Namespace, RawDescriptionHelpFormatter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import asdict
from fnmatch import fnmatchcase
from importlib.metadata import version
from pathlib import Path
from types import MappingProxyType
from typing import Final, get_args

from pydantic import ValidationError

from ignore_walk import IgnoreDecision, IgnoreError, IgnorePolicy, IgnoreWalker, TrackingSelection
from ignore_walk.diagnostics import PolicyReady, check_policy, inspect_workspace
from ignore_walk.discovery import WORKSPACE_MARKER_NAMES, WorkspaceDiscoveryError, WorkspaceScheme
from ignore_walk.selection import Execution, PolicyConfig, load_policy_config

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


def _output_options(parser: ArgumentParser, *, paths: bool) -> None:
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="Print one JSON array")
    output.add_argument("--jsonl", action="store_true", help="Stream one JSON value per line")
    if paths:
        output.add_argument("-0", "--null", action="store_true", help="NUL-terminate output paths")


def _selection_options(parser: ArgumentParser, *, check: bool = False) -> None:
    group = parser.add_mutually_exclusive_group()
    for choice in get_args(TrackingSelection):
        group.add_argument(
            f"--{choice}",
            dest="selection",
            action="store_const",
            const=choice,
            help={
                "tracked": "Versioned files, including ignored matches",
                "untracked": "Unversioned files, including ignored matches",
                "tracked-ignored": "Versioned files matching ignore rules",
            }[choice],
        )
    if check:
        return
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


def _parse(argv: Sequence[str]) -> Namespace:
    prog = "ignore-walk" if Path(sys.argv[0]).stem == "ignore-walk" else "igw"
    common = ArgumentParser(prog=prog, add_help=False, allow_abbrev=False)
    backend = common.add_mutually_exclusive_group()
    backend.add_argument("--backend", help="Backend mode, e.g. git-native (default: auto)")
    backend.add_argument(
        "--dialect", help="Force a scheme, e.g. git or mercurial (default: portable rules)"
    )
    strategy = common.add_mutually_exclusive_group()
    for mode in get_args(Execution):
        strategy.add_argument(
            f"--{mode}",
            dest="execution",
            action="store_const",
            const=mode,
            help={
                "portable": "Match local rules without a client",
                "native": "Require the native client",
                "prefer-native": "Use portable rules if the client is missing",
            }[mode],
        )
    strategy.add_argument(
        "--require-membership",
        action="store_true",
        help="Fail on unknown file tracking status (auto only)",
    )
    parser = ArgumentParser(
        prog=prog,
        parents=[common],
        allow_abbrev=False,
        formatter_class=RawDescriptionHelpFormatter,
        description="List included files under ROOT or the current directory. "
        "Detect the workspace automatically.",
        epilog="""Examples:
  igw src --include '*.py' --exclude 'test_*'
  igw . --ignored
  igw --tracked-ignored
  git ls-files -z | igw filter --read0 --tracked-ignored --jsonl
  find src -type f -print0 | igw filter --read0 -0
  igw --dialect git --portable .
  igw explain build/output.log
  igw doctor

See 'igw walk --help' for listing options and 'igw backends' for available modes.""",
    )
    _selection_options(parser)
    _output_options(parser, paths=True)
    parser.add_argument("--version", action="version", version=version("ignore-walk"))
    parser.set_defaults(include=(), exclude=(), null=False, selection=None, directories=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in _COMMANDS.items():
        sub = commands.add_parser(
            name,
            help=help_text,
            description=help_text,
            allow_abbrev=False,
            parents=[common] if name not in {"inspect", "backends"} else [],
        )
        _output_options(sub, paths=name in {"walk", "filter", "check"})
        if name in {"walk", "inspect", "doctor"}:
            sub.add_argument(
                "root",
                nargs="?",
                default=".",
                type=Path,
                help="Starting directory (default: current directory)",
            )
        elif name != "backends":
            sub.add_argument(
                "--root", type=Path, default=".", help="Base directory for input paths"
            )
        if name in {"check", "explain", "trace"}:
            sub.add_argument("paths", nargs="+", help="Paths relative to --root")
        if name in {"walk", "filter", "check"}:
            _selection_options(sub, check=name == "check")
        if name in {"walk", "filter"}:
            sub.set_defaults(selection="included")
            sub.add_argument(
                "--include-metadata",
                action="store_true",
                help="Allow VCS metadata such as .git in results",
            )
            sub.add_argument(
                "--include",
                action="append",
                default=[],
                metavar="GLOB",
                help="Match a basename (repeatable)",
            )
            sub.add_argument(
                "--exclude",
                action="append",
                default=[],
                metavar="GLOB",
                help="Omit matching basenames even if included (repeatable)",
            )
        if name == "walk":
            sub.add_argument(
                "--directories", action="store_true", help="List directories instead of files"
            )
        if name == "filter":
            sub.add_argument(
                "--read0", action="store_true", help="Read NUL-delimited input instead of lines"
            )
    # Let argparse consume option values before deciding whether a command was omitted.
    prefix = ArgumentParser(prog=prog, parents=[common], add_help=False, allow_abbrev=False)
    _selection_options(prefix)
    _output_options(prefix, paths=True)
    prefix.add_argument("rest", nargs=REMAINDER)
    leading, unknown = prefix.parse_known_args(argv)
    if not unknown and leading.rest and leading.rest[0] in _COMMANDS:
        command, *tail = leading.rest
        argv = [command, *argv[: -len(leading.rest)], *tail]
    elif not argv or argv[0] not in {"-h", "--help", "--version"}:
        argv = ["walk", *argv]
    args = parser.parse_args(argv)
    args.tracking = args.selection if args.selection in get_args(TrackingSelection) else None
    if args.tracking:
        if args.directories:
            parser.error("Tracking selections apply to files. Omit --directories.")
        if args.execution or (args.backend or args.dialect or "auto") != "auto":
            parser.error(
                "Tracking selections require automatic membership. Omit the explicit evaluator."
            )
        args.require_membership = True
    return args


def _config(args: Namespace) -> PolicyConfig:
    mode: str = args.backend or args.dialect or "auto"
    settings: dict[str, object] = {}
    if mode == "auto":
        if args.require_membership:
            settings["membership"] = "require-membership"
        elif args.execution:
            settings["execution"] = args.execution
    elif args.require_membership:
        raise ValueError("Use --require-membership with auto. Omit the backend and dialect.")
    elif mode in get_args(WorkspaceScheme):
        mode += "-" + (args.execution or "portable")
    elif args.execution:
        raise ValueError("Choose a bare dialect with an execution flag or a complete backend mode.")
    settings["mode"] = mode
    if mode in {"git-native", "git-prefer-native"}:
        settings["allow-subdirectory"] = True
    try:
        return load_policy_config(settings)
    except ValidationError as error:
        raise ValueError(f"Invalid backend {mode!r}. Run 'igw backends' for choices.") from error


def _stdin(read0: bool) -> Iterator[list[str]]:
    # A read can split a path, including a multibyte character. Decode only complete records.
    separator = b"\0" if read0 else b"\n"
    pending = bytearray()
    while block := os.read(sys.stdin.fileno(), 65536):
        pending.extend(block)
        if separator not in block:
            continue
        *records, pending = pending.split(separator)
        yield [
            os.fsdecode(bytes(record))
            for raw in records
            if (record := raw if read0 else raw.removesuffix(b"\r"))
        ]
    if pending:
        yield [os.fsdecode(bytes(pending))]


def _paths(policy: IgnorePolicy, args: Namespace) -> Iterator[str]:
    if args.command == "check":
        for path, decision in zip(args.paths, policy.iter_explain(args.paths), strict=True):
            matched = (
                decision.matches_tracking(args.tracking) if args.tracking else decision.ignored
            )
            if matched:
                yield path
        return
    excluded = () if args.include_metadata else WORKSPACE_MARKER_NAMES
    if args.command == "filter":
        for batch in _stdin(args.read0):
            if excluded:
                batch = [
                    p
                    for p in batch
                    if excluded.isdisjoint(policy.resolve_target(p).relative_to(policy.root).parts)
                ]
            if not batch:
                continue
            for path, decision in zip(batch, policy.iter_explain(batch), strict=True):
                if args.tracking:
                    if decision.matches_tracking(args.tracking):
                        yield path
                elif args.selection == "all" or decision.ignored_for_walk == (
                    args.selection == "ignored"
                ):
                    yield path
            sys.stdout.flush()
    else:
        output_root = Path(args.root).expanduser()
        for row in IgnoreWalker(policy).walk(selection=args.selection, exclude_names=excluded):
            parent = output_root / row.directory.relative_to(policy.root)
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
        markers = inspect_workspace(args.root).workspaces
        if not markers and not (args.json or args.jsonl):
            print(
                "No workspace markers found. Try 'igw doctor' or choose --dialect.", file=sys.stderr
            )
        for ws in markers:
            emit(
                dict(scheme=ws.scheme, root=ws.root, marker=ws.marker), f"{ws.scheme}  {ws.marker}"
            )
    elif args.command == "doctor":
        result = check_policy(args.root, _config(args))
        backend = (
            result.selection.backend
            if isinstance(result, PolicyReady)
            else (args.backend or args.dialect or "auto")
        )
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
    selected = _config(args).select(args.root)
    if selected.fallback_reason:
        print(f"Using {selected.backend} ({selected.fallback_reason})", file=sys.stderr)
    policy = selected.policy
    if args.command in {"explain", "trace"}:
        for path in args.paths:
            trace = policy.trace(path) if args.command == "trace" else None
            decision = trace.decision if trace else policy.explain(path)
            record = asdict(decision)
            record.update(
                backend=selected.backend,
                ignored_for_walk=decision.ignored_for_walk,
                tracked_ignored=decision.tracked_ignored,
            )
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
            if any(fnmatchcase(Path(path).name, g) for g in args.exclude):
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
    except IgnoreError as error:
        print(f"igw: {error}", file=sys.stderr)
        print(
            "Check the workspace with 'igw doctor' and client availability with 'igw backends'.",
            file=sys.stderr,
        )
    except (OSError, ValueError) as error:
        print(f"igw: {error}", file=sys.stderr)
    return 2
