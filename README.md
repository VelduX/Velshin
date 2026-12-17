<div align="center">

# VelShin

**Real-time computer-vision in-game map overlay, live position tracker & exploration route planner for Genshin Impact.**  
*Genshin Impact için gerçek zamanlı oyun içi harita katmanı (overlay), canlı konum takibi ve keşif rota planlayıcısı.*

[![Latest Release](https://img.shields.io/github/v/release/VelduX/Velshin?include_prereleases&style=flat-square&color=d3bc8e&label=Release)](https://github.com/VelduX/Velshin/releases)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-3d4859?style=flat-square)](https://github.com/VelduX/Velshin/releases)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3d4859?style=flat-square)](https://www.python.org/)
[![Zero Injection](https://img.shields.io/badge/Method-Zero%20Injection%20(OpenCV)-4c956c?style=flat-square)](#safety--transparency)
[![License](https://img.shields.io/badge/License-MIT-3d4859?style=flat-square)](LICENSE)

[🇬🇧 English](#-english) · [🇹🇷 Türkçe](#-türkçe) · [🖼️ Screenshots](#screenshots) · [⬇️ Download](https://github.com/VelduX/Velshin/releases/latest) · [💬 Feedback & Issues](https://github.com/VelduX/Velshin/issues)

<br>

![VelShin In-Game Overlay](docs/screenshots/hero-overlay.jpg)

</div>

---

## 🇬🇧 English

> [!NOTE]
> ### Safety & Transparency
> VelShin **does not read game memory**, **does not inject DLLs**, **does not modify game files**, and **does not sniff network packets**. It works purely through OpenCV screen capture matching of the minimap and opened world map, rendering transparent Win32 layered windows on top of the game. Even so, it is a third-party companion tool. Use at your own discretion.

### Screenshots

| World Map (`M`) Overlay & Filters | Minimap Pins, Guide Bubble & Photo Cards |
| :---: | :---: |
| ![World Map Overlay & Filters](docs/screenshots/world-map-filters.jpg) | ![Minimap & Guide Card](docs/screenshots/minimap-card.jpg) |

| In-Game Settings Menu (`9`) | Companion Interactive Map & Filters |
| :---: | :---: |
| ![In-Game Settings](docs/screenshots/ingame-settings.jpg) | ![Companion Interactive Map](docs/screenshots/companion-map.jpg) |

### Key Features

- **Live Position Tracking (Surface + Underground + Separate Maps):** Grayscale + Scharr edge matching, fast FFT global re-acquisition, and map-border protection covering Teyvat's surface, city zoom ramps, 300+ underground layers, desert dunes, and separate maps (Enkanomiya, The Chasm, Sea of Bygone Eras, Ancient Sacred Mountain, etc.).
- **In-Game Minimap & World Map (`M`) Overlay:** Per-pixel circular-feathered minimap overlay via Win32 `UpdateLayeredWindow`, plus SIFT + Optical Flow world map pins with smart clustering, interactive category filter panel (no map-zoom conflict), and left/right click actions.
- **Auto Chest & Oculus Detection:** Detects chest interaction prompts and uses dual-signal oculus detection (left-side *"Obtained"* pickup toast icon + minimap white star disappearance verification).
- **Smart Exploration Route Planner:** Teleport-aware 2-opt / Or-opt route optimization with a dotted minimap guide trail and live distance/direction bubble.
- **Community Photo Cards & Video Guides:** Pulls pin notes, photos, and embedded YouTube guides from AppSample and HoYoLAB directly inside the overlay without stealing game focus.
- **System Tray, Alt-Tab Auto-Hide & Auto-Updater:** Runs cleanly in the Windows System Tray, hides all in-game overlays immediately when you Alt-Tab out, and checks GitHub Releases for one-click updates while preserving your `progress.json` and `data/`.
- **Language Options:** Full English and Turkish language support, other languages will be added.

### Quick Start (Recommended — Portable EXE)

1. Download **`VelShin.zip`** from [**Releases**](https://github.com/VelduX/Velshin/releases/latest) and extract it to a folder *(keep `VelShin.exe` and `_internal` in the same folder)*.
2. Double-click `VelShin.exe` and approve the Windows UAC prompt *(required so global hotkeys work while Genshin Impact runs elevated)*.
3. On first launch, official map data and tracking mosaics download automatically *(takes ~1 minute)*.
4. Run Genshin Impact in **Borderless Windowed** or **Windowed** mode.

> **Tip:** VelShin lives in the **Windows System Tray** (bottom-right). Left-click the tray icon to open the companion web map & settings window; right-click to toggle the overlay, check for updates, restart, or exit. Closing the companion window keeps the in-game overlay running.

### Default In-Game Hotkeys

Every hotkey can be rebound inside the in-game settings (`9`) or the companion window (**Settings > Key bindings**) — 60%/65% keyboard friendly:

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

### Optional HoYoLAB & AppSample Import

- **HoYoLAB:** Copy `hoyolab.example.json` to `hoyolab.json` and fill in your UID and cookie fields to sync official pins and exploration stats from the Account tab. *Never share your `hoyolab.json` file.*
- **AppSample:** Follow the **Import from AppSample** guide inside the Account tab to import existing markers in bulk.

### Feedback & Bug Reports

VelShin is actively developed and community feedback helps a lot!
- Found a tracking issue in a specific region or a UI bug? [**Open a Bug Report**](https://github.com/VelduX/Velshin/issues/new?template=bug_report.md).
- Have an idea or feature request? [**Submit a Feature Request**](https://github.com/VelduX/Velshin/issues/new?template=feature_request.md).

### Running & Building from Source

Requirements: **Windows 10/11**, **Python 3.11+**.

```bash
python -m pip install -r requirements.txt
python sync_map.py
python build_mosaic.py
python app.py
```

To build the portable `VelShin.exe` + `VelShin.zip` package:

```bash
python -m pip install pyinstaller
python build_exe.py
```

### License

Released under the [MIT License](LICENSE). Genshin Impact and all related assets are trademarks of HoYoverse / Cognosphere.

---

## 🇹🇷 Türkçe

> [!NOTE]
> ### Güvenlik ve Şeffaflık
> VelShin **oyun belleğini okumaz**, **DLL enjekte etmez**, **oyun dosyalarına dokunmaz** ve **ağ paketlerini dinlemez**. Yalnızca ekrandaki minimap ve büyük harita görüntüsünü OpenCV ile eşleştirip oyunun üzerinde şeffaf bir Win32 penceresi çizer. Yine de üçüncü parti bir araçtır; kullanım sorumluluğu kullanıcıya aittir.

### Öne Çıkan Özellikler

- **Canlı Konum Takibi (Yüzey + Yeraltı + Ayrı Haritalar):** Gri-ton + Scharr kenar eşleştirme, hızlı FFT dünya taraması ve harita-sınırı / çöl koruması ile Teyvat yüzeyi, şehir zoom geçişleri, 300+ yeraltı katı ve Chasm / Enkanomiya gibi ayrı haritaları takip eder.
- **Oyun İçi Minimap & Büyük Harita Katmanı (`M`):** Win32 `UpdateLayeredWindow` ile dairesel kırpılmış minimap ikonları; büyük haritada SIFT + Optical Flow ile kaydırmaya uyumlu pinler, akıllı kümeleme, kategori filtre paneli ve sağ/sol tık desteği.
- **Otomatik Sandık & Oculus Algılama:** Sandık etkileşim ikonu tespiti ve çift sinyalli oculus algılama (sol kenar *"Elde Edildi"* ikonu + minimap beyaz yıldız kaybolma doğrulaması).
- **Akıllı Keşif Rota Planlayıcısı:** Işınlanma maliyetini hesaba katan 2-opt / Or-opt rota optimizasyonu, minimapte noktalı yön çizgisi ve adım adım rehber balonu.
- **Fotoğraf Kartları & Video Rehberleri:** AppSample ve HoYoLAB topluluk fotoğrafları, açıklamalar ve oyun odağını bozmadan kart içinde açılan YouTube rehber videoları.
- **Sistem Tepsisi (System Tray), Alt-Tab Gizleme & Otomatik Güncelleme:** Arka planda sistem tepsisinde çalışır, Alt-Tab yaptığında oyun içi UI'ı anında gizler. Yeni sürümler GitHub Releases üzerinden algılanıp `progress.json` ve `data/` verilerine dokunmadan tek tıkla güncellenir.

### Hızlı Kurulum (Önerilen — Hazır Paket)

1. [**Releases**](https://github.com/VelduX/Velshin/releases/latest) sayfasından **`VelShin.zip`** dosyasını indir ve bir klasöre çıkar *(`VelShin.exe` ile `_internal` aynı klasörde kalmalı)*.
2. `VelShin.exe` dosyasına çift tıkla ve Windows yönetici onayını kabul et *(Genshin Impact yönetici olarak çalıştığı için oyun içi kısayolların algılanması adına gerekir)*.
3. İlk açılışta resmi harita verileri ve takip mozaikleri otomatik indirilir *(~1 dakika sürer)*.
4. Oyunu **Kenarlıksız Pencere (Borderless Windowed)** veya **Pencere** modunda aç.

> **İpucu:** VelShin sağ alttaki **Sistem Tepsisinde (System Tray)** çalışır. Tepsi ikonuna sol tıklayarak büyük harita ve ayar penceresini açabilir, sağ tıklayarak katmanı yönetebilir, güncellemeleri denetleyebilir veya çıkış yapabilirsin.

### Varsayılan Oyun İçi Kısayollar

Tüm tuşlar oyun içi ayarlardan (`9`) veya ana penceredeki **Ayarlar > Tuş atamaları** bölümünden değiştirilebilir (%60/%65 klavyelerle tam uyumlu):

| Tuş | İşlev |
| --- | --- |
| `9` | Oyun içi ayarlar menüsü *(veya `Alt` + minimap yanındaki `⚙` simgesi)* |
| `H` | İşaretle / Aldım / Soruyu onayla |
| `N` | Rotada atla |
| `K` | Son işareti geri al |
| `6` | Yakındaki veya sıradaki noktanın fotoğraf/video kartı |
| `7` | Noktayı takip et / bırak |
| `8` | Oyun içi katmanı aç / kapat |

- **Büyük haritada (`M`):** İkona **sol tık** fotoğraf kartını açar, **sağ tık** noktayı toplandı işaretler *(tekrar sağ tık geri alır)*. Sol üstteki **Filtreler** düğmesinden mob, maden, çiçek gibi tüm ekstra kategorileri açıp kapatabilirsin.
- **UI taşıma:** Oyun içinde `Alt` basılı tutup balonu veya `⚙` simgesini istediğin yere sürükle.
- **Yayında göster:** Discord/OBS ekran paylaşımında katmanı göstermek için ayarlardan açılabilir *(her açılışta gizlilik için kapalı başlar)*.

### Geri Bildirim & Hata Bildirimi

- Hata veya takılma görürsen [**Hata Bildirimi (Issue)**](https://github.com/VelduX/Velshin/issues/new?template=bug_report.md) açabilirsin.
- Fikir veya özellik isteğin varsa [**Özellik Önerisi**](https://github.com/VelduX/Velshin/issues/new?template=feature_request.md) bırakabilirsin.
