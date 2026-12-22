"""BPS refuses to start without its own session secret (BPS-340): the old fallback was public in the repo, so anyone
could have signed an admin session cookie with it."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

import main

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("value", [None, "", "   ", "dev-only-change-me"])
def test_no_secret_or_the_old_public_one_is_refused(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("SESSION_SECRET", raising=False)
    else:
        monkeypatch.setenv("SESSION_SECRET", value)
    with pytest.raises(RuntimeError, match="SESSION_SECRET is not set"):
        main.session_secret()


def test_a_set_secret_is_used(monkeypatch):
    monkeypatch.setenv("SESSION_SECRET", "  a-long-random-value  ")
    assert main.session_secret() == "a-long-random-value"


def test_the_app_does_not_start_without_one(tmp_path):
    """Starting the real app (as uvicorn imports it) stops with the message, instead of signing cookies with a known key."""
    env = {k: v for k, v in os.environ.items() if k != "SESSION_SECRET"}
    env["DATABASE_DIR"] = str(tmp_path)
    result = subprocess.run([sys.executable, "-c", "import main"], cwd=ROOT, env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "SESSION_SECRET is not set" in result.stderr
