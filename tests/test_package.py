"""Smoke tests verifying the NetOpsAI package foundation and distribution metadata."""

from __future__ import annotations

from importlib.metadata import version

import netops_ai


def test_package_import_and_version_match() -> None:
    """Verify netops_ai imports cleanly and matches installed distribution metadata."""
    assert isinstance(netops_ai.__version__, str)
    assert netops_ai.__version__ != ""
    assert version("netops-ai") == netops_ai.__version__
