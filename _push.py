"""Изтрива _cleanup.py от repo-то и push-ва."""

import subprocess
from pathlib import Path

root = Path(__file__).resolve().parent

subprocess.run(["git", "rm", "--cached", "_cleanup.py"], cwd=root, check=True)
(root / "_cleanup.py").unlink(missing_ok=True)
(root / "_commit.py").unlink(missing_ok=True)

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
print(subprocess.run(["git", "push", "origin", "main"], cwd=root, capture_output=True, text=True).stdout)
print(subprocess.run(["git", "push", "origin", "main"], cwd=root, capture_output=True, text=True).stderr)
print(subprocess.run(["git", "status", "--short"], cwd=root, capture_output=True, text=True).stdout)
