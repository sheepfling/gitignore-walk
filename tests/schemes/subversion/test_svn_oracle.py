"""Regression tests for native client output handling."""

from __future__ import annotations

import pytest

from tests.oracles.svn.run import _apr_build_line


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        (
            b"svn, version 1.15.0\n\n   - APR 1.7.6 (compiled with 1.7.6)\n",
            "APR 1.7.6 (compiled with 1.7.6)",
        ),
        (b"   - APR-Util 1.6.6 (compiled with 1.6.5)\n", None),
        (b"svn, version 1.15.0\n", None),
    ],
)
def test_subversion_apr_build_parser(output: bytes, expected: str | None) -> None:
    """Retain the linked APR line when the native client reports it."""
    assert _apr_build_line(output) == expected
