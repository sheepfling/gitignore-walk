"""Run the same verification steps locally and in CI."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from argparse import ArgumentParser
from collections.abc import Mapping, Sequence
from pathlib import Path
from shutil import which
from tempfile import TemporaryDirectory, gettempdir
from typing import Final

from gitignore_walk.environment import EnvVar

_DEFAULT_PYTHON_VERSIONS: Final[tuple[str, ...]] = ("3.10", "3.11", "3.12", "3.13", "3.14", "3.15")
_DEFAULT_LINUX_DOCKER_VERSIONS: Final[tuple[str, ...]] = ("3.10", "3.12", "3.14", "3.15")


def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def project_src() -> Path:
    return project_root() / "src"


def is_windows() -> bool:
    return os.name == "nt"


def _writable_temp_root(environment: Mapping[str, str]) -> Path:
    candidates: list[Path] = []
    if os.name == "nt":
        user_profile = environment.get(EnvVar.USERPROFILE)
        if user_profile:
            candidates.append(Path(user_profile) / "AppData" / "Local" / "Temp")
        local_app_data = environment.get(EnvVar.LOCALAPPDATA)
        if local_app_data:
            candidates.append(Path(local_app_data) / "Temp")
    for variable in (EnvVar.TMPDIR, EnvVar.TEMP, EnvVar.TMP):
        value = environment.get(variable)
        if value:
            candidates.append(Path(value))
    candidates.append(Path(gettempdir()))

    for candidate in dict.fromkeys(path.resolve() for path in candidates):
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=candidate) as temporary:
                Path(temporary, "probe").write_text("", encoding="utf-8")
        except OSError:
            continue
        return candidate
    raise RuntimeError("no writable temporary directory is available")


def main(argv: Sequence[str] | None = None) -> int:
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("test", help="run the test suite")

    matrix_command = commands.add_parser(
        "matrix", help="run tests on locally installed Python versions"
    )
    matrix_command.add_argument(
        "--versions", nargs="+", default=_DEFAULT_PYTHON_VERSIONS, metavar="MAJOR.MINOR"
    )

    local_command = commands.add_parser(
        "local",
        help="run Windows interpreter and Linux Docker matrices available on this machine",
    )
    local_command.add_argument(
        "--windows-versions",
        nargs="+",
        default=_DEFAULT_PYTHON_VERSIONS,
        metavar="MAJOR.MINOR",
    )
    local_command.add_argument(
        "--linux-versions",
        nargs="+",
        default=_DEFAULT_LINUX_DOCKER_VERSIONS,
        metavar="MAJOR.MINOR",
    )
    local_command.add_argument("--skip-windows", action="store_true")
    local_command.add_argument("--skip-linux", action="store_true")

    commands.add_parser("quality", help="run lint, format, and strict type checks")
    commands.add_parser("package", help="build and validate the wheel and source archive")

    commands.add_parser("all", help="run tests, quality checks, and package validation")
    arguments = parser.parse_args(argv)
    names = (EnvVar.TEMP, EnvVar.TMP) if is_windows() else (EnvVar.TEMP, EnvVar.TMP, EnvVar.TMPDIR)
    previous = {name: os.environ.get(name) for name in names}
    try:
        temp_root = _writable_temp_root(os.environ)
        for name in names:
            os.environ[name] = str(temp_root)
        work_dir = temp_root / "gitignore-walk-ci"
        if arguments.command == "test":
            return _test(sys.executable, work_dir)
        if arguments.command == "matrix":
            return _matrix(arguments.versions, work_dir)
        if arguments.command == "local":
            return _local(
                work_dir=work_dir,
                windows_versions=arguments.windows_versions,
                linux_versions=arguments.linux_versions,
                skip_windows=arguments.skip_windows,
                skip_linux=arguments.skip_linux,
            )
        if arguments.command == "quality":
            return _quality()
        if arguments.command == "package":
            return _package(work_dir)
        if arguments.command == "all":
            result = _test(sys.executable, work_dir)
            if result:
                return result
            result = _quality()
            if result:
                return result
            result = _package(work_dir)
            if result:
                return result
            return 0
    except (OSError, RuntimeError, ValueError) as error:
        print(f"CI verification failed: {error}", file=sys.stderr)
        return 1
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
    return 2


def _test(python: str, work_dir: Path) -> int:
    version = _python_version(python)
    basetemp = work_dir / f"pytest-{version}"
    basetemp.parent.mkdir(parents=True, exist_ok=True)
    environment = _environment_with_source()
    print(f"Running pytest on Python {version}", flush=True)
    return _run(
        [
            python,
            "-m",
            "pytest",
            "tests",
            "-q",
            "--basetemp",
            str(basetemp),
        ],
        label=f"pytest on Python {version}",
        environment=environment,
    )


def _matrix(versions: Sequence[str], work_dir: Path) -> int:
    for version in versions:
        python = _find_python(version)
        result = _test(python, work_dir)
        if result:
            print(f"Python {version} failed with exit code {result}", file=sys.stderr)
            return result
    return 0


def _local(
    *,
    work_dir: Path,
    windows_versions: Sequence[str],
    linux_versions: Sequence[str],
    skip_windows: bool,
    skip_linux: bool,
) -> int:
    if skip_windows and skip_linux:
        raise ValueError("at least one local platform must be selected")

    if not skip_windows:
        if os.name != "nt":
            print("Skipping Windows matrix: run this command on Windows to test Windows.")
        else:
            for version in windows_versions:
                base_python = _find_python(version)
                python = _prepare_windows_test_environment(base_python, version, work_dir)
                result = _test(python, work_dir)
                if result:
                    print(
                        f"Windows Python {version} failed with exit code {result}",
                        file=sys.stderr,
                    )
                    return result

    if not skip_linux:
        docker = which("docker")
        if not docker:
            raise RuntimeError(
                "Docker is required for the Linux matrix; pass --skip-linux to omit it"
            )
        for version in linux_versions:
            result = _docker_linux_matrix(docker, version)
            if result:
                print(
                    f"Linux Docker Python {version} failed with exit code {result}",
                    file=sys.stderr,
                )
                return result
    return 0


def _prepare_windows_test_environment(base_python: str, version: str, work_dir: Path) -> str:
    """Create and provision a reusable isolated pytest venv for one Windows interpreter."""
    environment = work_dir / "local-venvs" / version
    python = environment / "Scripts" / "python.exe"
    if not python.is_file():
        result = _run([base_python, "-m", "venv", str(environment)])
        if result:
            raise RuntimeError(f"could not create the local Python {version} environment")
    if _python_version(str(python)) != version:
        raise RuntimeError(f"the local Python {version} environment has a different interpreter")
    result = _run(
        [
            str(python),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "pytest>=8.3",
        ]
    )
    if result:
        raise RuntimeError(f"could not install pytest for Python {version}")
    return str(python)


def _docker_linux_matrix(docker: str, version: str) -> int:
    commands = [
        "set -eu",
        f"export {EnvVar.DEBIAN_FRONTEND}=noninteractive",
        "apt-get update -qq",
        "apt-get install -y -qq git libatomic1 >/dev/null",
        (
            "python -m pip install --disable-pip-version-check "
            "-e '.[dev]' >/tmp/gitignore-walk-pip.log"
        ),
        "python -m scripts.ci test",
    ]
    if version == "3.12":
        commands.extend(
            [
                "python -m scripts.ci quality",
                "python -m scripts.ci package",
            ]
        )
    script = " && ".join(commands)
    mount = f"type=bind,source={project_root()},target=/work"
    return _run(
        [
            docker,
            "run",
            "--rm",
            "--mount",
            mount,
            "-w",
            "/work",
            f"python:{version}-slim",
            "sh",
            "-lc",
            script,
        ]
    )


def _find_python(version: str) -> str:
    current_version = f"{sys.version_info.major}.{sys.version_info.minor}"
    if version == current_version:
        return sys.executable

    candidates = [f"python{version}", f"python{version.replace('.', '')}"]
    for candidate in candidates:
        executable = which(candidate)
        if executable and _python_version(executable) == version:
            return executable

    uv = which("uv")
    if uv:
        root = project_root()
        environment = os.environ.copy()
        environment.setdefault(EnvVar.UV_CACHE_DIR, str(root / ".uv-cache-gitignorewalk"))
        result = subprocess.run(
            [uv, "python", "find", version],
            cwd=root,
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            executable = result.stdout.strip().splitlines()[-1]
            if _python_version(executable) == version:
                return executable

    raise RuntimeError(
        f"CPython {version} was not found. Install it, put python{version} on PATH, "
        "or install uv and run `uv python install <version>`."
    )


def _quality() -> int:
    pyright = [sys.executable, "-m", "pyright", "--pythonpath", sys.executable]
    checks = {
        "Ruff lint": [sys.executable, "-m", "ruff", "check", "."],
        "Ruff format": [sys.executable, "-m", "ruff", "format", "--check", "."],
        "Pyright": pyright,
        "Public API type completeness": [*pyright, "--verifytypes", "gitignore_walk"],
        "Markdown style (rumdl)": ["rumdl", "check", "."],
    }
    # The pinned mdrepo development tool requires Python 3.11 or newer.
    if sys.version_info >= (3, 11):
        checks["Markdown repository policy (mdrepo)"] = [
            sys.executable,
            "-m",
            "mdrepo",
            "check",
            ".",
        ]
    for label, command in checks.items():
        result = _run(command, label=label)
        if result:
            return result
    return 0


def _package(work_dir: Path) -> int:
    work_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="package-", dir=work_dir) as temporary:
        artifact_dir = Path(temporary)
        result = _run(
            [
                sys.executable,
                "-m",
                "build",
                "--no-isolation",
                "--outdir",
                str(artifact_dir),
            ],
            label="Build wheel and source archive",
        )
        if result:
            return result

        artifacts = sorted(artifact_dir.glob("*.whl")) + sorted(artifact_dir.glob("*.tar.gz"))
        if len(artifacts) != 2:
            raise RuntimeError(f"expected one wheel and one source archive, found {artifacts}")

        result = _run(
            [sys.executable, "-m", "twine", "check", *(str(p) for p in artifacts)],
            label="Twine metadata validation",
        )
        if result:
            return result

        wheel = next(path for path in artifacts if path.suffix == ".whl")
        install_dir = artifact_dir / "site-packages"
        result = _run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--no-deps",
                "--target",
                str(install_dir),
                str(wheel),
            ],
            label="Install built wheel into isolated target",
        )
        if result:
            return result

        environment = os.environ.copy()
        environment.pop(EnvVar.PYTHONPATH, None)
        environment.pop(EnvVar.PYTHONHOME, None)
        environment[EnvVar.PYTHONPATH] = str(install_dir)
        smoke = (
            "import gitignore_walk; "
            "path = gitignore_walk.__file__; "
            "assert any(part.casefold() == 'site-packages' "
            "for part in __import__('pathlib').Path(path).parts), path; "
            "print(path)"
        )
        return _run(
            [sys.executable, "-c", smoke],
            label="Import installed wheel",
            cwd=artifact_dir,
            environment=environment,
        )


def _python_version(python: str) -> str:
    result = subprocess.run(
        [python, "-c", "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"],
        cwd=project_root(),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"could not run {python}")
    return result.stdout.strip()


def _environment_with_source() -> dict[str, str]:
    environment = os.environ.copy()
    source = str(project_src())
    previous = environment.get(EnvVar.PYTHONPATH)
    environment[EnvVar.PYTHONPATH] = source + os.pathsep + previous if previous else source
    return environment


def _run(
    command: Sequence[str],
    *,
    label: str | None = None,
    cwd: Path | None = None,
    environment: Mapping[str, str] | None = None,
) -> int:
    printable_command = subprocess.list2cmdline(command) if is_windows() else shlex.join(command)
    step = label or printable_command
    print(f"\n==> {step}", flush=True)
    print("+ " + printable_command, flush=True)
    try:
        result = subprocess.run(
            command,
            cwd=project_root() if cwd is None else cwd,
            env=environment,
            check=False,
        )
    except OSError as error:
        print(f"FAILED: {step} (could not start command: {error})", file=sys.stderr, flush=True)
        return 1
    if result.returncode:
        print(f"FAILED: {step} (exit {result.returncode})", file=sys.stderr, flush=True)
    else:
        print(f"PASSED: {step}", flush=True)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
