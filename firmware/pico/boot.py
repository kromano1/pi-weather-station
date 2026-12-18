# Pi Weather Station - Lite node: firmware-update safety net.
#
# MicroPython runs boot.py before main.py on every start. After a firmware update
# (ota.py writes ota-pending.json and restarts), this checks the new firmware:
#  - it must import cleanly (catches a broken or incomplete file straight away), and
#  - main.py must finish a wake within a few starts (it then removes ota-pending.json).
# If not, the previous files (kept as .bak) and version are put back, so a bad update
# never needs the Pico brought indoors. Firmware updates never replace this file.
import json
import os
import sys

PENDING = "ota-pending.json"
ROLLED_BACK = "ota-rolled-back.json"
MAX_STARTS = 3
CHECK_IMPORTS = ("mqtt_lite", "ota", "webui", "main")


def _exists(path):
    try:
        os.stat(path)
        return True
    except OSError:
        return False


def rollback(pending, why):
    missing = []
    for name in pending.get("files", []):
        if "/" in name or not name.endswith(".py"):
            continue
        if not _exists(name + ".bak"):
            if name != "boot.py":   # boot.py is new with the update: nothing to put back
                missing.append(name)
            continue
        try:
            os.remove(name)
        except OSError:
            pass
        os.rename(name + ".bak", name)
    if missing:   # the backups were deleted (e.g. by a file sync): say what's still new
        why += "; no backup of " + ", ".join(missing)
    old = str(pending.get("old_version", "0.0.0"))
    with open("version.txt", "w") as f:
        f.write(old)
    with open(ROLLED_BACK, "w") as f:
        json.dump({"version": str(pending.get("version", "")), "restored": old, "why": why[:120]}, f)
    os.remove(PENDING)
    print("Firmware update rolled back to", old, "-", why)


def check():
    try:
        with open(PENDING) as f:
            pending = json.load(f)
    except (OSError, ValueError):
        return
    starts = int(pending.get("starts", 0)) + 1
    if starts > MAX_STARTS:
        rollback(pending, "it didn't finish a wake in %d starts" % MAX_STARTS)
        return
    pending["starts"] = starts
    with open(PENDING, "w") as f:
        json.dump(pending, f)
    if starts == 1:   # first start on the new firmware: does it even load?
        for mod in CHECK_IMPORTS:
            try:
                __import__(mod)
            except Exception as e:
                rollback(pending, "%s.py didn't load: %s" % (mod, e))
                break
        for mod in CHECK_IMPORTS:
            sys.modules.pop(mod, None)
        try:
            import gc
            gc.collect()
        except ImportError:
            pass


try:
    check()
except Exception as e:   # the safety net must never stop the node from starting
    print("boot.py:", e)
