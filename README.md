<div align="center">

# Velshin

**Real-time computer-vision in-game map overlay, Akasha build analyzer, 1-click artifact optimizer & exploration route planner for Genshin Impact.**

[![Latest Release](https://img.shields.io/github/v/release/VelduX/Velshin?include_prereleases&style=flat-square&color=d3bc8e&label=Release)](https://github.com/VelduX/Velshin/releases)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-3d4859?style=flat-square)](https://github.com/VelduX/Velshin/releases)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3d4859?style=flat-square)](https://www.python.org/)
[![Zero Injection](https://img.shields.io/badge/Method-Zero%20Injection%20(OpenCV)-4c956c?style=flat-square)](#safety--transparency)
[![License](https://img.shields.io/badge/License-MIT-3d4859?style=flat-square)](LICENSE)

[Screenshots](#screenshots) · [Features](#key-features) · [Quick Start](#quick-start) · [Download](https://github.com/VelduX/Velshin/releases/latest) · [Feedback & Issues](https://github.com/VelduX/Velshin/issues)

<br>

![Velshin In-Game Overlay](docs/screenshots/hero-overlay.jpg)

</div>

---

> [!NOTE]
> ### Safety & Transparency
> Velshin **does not read game memory**, **does not inject DLLs**, **does not modify game files**, and **does not sniff network packets**. It works purely through OpenCV screen capture matching of the minimap and opened world map, rendering transparent Win32 layered windows on top of the game. Even so, it is a third-party companion tool. Use at your own discretion.

## Screenshots

| World Map (`M`) Overlay & Filters | Minimap Pins, Guide Bubble & Photo Cards |
| :---: | :---: |
| ![World Map Overlay & Filters](docs/screenshots/world-map-filters.jpg) | ![Minimap & Guide Card](docs/screenshots/minimap-card.jpg) |

| In-Game Settings Menu (`9`) | Companion Interactive Map & Filters |
| :---: | :---: |
| ![In-Game Settings](docs/screenshots/ingame-settings.jpg) | ![Companion Interactive Map](docs/screenshots/companion-map.jpg) |

## Key Features

- **55 Hz Hybrid Position Tracking (Surface, Underground & Separate Maps):** Camera view-cone de-blending, keyframe-anchored `phaseCorrelate` smoothing, RootSIFT + FLANN KD-Tree instant global relocation, and 8-direction map-border protection covering Teyvat's surface, city zoom ramps, 300+ underground layers, deserts, and separate maps (Enkanomiya, The Chasm, Sea of Bygone Eras, Ancient Sacred Mountain, etc.).
- **In-Game Minimap & World Map (`M`) Overlay:** Per-pixel circular-feathered minimap overlay via Win32 `UpdateLayeredWindow`, plus SIFT and Optical Flow world map pins with smart clustering, an interactive category filter panel (without map-zoom conflicts), and left/right click actions.
- **Builds, Akasha Top % & 1-Click Team-Buff Optimizer:** Automatically detects your Genshin UID from the screen watermark (or enter it manually), fetches live Enka.Network and Akasha.cv leaderboard rankings, compares weapons and main stats, and runs a vectorized 1-click Build Optimizer across your entire artifact pool (Enka + HoYoLAB + GOOD JSON + 15-second passive Fast Bag Scan) with selectable team buffs (Bennett, Furina, Kazuha, Xilonen, Zhongli, Chevreuse, Nahida).
- **100% Passive Live In-Game Artifact RV%/CV Overlay:** Uses Windows' built-in WinRT OCR (zero memory access, zero synthetic input) to display real-time Akasha Roll Value (RV%), Crit Value (CV), +20 potential, side-by-side Compare deltas, and best-matching character upgrades while browsing your Bag (`B`) or Character Artifact Switch screen.
- **Auto Chest & Oculus Detection:** Detects chest interaction prompts and uses dual-signal oculus detection (left-side *"Obtained"* pickup toast icon plus minimap white star disappearance verification).
- **Smart Exploration Route Planner:** Teleport-aware 2-opt / Or-opt route optimization with a dotted minimap guide trail and live distance/direction bubble.
- **Community Photo Cards & Video Guides:** Pulls pin notes, photos, and embedded YouTube guides from AppSample and HoYoLAB directly inside the overlay without stealing game focus.
- **System Tray, Alt-Tab Auto-Hide & Auto-Updater:** Runs cleanly in the Windows System Tray, hides all in-game overlays immediately when you Alt-Tab out, and checks GitHub Releases for one-click updates while preserving your `progress.json` and `data/`.
- **Language Options:** Full English and Turkish language support, other languages will be added.

## Quick Start

1. Download **`Velshin.zip`** from [**Releases**](https://github.com/VelduX/Velshin/releases/latest) and extract it to a folder *(keep `Velshin.exe` and `_internal` in the same folder)*.
2. Double-click `Velshin.exe` and approve the Windows UAC prompt *(required so global hotkeys work while Genshin Impact runs elevated)*.
3. On first launch, official map data and tracking mosaics download automatically *(takes about 1 minute)*.
4. Run Genshin Impact in **Borderless Windowed** or **Windowed** mode.

> **Tip:** Velshin lives in the **Windows System Tray** (bottom-right). Left-click the tray icon to open the companion web map and settings window; right-click to toggle the overlay, check for updates, restart, or exit. Closing the companion window keeps the in-game overlay running.

## Default In-Game Hotkeys

Every hotkey can be rebound inside the in-game settings (`9`) or the companion window (**Settings > Key bindings**), making it 60%/65% keyboard friendly:

| Key | Action |
| --- | --- |
| `9` | Toggle in-game settings menu *(or hold `Alt` and click `⚙` beside the minimap)* |
| `H` | Mark collected / Confirm prompt |
| `N` | Skip current route stop |
| `K` | Undo last mark |
| `6` | Open photo/video card for nearby or active pin |
| `7` | Follow / unfollow nearest pin |
| `8` | Toggle in-game overlay on / off |

- **On the opened World Map (`M`):** **Left-click** a pin to view its photo/video card; **Right-click** to mark it collected *(right-click again to undo)*. Use the **Filters** button at the top-left to toggle enemies, ores, specialties, materials, and more.
- **Move UI elements:** Hold `Alt` in-game to drag the guide bubble or `⚙` button anywhere on screen.
- **Show on stream:** Can be enabled in settings to make overlays visible to OBS/Discord capture *(off by default on every launch for privacy)*.

## Optional HoYoLAB & AppSample Import

- **HoYoLAB:** Copy `hoyolab.example.json` to `hoyolab.json` and fill in your UID and cookie fields to sync official pins and exploration stats from the Account tab. *Never share your `hoyolab.json` file.*
- **AppSample:** Follow the **Import from AppSample** guide inside the Account tab to import existing markers in bulk.

## Feedback & Bug Reports

Velshin is actively developed and community feedback helps a lot:
- Found a tracking issue in a specific region or a UI bug? [**Open a Bug Report**](https://github.com/VelduX/Velshin/issues/new?template=bug_report.md).
- Have an idea or feature request? [**Submit a Feature Request**](https://github.com/VelduX/Velshin/issues/new?template=feature_request.md).

## Running & Building from Source

Requirements: **Windows 10/11**, **Python 3.11+**.

```bash
python -m pip install -r requirements.txt
python src/sync_map.py
python src/build_mosaic.py
start.bat
```

Or launch directly with `python app.py`.

To build the portable `Velshin.exe` + `Velshin.zip` package:

```bash
python -m pip install pyinstaller
python build_exe.py
```

## License

Released under the [MIT License](LICENSE). Genshin Impact and all related assets are trademarks of HoYoverse / Cognosphere.
