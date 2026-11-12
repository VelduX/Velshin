# VelShin

Genshin haritasındaki sandık ve oculusları fırçayla toplu işaretlemek ve hesabındaki sayılarla karşılaştırmak için yerel araç. Oyuna dokunmaz: ekran okumaz, bellek okumaz, paket dinlemez.

## Uygulama

Masaüstündeki **VelShin** kısayolu ya da `baslat.bat` programı kendi penceresinde açar; ikisi aynı şeydir. Her açılışta kodun son hali kullanılır, eski sunucu varsa kendiliğinden değiştirilir. Pencereyi kapatınca takip ve katman da kapanır. Çalışırken site `http://127.0.0.1:8765/` adresinden de açılır.

## Başlatma

`baslat.bat` dosyasına çift tıkla. İlk açılışta harita verisini indirir, sonra tarayıcıda `http://127.0.0.1:8765/` adresini açar. Harita verisi bir haftadan eskiyse program açılışta arka planda kendisi yeniler; hemen yenilemek için `python sync_map.py` çalıştır.

## Kurulum ve güncelleme

Kaynak kod gizli bir GitHub deposunda (`VelduX/Velshin`) durur ve yalnızca yedek içindir; kimse davet edilmez, kod paylaşılmaz. Yeni bir bilgisayarda: Python ve [Git](https://git-scm.com/download/win) kur, `git clone https://github.com/VelduX/Velshin.git` (ilk seferde GitHub girişi için tarayıcı açılır), klasörde `python -m pip install -r requirements.txt`, sonra `baslat.bat`. Böyle indirilen kopya açılıştan 20 saniye sonra ve her 6 saatte bir yeni sürüme bakar, varsa indirir ve "Yeni sürüm indirildi" der; yeniden başlatınca geçerli olur. Kopyada elle değiştirilmiş dosya varsa güncelleme ona dokunmaz.

## Yedek

İşaretler `progress.json` dosyasında durur. Her değişiklikten en geç bir dakika sonra başka bir diske (`D:\VelShin Yedek`) kopyalanır, günlük kopyalar 60 gün saklanır. Ayrıca en geç on dakikada bir gizli deponun `yedek` dalına gönderilir; her gönderim ayrı bir sürüm olarak kalır. Yeni bir bilgisayarda `git clone -b yedek https://github.com/VelduX/Velshin.git velshin-yedek` ile indirip içindeki `progress.json`'u program klasörüne koy. Geri yükleme adımları D: yedeğindeki `OKU.txt` dosyasında da var. HoYoLAB girişi (`hoyolab.json`) güvenlik için yedeklenmez.

## Hızlı başlangıç

1. "HoYoLAB'dan çek" ile hesabını al. Bir elementin bütün oculuslarını topladıysan onlar kendiliğinden işaretlenir.
2. Bir bölgede **Rota**'ya bas. Küçük, her zaman üstte duran bir pencere sıradaki noktayı gösterir.
3. Oyunda sandığı açınca **H**. Sandık yerinde yoksa da H, gidemediysen **N** (atla), hata yaptıysan **K** (geri). İşaretleyince yükselen bir çan, atlayınca ya da geri alınca tek kısık nota duyarsın. Boşa basınca ses çıkmaz.

Mini pencere oyun tam ekrandayken görünmeyebilir, o durumda oyunu kenarlıksız pencere moduna al. Tuşlar oyunda çalışmazsa `baslat.bat` dosyasını yönetici olarak aç.

## Harita

Uzaklaşınca noktalar ikonlu ve sayaçlı kümelere dönüşür, sayaç açık nokta sayısını gösterir. Kümeye tıklamak yakınlaştırır. Filtre sekmesinden moblar, toplanabilir eşyalar, madenler, odunlar ve diğer kategoriler açılır; seçimin hatırlanır. Bu ek noktalar ilerleme sayılarına ve rotaya girmez, fırça da onlara dokunmaz. Açtığın ek kategoriler oyundaki minimapte de gri halkalı ikonlarla çizilir; ışınlanma noktaları, heykeller ve zindanlar oyunda zaten göründüğü için çizilmez. Tek tek işaretlemek için noktaya tıkla.

Resmi HoYoLAB haritasındaki işaretleri almak için Hesap sekmesinde **İşaretleri aktar**'a bas.

### AppSample'dan aktarma

genshin-impact-map.appsample.com üzerindeki işaretlerini Hesap sekmesindeki **AppSample'dan aktar** adımlarıyla alabilirsin. Kod yalnızca kendi işaret listeni okuyup `appsample-found.json` dosyasına indirir, dosyada sadece nokta numaraları olur. Program bunları kategori ve konuma göre resmi noktalara çevirir, tekrar aktarmak güvenlidir. İşin bitince dosyayı silebilirsin.

## Canlı konum

Oyun odaktayken program ekrandaki minimap'i okur ve haritada yerini gösterir. Oyun belleğine dokunmaz, tuş göndermez. Yine de üçüncü parti araç sayıldığı için ban riski sıfır değildir.

- Oyunu **pencere** modunda ve 16:9 çözünürlükte çalıştır (Ayarlar > Grafik > Ekran Modu ya da Alt+Enter). Tam ekranda oyun odağı kaybedince kendini küçültür, küçülen oyunun minimap'i okunamaz.
- Oyun içi katman açık noktaları resmi ikonlarıyla minimap'in üstüne çizer, yanına geldiğin noktanın adını alttaki şeritte yazar, rota hedefi minimap dışındaysa kenarda altın ok gösterir. **8** ya da alttaki **Oyun içi katman** kutusuyla açılıp kapanır. Tam ekranda görünmez, pencere modu gerekir.
- Teyvat yüzeyi, şehirlerdeki yakın minimap, mağaralar ve yeraltı katları, Fontaine gölünün altı ve The Chasm: Underground Mines gibi ayrı haritalar desteklenir. Yeraltındayken minimapte yalnızca o katın noktaları çizilir. Katların resmi görüntüleri ilk açılışta arka planda bir kez indirilir (yaklaşık 8 MB, `data/layers`).
- **Büyük harita (M):** Harita açılınca açık noktalar oyunun haritasının üstüne de çizilir; kaydırma ve yakınlaştırma ekrandan okunur, oyuna dokunulmaz. Yüzeyde, yeraltı görünümünde ve ayrı haritalarda çalışır. Uzaklaşınca birbirine çok yakın noktalar tek ikonda toplanır, köşesindeki sayı kaç nokta olduğunu söyler; öne en çok aranan tür (sandık, oculus) çıkar. Yeraltındaki bir katta olan noktaların sol alt köşesinde altın renkli bir aşağı ok bulunur; minimapte de yüzeydeyken aynı ok görünür, balon da "yeraltında" der. Rota hedefi ya da takip edilen nokta altın halkayla gösterilir. Oyun içi ayarlardaki **Büyük haritada** satırı ya da sayfadaki kutu kapatır. Harita kaydırılırken ya da yakınlaştırılırken ikonlar gizlenir ve durunca geri gelir, böylece haritanın gerisinde kalıp kaymazlar; **Kaydırırken gizle** satırı bunu kapatır. Harita ilk kez hiç ipucu olmadan bulunurken birkaç saniye sürebilir. Haritada bir ikona **sol tıkla** fotoğraflı kartı yanında açılır, tekrar tıklayınca kapanır. **Sağ tık** noktayı bulundu işaretler; nokta harita kapanana kadar soluk kalır, yanlışsa bir daha sağ tıkla geri alınır. Sol kenarda, oyunun yakınlaştırma çubuğunun yanındaki **Filtreler** sekmesi kategorileri açar: kategoriye tıklamak hepsini açıp kapatır, oka tıklamak içindeki türleri tek tek gösterir. Buradaki seçim sayfadaki filtrelerle aynıdır. Oyunun sağdan açılan bir paneli (ışınlanma noktası, bölge listesi) açıkken o bölgeye ikon çizilmez ve Filtreler sekmesi gizlenir.
- Menü, büyük harita ve yükleme ekranları konumu değiştirmez, son konum korunur. Elle kaydırınca takip 15 saniye duraklar.
- Işınlanınca önce ışınlanma noktaları denenir, konum genelde hemen bulunur.
- **Yayında göster** açıkken katman Discord ekran paylaşımında görünür. Discord'da oyun penceresini değil, tüm ekranı paylaş.
- Tüm seçenekler **Ayarlar** sekmesinde ve kalıcıdır. **Beni takip et** açılınca harita oyuncuya yakınlaşır, **Oyuncuyu bul** (F) istediğin an oraya götürür. Sol panel ok düğmesiyle ya da P ile kapanır.
- **Otomatik işaretleme:** Oyunun sandık yazısı ekrandayken etkileşim tuşuna basınca sandık doğrudan işaretlenir. Yazı görülmediyse Paimon sorar, işaretleme tuşuyla onaylanır; loot için basıldıysa yok sayılır. **Ayarlar**'dan direkt işaretlemeye alınabilir. Oculus otomatik alma varsayılan olarak kapalıdır, çünkü minimap'te yükseklik yoktur ve oculusun altından geçmek de alınmış sayılırdı. Yanlışsa Geri al tuşuna bas. Bunun için takip yönetici olarak çalışmalıdır: oyun da yönetici olarak çalıştığından, aksi halde Windows tuşları gizler. Uygulama açılırken Windows onayı bu yüzden çıkar.
- Bulmaca ödülü başlangıç noktasından uzaktaysa, ödül sandığının yazısı görülünce Paimon 120 birim içinde yakın zamanda geçtiğin bulmacayı sorar. Aynı soru iki dakika tekrarlanmaz.
- **Oyun içi kart (6):** En yakın noktanın ya da rota hedefinin fotoğrafını ve açıklamasını gösterir. Tekrar basınca, ya da sandığı açınca kapanır. Fotoğraflar ve açıklama varsayılan olarak AppSample'dan gelir (oyuncuların en çok oy verdiği fotoğraflar ve sitenin özeti, İngilizce); orada yoksa HoYoLAB'ınki gösterilir. Hangisinin önce geleceği oyun içi ayarlarda ya da sayfada **Kart görselleri** ile seçilir. Birden çok fotoğraf varsa fotoğrafın sağına tıklamak sonrakini, soluna tıklamak öncekini gösterir; büyük haritada doğrudan, oyunda Alt basılıyken. Oyuncuların yorumlarına eklediği YouTube videoları da (kaldırılmış olanlar hariç) fotoğrafların arasında ▶ işaretiyle durur; ortasına tıklayınca video kartın içinde, fotoğrafın yerinde oynar (sesli, YouTube kontrolleriyle); klavye oyunda kalır. Videonun üstüne gelince sağ üstte çıkan ✕ videoyu durdurup fotoğrafa döner; kart kapanınca video da kapanır. Video açıkken büyük haritanın kaydırması okunmaz, ikonlar son yerinde durur. Kartı kapatmak için sağ üstteki ✕'e ya da yazı kısmına tıkla. AppSample eşleştirmesi haftada bir arka planda yenilenir (`data/appsample_links.json`).
- **Takip et (7):** Balondaki noktayı kilitler. Paimon yönü ve mesafeyi söylemeye devam eder, minimapte halka ve hedefe giden noktalı çizgi kalır. Çizgi düz gider, yol bulmaz. Nokta toplanınca ya da tuşa tekrar basınca biter.
- **Oyun içi ayarlar (1'in solundaki tuş, Türkçe klavyede "):** Alt basılı tutup fareyle tıklanır. Paimon'un balonu Alt basılıyken sol tıkla sürüklenir. **Rota bölgesi** ve **Alt bölge** satırlarıyla (sol tık ileri, sağ tık geri) bölgeyi seçip **Rotayı başlat**'a basarsın; menü açılınca bulunduğun yer seçili gelir. Rota varken aynı satır **Rotayı bitir** olur. Rota hedefine minimapte noktalı çizgi çekilir.
- Tuşlar **Ayarlar > Tuş atamaları** bölümünden ya da oyun içi ayarlardaki **Tuş atamaları** sayfasından değiştirilir (satıra tıkla, tuşa bas; Esc ya da sağ tık vazgeçer). Varsayılanlar H (işaretle), N (atla), K (geri al), 6 (kart), 7 (takip), 8 (katmanı aç/kapat), 1'in solundaki tuş (ayarlar). Minimap'in sağındaki dişli düğmesi de menüyü açar; Alt basılıyken tıkla, sürükleyerek yerini değiştir. Hepsi Teyvat'ta oyunun boş bıraktığı tuşlar. Sadece oyun öndeyken çalışırlar; Bin Yıldız Diyarı'ndayken ayarlar tuşu dışındakiler susar.
- **Balon** işaretleri, rotayı ve gezerken yakındaki yeni noktaları yön ve mesafeyle gösterir. Yeri, mesafesi ve her bölümü **Ayarlar**'dan değiştirilir. Balonda konuşan karakter oyun içi ayarlardaki **Karakter** satırından ya da sayfadan seçilir (Paimon ve bütün oynanabilir karakterler; yüzler seçildikçe `data/faces` klasörüne küçük resim olarak iner).
- **Dil:** Menüler, balon ve sayfa Türkçe ya da İngilizce olabilir; oyun içi ayarlarda **Dil** satırından ya da sayfadan seçilir. Nokta adları HoYoLAB'dan, kart açıklamaları AppSample'dan İngilizce gelir.
- Mini pencere ikinci ekran varsa orada açılır.
- Rota yokken H sana en yakın açık noktayı işaretler. Rota başlatırken konumun biliniyorsa rota oradan başlar.
- Konum bulunamazsa son minimap görüntüsü `data/last_minimap.png` dosyasına kaydedilir.

Konum için gereken paketler: `python -m pip install -r requirements.txt`

## Kullanım

- **Gezin (V):** Haritayı sürükle, noktaya tıklayarak tek tek işaretle.
- **Fırça (B):** Sürükleyerek altında kalan tüm noktaları toplandı yap.
- **Silgi (E):** Aynı şekilde işareti kaldır.
- **Ctrl+Z:** Son işlemi geri al.
- **Tümünü topladım:** Bölgedeki, filtrede açık olan tüm noktaları işaretler.

İşaretler `progress.json` dosyasına kaydedilir. Filtrede kapalı olan noktalara fırça ve "Tümünü topladım" dokunmaz.

## Oculus sayımı

Tabloda hesabındaki sayıları elle girebilirsin. Eksik sütunu kesin sayıdır. İşaretsiz sütunu Eksik'e eşitlendiğinde o elementin kalan noktaları doğru demektir. Bir elementin sayısı harita toplamına ulaşırsa o elementin tüm noktaları otomatik işaretlenir (Ctrl+Z ile geri alınır).

## HoYoLAB'dan otomatik çekme (isteğe bağlı)

1. `python -m pip install -r requirements.txt`
2. `hoyolab.example.json` dosyasını `hoyolab.json` adıyla kopyala.
3. hoyolab.com'a giriş yap, F12 > Application > Cookies bölümünden `ltuid_v2`, `ltmid_v2` ve `ltoken_v2` değerlerini, oyundan da UID'ni yaz.
4. HoYoLAB profilinde Battle Chronicle'ı herkese açık veya en azından kendine görünür tut.

`hoyolab.json` hesabına erişim anahtarı içerir, kimseyle paylaşma.
