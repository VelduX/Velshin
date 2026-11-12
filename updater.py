"""Updates a copy cloned from GitHub: fetches, and fast-forwards when the copy has no changes of its own.

The repository is private, so git signs in with each person's own GitHub account (Git Credential Manager); no token
is kept here. A copy that is not a git clone, or that has local edits, is left alone. The running program notices
the new files and asks for a restart."""
import subprocess
import sys
from pathlib import Path

GIT_TIMEOUT = 60


def git(root, *arguments):
    result = subprocess.run(["git", *arguments], cwd=root, capture_output=True, text=True, timeout=GIT_TIMEOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise OSError(result.stderr.strip() or f"git {arguments[0]} failed")
    return result.stdout.strip()


def update(root):
    """Returns True when new code was pulled."""
    root = Path(root)
    if not (root / ".git").exists():
        return False
    try:
        git(root, "fetch", "--quiet")
        if int(git(root, "rev-list", "--count", "HEAD..@{u}")) == 0:
            return False
        if git(root, "status", "--porcelain", "--untracked-files=no"):  # edited here: never overwrite
            return False
        before = git(root, "rev-parse", "HEAD")
        git(root, "pull", "--ff-only", "--quiet")
        if git(root, "diff", "--name-only", before, "HEAD", "--", "requirements.txt"):
            subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "-r", str(root / "requirements.txt")],
                           cwd=root, timeout=600, creationflags=subprocess.CREATE_NO_WINDOW)
        return True
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False
