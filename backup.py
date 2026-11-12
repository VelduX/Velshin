"""Copies the marks and the program to places that outlive this disk: a folder on another physical drive, and the
OneDrive folder, which goes to the cloud whenever OneDrive runs signed in. Map pictures and caches are left out,
they download again; so is hoyolab.json, a sign-in cookie that should not sit in more places than needed."""
import ctypes
import os
import shutil
import time
from pathlib import Path

FOLDER_NAME = "VelShin Yedek"
DAILY_KEEP = 60  # days of dated copies of the marks
PROGRAM_SKIP = {"data", "__pycache__", "progress.json", "hoyolab.json", "appsample-found.json"}
DRIVE_FIXED = 3
MIN_FREE = 1 << 30
README = """VelShin yedeği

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
    """Backup folders: the first other fixed drive with room, then OneDrive. None of them on the program's own drive."""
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
    cloud = os.environ.get("OneDrive")
    if cloud and Path(cloud).is_dir():
        found.append(Path(cloud) / FOLDER_NAME)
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
            if not (folder / "OKU.txt").exists():
                (folder / "OKU.txt").write_text(README, encoding="utf8")
            reached.append(str(folder))
        except OSError:
            continue
    return reached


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
