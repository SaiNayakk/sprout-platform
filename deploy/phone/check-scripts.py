"""Checks the phone scripts without a phone: shell syntax, and that the Python embedded in them
(the <<'PY' heredocs) compiles. Pre-prod never runs these scripts, so CI is their only check."""
import re
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).parent
failed = False
for script in sorted(HERE.rglob("*.sh")):
    text = script.read_text(encoding="utf-8")
    if subprocess.run(["sh", "-n", str(script)]).returncode != 0:
        failed = True
    for n, block in enumerate(re.findall(r"<<'PY'\n(.*?)\nPY\n", text, re.S), 1):
        try:
            compile(block, f"{script.name} (python block {n})", "exec")
        except SyntaxError as e:
            print(f"{script.name}: python block {n}: {e}")
            failed = True
    print(f"checked {script.relative_to(HERE)}")
suite = unittest.defaultTestLoader.discover(str(HERE), pattern="test_*.py")
if not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful():
    failed = True
sys.exit(1 if failed else 0)
