<div align="center">

# VelShin

**Genshin Impact için gerçek zamanlı oyun içi harita katmanı (overlay), canlı konum takibi ve keşif rota planlayıcısı.**  
*Real-time computer-vision in-game map overlay, live position tracker & exploration route planner for Genshin Impact.*

[![Latest Release](https://img.shields.io/github/v/release/VelduX/Velshin?include_prereleases&style=flat-square&color=d3bc8e&label=Release)](https://github.com/VelduX/Velshin/releases)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-3d4859?style=flat-square)](https://github.com/VelduX/Velshin/releases)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3d4859?style=flat-square)](https://www.python.org/)
[![Zero Injection](https://img.shields.io/badge/Method-Zero%20Injection%20(OpenCV)-4c956c?style=flat-square)](#güvenlik-ve-şeffaflık)
[![License](https://img.shields.io/badge/License-MIT-3d4859?style=flat-square)](LICENSE)

[🇹🇷 Türkçe](#-türkçe) · [🇬🇧 English](#-english) · [⬇️ İndir / Download](https://github.com/VelduX/Velshin/releases/latest) · [💬 Geri Bildirim / Feedback](https://github.com/VelduX/Velshin/issues)

</div>

---

## 🇹🇷 Türkçe

> [!NOTE]
> ### Güvenlik ve Şeffaflık
> VelShin **oyun belleğini okumaz**, **DLL enjekte etmez**, **oyun dosyalarına dokunmaz** ve **ağ paketlerini dinlemez**. Yalnızca ekrandaki minimap ve büyük harita görüntüsünü OpenCV ile eşleştirip oyunun üzerinde şeffaf bir Win32 penceresi çizer. Yine de üçüncü parti bir araçtır; kullanım sorumluluğu kullanıcıya aittir.

### Öne Çıkan Özellikler

- **Canlı Konum Takibi (Yüzey + Yeraltı + Ayrı Haritalar):** Gri-ton + Scharr kenar eşleştirme, hızlı FFT dünya taraması ve harita-sınırı koruması ile Teyvat yüzeyi, şehir zoom geçişleri, 300+ yeraltı katı ve Chasm / Enkanomiya gibi ayrı haritaları takip eder.
- **Oyun İçi Minimap & Büyük Harita Katmanı (`M`):** Win32 `UpdateLayeredWindow` ile dairesel kırpılmış minimap ikonları; büyük haritada SIFT + Optical Flow ile kaydırmaya uyumlu pinler, akıllı kümeleme, kategori filtre paneli ve tek tıkla işaretleme/kart açma.
- **Otomatik Sandık & Oculus Algılama:** Sandık etkileşim ikonu tespiti ve çift sinyalli oculus algılama (sol kenar *"Elde Edildi"* ikonu + minimap beyaz yıldız kaybolma doğrulaması).
- **Akıllı Keşif Rota Planlayıcısı:** Işınlanma maliyetini hesaba katan 2-opt / Or-opt rota optimizasyonu, minimapte noktalı yön çizgisi ve adım adım rehber balonu.
- **Fotoğraf Kartları & Video Rehberleri:** AppSample ve HoYoLAB topluluk fotoğrafları, açıklamalar ve oyun odağını bozmadan kart içinde açılan YouTube rehber videoları.
- **Sistem Tepsisi (System Tray) & Otomatik Güncelleme:** Tek monitörde arka planda kalabalık yapmadan sistem tepsisinde çalışır; Alt-Tab yaptığında oyun içi katmanı anında gizler. Yeni sürümler GitHub Releases üzerinden algılanıp `progress.json` ve `data/` verilerine dokunmadan tek tıkla güncellenir.
- **Çift Dil Desteği:** Türkçe ve İngilizce arayüz.

### Hızlı Kurulum (Önerilen — Hazır Paket)

1. [**Releases**](https://github.com/VelduX/Velshin/releases/latest) sayfasından `VelShin.zip` dosyasını indir ve bir klasöre çıkar (`VelShin.exe` ile `_internal` aynı klasörde kalmalı).
2. `VelShin.exe` dosyasına çift tıkla ve Windows yönetici onayını kabul et *(Genshin Impact yönetici yetkisiyle çalıştığı için oyun içi kısayolların algılanması adına gerekir)*.
3. İlk açılışta resmi harita verileri ve takip mozaikleri otomatik indirilir *(~1 dakika sürer)*.
4. Oyunu **Kenarlıksız Pencere (Borderless Windowed)** veya **Pencere** modunda aç.

> **İpucu:** VelShin sağ alttaki **Sistem Tepsisinde (System Tray)** çalışır. Tepsi ikonuna sol tıklayarak büyük harita ve ayar penceresini açabilir, sağ tıklayarak katmanı yönetebilir, güncellemeleri denetleyebilir veya çıkış yapabilirsin. Büyük pencereyi kapatsan bile oyun içi katman çalışmaya devam eder.

### Oyun İçi Kısayollar (Varsayılan)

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

- **Büyük haritada (`M`):** İkona **sol tık** fotoğraf kartını açar, **sağ tık** noktayı toplandı işaretler *(tekrar sağ tık geri alır)*. Sol üstteki **Filtreler** düğmesinden sandık/oculus dışındaki tüm kategorileri (mob, maden, çiçek vb.) açıp kapatabilirsin.
- **UI taşıma:** Oyun içinde `Alt` basılı tutup balonu veya `⚙` simgesini istediğin yere sürükle.
- **Yayında göster:** Discord/OBS ekran paylaşımında katmanı göstermek için oyun içi ayarlardan açılabilir *(gizlilik için her açılışta kapalı başlar)*.

### HoYoLAB & AppSample Aktarımı (İsteğe Bağlı)

- **HoYoLAB:** `hoyolab.example.json` dosyasını `hoyolab.json` adıyla kopyalayıp UID ve çerez bilgilerini girerek Hesap sekmesinden oculus/keşif sayılarını çekebilir ve resmi harita işaretlerini aktarabilirsin. *`hoyolab.json` dosyasını asla kimseyle paylaşma.*
- **AppSample:** Ana penceredeki **Hesap > AppSample'dan aktar** adımlarıyla mevcut işaretlerini topluca içeri aktarabilirsin.

### Geri Bildirim & Test

Proje aktif geliştirme aşamasında — özellikle farklı ekran çözünürlükleri, bölgeler (Natlan, Sumeru Çölü, yeraltı mağaraları) ve arayüz deneyimi hakkında geri bildirime açığım!
- Hata veya takılma görürsen [**Hata Bildirimi (Issue)**](https://github.com/VelduX/Velshin/issues/new?template=bug_report.md) açabilirsin.
- Fikir veya özellik isteğin varsa [**Özellik Önerisi**](https://github.com/VelduX/Velshin/issues/new?template=feature_request.md) bırakabilirsin.

### Kaynak Koddan Çalıştırma & Derleme

Gereksinimler: **Windows 10/11**, **Python 3.11+**.

```bash
python -m pip install -r requirements.txt
python sync_map.py
python build_mosaic.py
python app.py
```

Taşınabilir `.exe` + `VelShin.zip` paketi üretmek için:

```bash
python -m pip install pyinstaller
python build_exe.py
```

---

## 🇬🇧 English

> [!NOTE]
> ### Safety & Transparency
> VelShin **does not read game memory**, **does not inject DLLs**, **does not modify game files**, and **does not sniff network packets**. It works purely through OpenCV screen capture matching of the minimap and opened world map, rendering transparent Win32 layered windows on top of the game. Still, it is a third-party companion tool — use at your own discretion.

### Key Features

- **Live Position Tracking (Surface + Underground + Separate Maps):** Grayscale + Scharr edge matching, fast FFT global re-acquisition, and map-border protection covering Teyvat's surface, city zoom ramps, 300+ underground layers, and separate maps (Enkanomiya, The Chasm, Sea of Bygone Eras, Ancient Sacred Mountain, etc.).
- **In-Game Minimap & World Map (`M`) Overlay:** Per-pixel circular-feathered minimap overlay via Win32 `UpdateLayeredWindow`, plus SIFT + Optical Flow world map pins with smart clustering, interactive category filter panel, and left/right click actions.
- **Auto Chest & Oculus Detection:** Detects chest interaction prompts and uses dual-signal oculus detection (left-side *"Obtained"* toast icon + minimap white star pickup confirmation).
- **Smart Exploration Route Planner:** Teleport-aware 2-opt / Or-opt route planner with minimap guide trail and live distance/direction bubble.
- **Community Photo Cards & Video Guides:** Pulls pin notes, photos, and embedded YouTube guides from AppSample and HoYoLAB without stealing game focus.
- **System Tray & Auto-Updater:** Lives cleanly in the Windows System Tray (automatically hides in-game overlays on Alt-Tab) and checks GitHub Releases for one-click updates while preserving your `progress.json` and `data/`.
- **Bilingual UI:** Full Turkish and English interface.

### Quick Start (Recommended — Portable EXE)

1. Download `VelShin.zip` from [**Releases**](https://github.com/VelduX/Velshin/releases/latest) and extract it to a folder (keep `VelShin.exe` and `_internal` together).
2. Double-click `VelShin.exe` and accept the Windows UAC prompt *(required so global hotkeys work while Genshin Impact runs elevated)*.
3. On first launch, official map data and tracking mosaics download automatically *(~1 minute)*.
4. Run Genshin Impact in **Borderless Windowed** or **Windowed** mode.

### Feedback & Contributions

VelShin is actively developed and community feedback is very welcome! If you encounter tracking issues in a specific area or have UI/feature suggestions, please open an issue:
- [**Report a Bug**](https://github.com/VelduX/Velshin/issues/new?template=bug_report.md)
- [**Request a Feature**](https://github.com/VelduX/Velshin/issues/new?template=feature_request.md)

### License

Released under the [MIT License](LICENSE). Genshin Impact and all related assets are trademarks of HoYoverse / Cognosphere.
