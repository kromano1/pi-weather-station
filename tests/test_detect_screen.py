"""detect-screen: the screen suggested from the I2C bus and the kernel's screens."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "detect-screen"
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")

GRID = """     0  1  2  3  4  5  6  7  8  9  a  b  c  d  e  f
00:                         -- -- -- -- -- -- -- --
10: -- -- -- -- {14} -- -- -- -- -- -- -- -- -- -- --
20: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --
30: -- -- -- -- -- -- -- -- -- -- -- -- {3c} -- -- --
40: -- -- -- -- -- -- -- -- {48} -- -- -- -- -- -- --
50: {50} -- -- -- -- -- -- -- -- -- -- -- -- -- -- --
60: -- -- -- -- -- -- -- -- -- -- -- -- -- -- -- --
70: {70} -- -- -- -- -- -- {77}
"""


def run(tmp_path, found=(), screens=(), i2c=True):
    bin_ = tmp_path / "bin"
    bin_.mkdir(exist_ok=True)
    cells = {a: (a if a in found else "--") for a in ("14", "3c", "48", "50", "70", "77")}
    grid = GRID
    for a, cell in cells.items():
        grid = grid.replace("{" + a + "}", cell)
    (tmp_path / "grid").write_text(grid)
    tool = bin_ / "i2cdetect"
    tool.write_text(f"#!/bin/sh\ncat {tmp_path / 'grid'}\n")
    tool.chmod(0o755)
    drm = tmp_path / "drm"
    shutil.rmtree(drm, ignore_errors=True)
    drm.mkdir()
    for name, state in screens:
        (drm / f"card1-{name}").mkdir()
        (drm / f"card1-{name}" / "status").write_text(state + "\n")
    dev = tmp_path / "i2c-1"
    if i2c:
        dev.touch()
    elif dev.exists():
        dev.unlink()
    env = dict(os.environ, PATH=f"{bin_}:{os.environ['PATH']}", DRM_DIR=str(drm), I2C_DEV=str(dev))
    out = subprocess.run(["bash", str(SCRIPT), "--env"], env=env, capture_output=True, text=True, check=True).stdout
    got = dict(line.split("=", 1) for line in out.splitlines())
    human = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, check=True).stdout
    return got, human


def test_rainbow_hat_wins_over_a_monitor(tmp_path):
    got, human = run(tmp_path, ("70", "77"), [("HDMI-A-1", "connected")])
    assert got["DETECTED_TYPE"] == "rainbowhat" and "Rainbow HAT" in human


def test_inky_oled_and_touchscreen(tmp_path):
    assert run(tmp_path, ("50",))[0]["DETECTED_TYPE"] == "inky"
    assert run(tmp_path, ("14",))[0]["DETECTED_TYPE"] == "waveshare213"
    got, human = run(tmp_path, ("3c", "48"))
    assert (got["DETECTED_TYPE"], got["DETECTED_OLED_ADDRESS"]) == ("oled", "0x3C") and "sh1106" in human
    got, _ = run(tmp_path, (), [("HDMI-A-1", "disconnected"), ("DSI-1", "connected")])
    assert got["DETECTED_TYPE"] == "kiosk" and "touchscreen" in got["DETECTED_NOTE"]


def test_nothing_found_or_i2c_off(tmp_path):
    got, human = run(tmp_path)
    assert got["DETECTED_TYPE"] == "" and "Display HAT Mini" in human
    got, human = run(tmp_path, ("70",), i2c=False)
    assert got["DETECTED_TYPE"] == "" and got["DETECTED_I2C"] == "0" and "I2C is off" in human
