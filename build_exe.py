"""Builds a clean, source-free portable Velshin.exe package in dist/Velshin/ and dist/Velshin.zip.

Usage:
    python build_exe.py
"""
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STAGE_BASE = ROOT / "build" / "stage"
STAGE_DIR = STAGE_BASE / "Velshin"
DIST_DIR = ROOT / "dist" / "Velshin"
ZIP_PATH = ROOT / "dist" / "Velshin.zip"

HIDDEN_IMPORTS = [
    "paths", "server", "tracker", "overlay", "panels", "bubble", "hotkeys",
    "route", "appsample", "sync_map", "build_mosaic", "wheelguard", "sounds",
    "i18n", "updater", "tray", "version", "akasha", "artifact_scan", "optimizer",
    "genshin", "mss", "cv2", "numpy", "PIL",
    "PIL.Image", "PIL.ImageDraw", "PIL.ImageFilter", "PIL.ImageFont", "tkinter",
]

EXCLUDES = [
    "matplotlib", "pandas", "seaborn", "flask", "Flask", "sqlalchemy", "SQLAlchemy",
    "werkzeug", "Werkzeug", "jinja2", "Jinja2", "lxml", "pypdf", "docx",
    "fontTools", "scipy", "pytest", "IPython", "notebook",
]

ADD_DATA = [
    ("web", "web"),
    ("lang", "lang"),
    ("assets", "assets"),
]

FRIEND_README = """Velshin - Kurulum ve Kullanım

1. Klasörün tamamını bir yere çıkar (Velshin.exe ve _internal aynı klasörde kalmalı).
2. Velshin.exe dosyasına çift tıkla ve Windows yönetici onayını kabul et
   (oyun yönetici olarak çalıştığı için tuşların algılanması için gerekir).
3. İlk açılışta harita verileri ve mozaikler otomatik iner (~1 dakika sürer).
4. Velshin sağ alttaki Sistem Tepsisinde (System Tray) çalışır:
   - Tepsi ikonuna sol tık: Büyük harita / ayar penceresini açar (kapatınca overlay kapanmaz).
   - Tepsi ikonuna sağ tık: Katman, güncelleme ve Çıkış menüsü.
5. Oyunu Kenarlıksız Pencere (Borderless Windowed) modunda çalıştır.

Oyun içi kısayollar (varsayılan):
  9             : Oyun içi ayarlar (Alt basılı tutup tıkla; minimap yanındaki ⚙ ikonu da açar)
  H             : İşaretle / Aldım
  N             : Rotada atla
  K             : Son işareti geri al
  6             : Nokta fotoğraf / video kartı
  7             : Noktayı takip et
  8             : Katmanı aç / kapat

Notlar:
- Yeni sürümler GitHub Releases üzerinden otomatik bildirilir ve tek tıkla (ilerlemen silinmeden) güncellenir.
- Belleğe dokunmaz, enjeksiyon yapmaz; sadece ekrandaki minimap'i okur.
- İlerleme progress.json dosyasında saklanır, günlük yedekler data/backups içindedir.
"""


def main():
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name", "Velshin",
        "--distpath", str(STAGE_BASE),
        "--paths", str(ROOT / "src"),
        "--icon", str(ROOT / "assets" / "app.ico"),
    ]
    for src, dst in ADD_DATA:
        cmd += ["--add-data", f"{ROOT / src};{dst}"]
    for mod in HIDDEN_IMPORTS:
        cmd += ["--hidden-import", mod]
    for mod in EXCLUDES:
        cmd += ["--exclude-module", mod]
    cmd.append(str(ROOT / "app.py"))

    print("Running PyInstaller...")
    subprocess.run(cmd, cwd=ROOT, check=True)

    # Drop a clean friend-facing readme & example hoyolab config (never personal data!)
    (STAGE_DIR / "OKU.txt").write_text(FRIEND_README, encoding="utf8")
    shutil.copyfile(ROOT / "hoyolab.example.json", STAGE_DIR / "hoyolab.example.json")

    # Package as portable ZIP ready to send to friends
    ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)
    if ZIP_PATH.exists():
        ZIP_PATH.unlink()
    print(f"Creating {ZIP_PATH.name}...")
    with zipfile.ZipFile(ZIP_PATH, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for file_path in sorted(STAGE_DIR.rglob("*")):
            if file_path.is_file():
                archive.write(file_path, Path("Velshin") / file_path.relative_to(STAGE_DIR))

    # Sync dist/Velshin if it is not currently open
    synced = False
    try:
        if DIST_DIR.exists():
            shutil.rmtree(DIST_DIR)
        shutil.copytree(STAGE_DIR, DIST_DIR)
        synced = True
    except OSError:
        print("Not: dist/Velshin şu an açık olduğu için kopyalanmadı; güncel sürüm dist/Velshin.zip içinde hazır.")

    size_mb = ZIP_PATH.stat().st_size / (1024 * 1024)
    if synced:
        print(f"Hazır: {DIST_DIR / 'Velshin.exe'}")
    print(f"ZIP:   {ZIP_PATH} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
