"""Mise en scène du survol 3D (JavaScript) : tests lancés avec Node quand il est installé (c'est le
cas dans la CI)."""
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")


@pytest.mark.skipif(NODE is None, reason="Node absent")
def test_survol_scene():
    script = Path(__file__).with_name("survol_scene.test.mjs")
    run = subprocess.run([NODE, "--test", str(script)], capture_output=True, text=True,
                         encoding="utf-8", timeout=60)
    assert run.returncode == 0, run.stdout[-3000:] + run.stderr[-1000:]
