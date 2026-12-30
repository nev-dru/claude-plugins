"""Tests that one system alone can run."""

import sys

import pytest

runs_a_check = pytest.mark.skipif(
    sys.platform != "darwin", reason="a lesson's checks run only in the sandbox macOS has"
)
