"""Изтрива helper скриптовете от repo-то и push-ва."""

import subprocess
from pathlib import Path

root = Path(__file__).resolve().parent

for name in ("_push.py", "_commit.py", "_cleanup.py", "_check.py", "_serve.py", "_fix_admin.py"):
    subprocess.run(["git", "rm", "--cached", "--ignore-unmatch", name], cwd=root, capture_output=True)
    (root / name).unlink(missing_ok=True)

subprocess.run(["git", "add", "-A"], cwd=root, check=True)
subprocess.run(
    [
        "git",
        "-c",
        "user.name=Dobrich Events",
        "-c",
        "user.email=dev@example.com",
        "commit",
        "-m",
        "Remove temporary helper scripts",
    ],
    cwd=root,
    check=True,
)
r = subprocess.run(["git", "push", "origin", "main"], cwd=root, capture_output=True, text=True)
print(r.stdout, r.stderr)
print(subprocess.run(["git", "status", "--short"], cwd=root, capture_output=True, text=True).stdout)
