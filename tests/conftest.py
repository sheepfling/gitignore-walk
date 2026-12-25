"""Options shared by local and hosted policy tests."""

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    """Require real client comparisons when running the full backend matrix."""
    parser.addoption(
        "--require-vcs",
        action="store_true",
        help="Fail missing client comparisons in the execution matrix.",
    )
