"""Owner-run live smoke (deselected by default): uv run pytest -m live
Sends ONLY the original synthetic fixture to the local Ollama model."""
import json
import os

import pytest

from manuscriptlab.cli import main

pytestmark = pytest.mark.live


def test_live_synthetic_smoke(tmp_path):
    model = os.environ.get("MANUSCRIPTLAB_SMOKE_MODEL", "gpt-oss:20b")
    code = main(["doctor", "--model", model, "--smoke", "--out", str(tmp_path / "smoke")])
    m = json.loads((tmp_path / "smoke/manifest.json").read_text())
    assert code in (0, 2), m.get("error")
    assert m["input"]["sha256_before"] == m["input"]["sha256_after"]
    assert m["editorial"]["simulated"] is False
