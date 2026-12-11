"""Финално изчистване на helper скриптовете."""

import subprocess
from pathlib import Path

root = Path(__file__).resolve().parent

subprocess.run(["git", "rm", "--cached", "--ignore-unmatch", "_push2.py"], cwd=root, capture_output=True)
(root / "_push2.py").unlink(missing_ok=True)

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
        "Remove last helper script",
    ],
    cwd=root,
    check=True,
)
r = subprocess.run(["git", "push", "origin", "main"], cwd=root, capture_output=True, text=True)
print(r.stdout, r.stderr)
print("--- status ---")
print(subprocess.run(["git", "status", "--short"], cwd=root, capture_output=True, text=True).stdout)
print("--- files ---")
print(sorted(p.name for p in root.glob("_*.py")))
