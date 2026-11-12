"""Copies the marks and the program to places that outlive this disk: a folder on another physical drive, and the
"yedek" branch of the program's own private GitHub repository, every version kept. Map pictures and caches are
left out, they download again; so is hoyolab.json, a sign-in cookie that should not sit in more places than needed.
The user does not use OneDrive, so it is not a target (2026-11-13)."""
import ctypes
import json
import os
import shutil
import time
from pathlib import Path

from updater import git

FOLDER_NAME = "VelShin Yedek"
DAILY_KEEP = 60  # days of dated copies of the marks
PROGRAM_SKIP = {"data", "__pycache__", "progress.json", "hoyolab.json", "appsample-found.json"}
DRIVE_FIXED = 3
MIN_FREE = 1 << 30
BRANCH = "yedek"
GIT_FOLDER = Path("data") / "yedek-git"  # a clone of just the marks, apart from the program's own files
README = """VelShin yedeği

İşaretler ayrıca GitHub'daki gizli VelShin deposunun "yedek" dalında; oradaki her kayıt bir önceki hali saklar.

progress.json        İşaretlerin, ayarların ve rotan (en son hali).
isaretler/           Her günün kopyası; bir gün yanlışlıkla bir şey silinirse oradan geri dönülür.
program/             Programın kendisi.

Yeni bir bilgisayarda:
1. Python'u kur (python.org), sonra program klasörünü istediğin yere kopyala.
2. progress.json'u program klasörünün içine koy.
3. Program klasöründe: python -m pip install -r requirements.txt
4. baslat.bat ile aç. Harita resimleri ilk açılışta kendiliğinden iner.
5. HoYoLAB girişini (hoyolab.json) güvenlik için yedeklemiyorum; sayfadan yeniden giriş yap.
"""


def targets(root):
    """Backup folders: the first other fixed drive with room, never the program's own drive."""
    found = []
    own = Path(root).resolve().drive.upper()
    kernel = ctypes.windll.kernel32
    for letter in "DEFGHIJKLMNOPQRSTUVWXYZ":
        drive = f"{letter}:"
        if drive == own or kernel.GetDriveTypeW(f"{drive}\\") != DRIVE_FIXED:
            continue
        try:
            if shutil.disk_usage(f"{drive}\\").free > MIN_FREE:
                found.append(Path(f"{drive}\\") / FOLDER_NAME)
                break
        except OSError:
            continue
    return found


def copy_atomic(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    shutil.copyfile(source, temp)
    os.replace(temp, target)


def mirror_progress(root, progress_file):
    """Returns the folders the marks reached."""
    reached = []
    for folder in targets(root):
        try:
            copy_atomic(progress_file, folder / "progress.json")
            copy_atomic(progress_file, folder / "isaretler" / f"progress-{time.strftime('%Y-%m-%d')}.json")
            for old in sorted((folder / "isaretler").glob("progress-????-??-??.json"))[:-DAILY_KEEP]:
                old.unlink(missing_ok=True)
            note = folder / "OKU.txt"
            if not note.exists() or note.read_text(encoding="utf8") != README:
                note.write_text(README, encoding="utf8")
            reached.append(str(folder))
        except OSError:
            continue
    return reached


def push_marks(root, progress_file):
    """Commits the marks to the yedek branch and pushes them. Returns True when GitHub has the latest."""
    root = Path(root)
    repo = root / GIT_FOLDER
    try:
        if not (repo / ".git").exists():
            url = git(root, "remote", "get-url", "origin")
            repo.mkdir(parents=True, exist_ok=True)
            git(repo, "init", "--quiet", "-b", BRANCH)
            git(repo, "remote", "add", "origin", url)
            try:  # continuing on another computer: its history goes on
                git(repo, "fetch", "--quiet", "origin", BRANCH)
                git(repo, "reset", "--quiet", f"origin/{BRANCH}")
            except OSError:
                pass  # the first backup
        shutil.copyfile(progress_file, repo / "progress.json")
        git(repo, "add", "progress.json")
        if git(repo, "status", "--porcelain"):
            count = len(json.loads((repo / "progress.json").read_text(encoding="utf8")).get("collected", []))
            git(repo, "commit", "--quiet", "-m", f"İşaretler: {count} nokta")
        git(repo, "push", "--quiet", "-u", "origin", BRANCH)
        return True
    except (OSError, ValueError):
        return False


def mirror_program(root):
    """Copies the program's files that changed since the last copy."""
    root = Path(root)
    for folder in targets(root):
        try:
            for path in root.rglob("*"):
                relative = path.relative_to(root)
                if relative.parts[0] in PROGRAM_SKIP or "__pycache__" in relative.parts or not path.is_file() or path.suffix == ".tmp":
                    continue
                target = folder / "program" / relative
                if target.exists() and target.stat().st_size == path.stat().st_size and target.stat().st_mtime >= path.stat().st_mtime:
                    continue
                copy_atomic(path, target)
                os.utime(target, (path.stat().st_atime, path.stat().st_mtime))
        except OSError:
            continue
