"""Run all tests, each in its own process, several at a time:  python tests/run.py [filter]"""
import os
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(ROOT))


def names(suite):
    for t in suite:
        if isinstance(t, unittest.TestSuite):
            yield from names(t)
        else:
            yield t.id()


def run(name):
    t = time.time()
    try:
        r = subprocess.run([sys.executable, "-m", "unittest", name], cwd=ROOT, capture_output=True, text=True,
                           timeout=60)
        ok, out = r.returncode == 0, r.stderr
    except subprocess.TimeoutExpired:
        ok, out = False, "timed out after 60 s"
    return name, ok, out, time.time() - t


if __name__ == "__main__":
    want = sys.argv[1] if len(sys.argv) > 1 else ""
    todo = [n for n in names(unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT)))
            if want in n]
    t0, failed = time.time(), 0
    with ThreadPoolExecutor(max(2, min(6, (os.cpu_count() or 4) // 2))) as pool:
        for name, ok, out, took in pool.map(run, todo):
            print(f"{'ok  ' if ok else 'FAIL'} {took:5.1f}s  {name}", flush=True)
            if not ok:
                failed += 1
                print(out)
    print(f"{len(todo) - failed} of {len(todo)} passed in {time.time() - t0:.0f} s")
    sys.exit(bool(failed) or not todo)
