"""Updates Velshin automatically:
- Git clones (dev mode): fetches and fast-forwards when there are no local edits.
- Packaged EXE (portable release): checks GitHub Releases API, downloads Velshin.zip, and
  replaces Velshin.exe + _internal cleanly while preserving progress.json, hoyolab.json and data/.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import paths
import version

GIT_TIMEOUT = 60
RELEASE_API = f"https://api.github.com/repos/{version.GITHUB_REPO}/releases/latest"
RELEASE_HEADERS = {
    "User-Agent": f"Velshin/{version.VERSION}",
    "Accept": "application/vnd.github+json",
}
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def git(root, *arguments):
    result = subprocess.run(["git", *arguments], cwd=root, capture_output=True, text=True, timeout=GIT_TIMEOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode:
        raise OSError(result.stderr.strip() or f"git {arguments[0]} failed")
    return result.stdout.strip()


def parse_version(tag):
    """Converts 'v1.2.3' or '1.2.3-beta' into a comparable integer tuple (1, 2, 3)."""
    nums = [int(n) for n in re.findall(r"\d+", str(tag or ""))]
    return tuple(nums[:4]) if nums else (0,)


def is_newer(latest_tag, current=version.VERSION):
    return parse_version(latest_tag) > parse_version(current)


def check_release():
    """Queries GitHub Releases for a newer version. Returns a status dict (never raises)."""
    info = {
        "current": version.VERSION,
        "latest": version.VERSION,
        "available": False,
        "assetUrl": "",
        "pageUrl": f"https://github.com/{version.GITHUB_REPO}/releases",
        "notes": "",
        "frozen": paths.FROZEN,
    }
    try:
        req = urllib.request.Request(RELEASE_API, headers=RELEASE_HEADERS)
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.load(resp)
        tag = str(data.get("tag_name") or "").strip()
        if not tag:
            return info
        latest = tag.lstrip("vV")
        assets = data.get("assets") or []
        asset = next((a for a in assets if str(a.get("name", "")).lower() == version.RELEASE_ASSET.lower()), None)
        if not asset:
            asset = next((a for a in assets if str(a.get("name", "")).lower().endswith(".zip")), None)
        info["latest"] = latest
        info["pageUrl"] = data.get("html_url") or info["pageUrl"]
        info["notes"] = (data.get("body") or "")[:400]
        info["assetUrl"] = asset.get("browser_download_url", "") if asset else ""
        info["available"] = is_newer(latest, version.VERSION) and bool(info["assetUrl"])
    except (OSError, ValueError, KeyError, urllib.error.URLError) as error:
        info["error"] = str(error)
    return info


def install_release(asset_url, root=None):
    """Downloads Velshin.zip from GitHub Releases and spawns a handoff script that updates
    Velshin.exe + _internal after the current process exits. User data is never touched."""
    if not paths.FROZEN or not asset_url:
        return False
    root = Path(root or paths.USER_DIR).resolve()
    stage = root / "data" / "update_tmp"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True, exist_ok=True)
    zip_path = stage / "Velshin.zip"
    extract_dir = stage / "extracted"

    req = urllib.request.Request(asset_url, headers={"User-Agent": f"Velshin/{version.VERSION}"})
    with urllib.request.urlopen(req, timeout=180) as resp, open(zip_path, "wb") as out:
        shutil.copyfileobj(resp, out, length=1 << 16)

    with zipfile.ZipFile(zip_path, "r") as archive:
        archive.extractall(extract_dir)

    # Support both Velshin/Velshin.exe and top-level Velshin.exe inside the archive
    exe_hit = next((p for p in extract_dir.rglob("*.exe") if p.name.lower() == "velshin.exe"), None)
    if not exe_hit:
        shutil.rmtree(stage, ignore_errors=True)
        raise RuntimeError("İndirilen pakette Velshin.exe bulunamadı.")
    src_dir = exe_hit.parent

    script = stage / "apply_update.cmd"
    # Uses robocopy for _internal and copy /Y for top-level files; preserves progress.json, hoyolab.json, data/
    script.write_text(
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        f"set \"SRC={src_dir}\"\r\n"
        f"set \"DST={root}\"\r\n"
        "for /L %%i in (1,1,30) do (\r\n"
        "  tasklist /FI \"IMAGENAME eq Velshin.exe\" 2>nul | find /I \"Velshin.exe\" >nul\r\n"
        "  if errorlevel 1 goto :apply\r\n"
        "  ping -n 2 127.0.0.1 >nul\r\n"
        ")\r\n"
        ":apply\r\n"
        "copy /Y \"%SRC%\\Velshin.exe\" \"%DST%\\Velshin.exe\" >nul\r\n"
        "if exist \"%SRC%\\_internal\" robocopy \"%SRC%\\_internal\" \"%DST%\\_internal\" /MIR /NFL /NDL /NJH /NJS /NC /NS >nul\r\n"
        "if exist \"%SRC%\\OKU.txt\" copy /Y \"%SRC%\\OKU.txt\" \"%DST%\\OKU.txt\" >nul\r\n"
        "if exist \"%SRC%\\hoyolab.example.json\" copy /Y \"%SRC%\\hoyolab.example.json\" \"%DST%\\hoyolab.example.json\" >nul\r\n"
        "start \"\" \"%DST%\\Velshin.exe\"\r\n"
        f"rmdir /S /Q \"{stage}\" >nul 2>&1\r\n",
        encoding="utf8",
    )
    subprocess.Popen(
        ["cmd.exe", "/C", str(script)],
        cwd=str(root),
        creationflags=subprocess.CREATE_NO_WINDOW | DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
    )
    return True


def update(root):
    """For git clones (dev mode): pulls new commits. Returns True when new code was pulled."""
    root = Path(root)
    if paths.FROZEN or not (root / ".git").exists():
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
