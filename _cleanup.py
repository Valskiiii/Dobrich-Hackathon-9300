"""Изчиства временните файлове и показва git статуса."""

import subprocess
from pathlib import Path

root = Path(__file__).resolve().parent
for name in ("_check.py", "_serve.py", "_fix_admin.py"):
    f = root / name
    if f.exists():
        f.unlink()
        print("изтрит:", name)

print()
print(subprocess.run(["git", "status", "--short"], cwd=root, capture_output=True, text=True).stdout)
