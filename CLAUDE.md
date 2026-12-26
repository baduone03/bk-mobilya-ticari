# B&K Home Ticari Program — Proje Şartnamesi (Claude Code için)

Bu dosya repo kök dizininde durur. Claude Code her oturumda bunu okur. Kod yazmadan önce tamamını oku ve buradaki kurallara uy.

## 1. Proje özeti

B&K Home (Atakum, Samsun) için basit, web tabanlı ön muhasebe + stok + taksit takip programı.
- Kullanıcılar: yalnızca 2 kişi (Doğukan ve dayısı). İkisi de tam yetkili.
- Amaç: tek yerden işlem girilir (satış, alış, tahsilat, ödeme, gider); stok, kasa, cari bakiyeler ve taksitler otomatik güncellenir.
- Maliyet hedefi: SIFIR. Ücretli servis, ücretli API, ücretli paket kullanma.
- Arayüz dili: Türkçe. Para birimi: TL. Saat dilimi: Europe/Istanbul.
- Bu program yasal fatura KESMEZ. Fatura GİB portalından ayrıca kesilir. Kodda e-fatura/e-arşiv entegrasyonu yazma.

## 2. Teknoloji

- Python 3.12, Streamlit (>= 1.42, `st.login` için), Authlib (>= 1.3.2)
- Veri deposu: Google Sheets (gspread + google-auth, servis hesabı ile)
- pandas (tablolar/raporlar), openpyxl (Excel dışa aktarma), fpdf2 (satış fişi PDF'i; Türkçe için `assets/fonts/` altındaki DejaVu yazı tipi gömülür)
- Test: pytest
- Barındırma: Streamlit Community Cloud (ücretsiz)

`requirements.txt`:
```
streamlit[auth]>=1.42
Authlib>=1.3.2
gspread>=6.0
google-auth>=2.0
pandas>=2.2
openpyxl>=3.1
fpdf2>=2.7
pytest>=8.0
```

## 3. Klasör yapısı

```
bk-mobilya-ticari/
├── app.py                  # giriş noktası: auth + st.navigation
├── CLAUDE.md
├── README.md
├── requirements.txt
├── .gitignore
├── assets/fonts/           # DejaVu yazı tipi (PDF fişte Türkçe harfler) + LICENSE.txt
├── static/                 # logo.jpg (ana sayfa), logo-madalyon.jpg (fişler), ana ekran simgeleri + manifest.webmanifest (enableStaticServing)
├── .streamlit/
│   ├── config.toml         # tema, server.enableStaticServing
│   └── secrets.toml        # ASLA commit edilmez (gitignore)
├── core/
│   ├── auth.py             # st.login, e-posta beyaz listesi
│   ├── repo.py             # Repo arayüzü + SheetsRepo + MemoryRepo
│   ├── schema.py           # sayfa adları ve kolon listeleri (tek kaynak)
│   ├── ids.py              # kimlik üretimi
│   ├── kurulum.py          # ilk kurulum: secrets metni üretimi
│   └── tani.py             # secrets tanılama (?tani=1)
├── services/               # İŞ KURALLARI burada, Streamlit'ten bağımsız
│   ├── stok.py
│   ├── cari.py
│   ├── satis.py
│   ├── parca.py            # birlikte düşen parça (sandalye → bacak): stoktan düşer, fişte yazmaz
│   ├── alis.py
│   ├── tahsilat.py
│   ├── odeme.py
│   ├── gider.py
│   ├── kasa.py             # açılış bakiyesi, virman
│   ├── kart.py             # işletmenin kredi kartları: limit, kart borcu ödemesi
│   ├── banka.py            # işletmenin banka hesapları (Ziraat, Garanti…): tanım, bakiye
│   ├── iade.py             # müşteriye iade (para)
│   ├── fatura_iade.py      # satış iadesi / alış iadesi (mal geri)
│   ├── aktarim.py          # cariye aktar (odeme_hesabi = CARI) ortak kuralları
│   ├── devir.py            # programdan önceki cari bakiyeleri (devir)
│   ├── cari_virman.py      # iki cari arasında bakiye aktarımı (mahsup)
│   ├── taksit.py
│   ├── teslimat.py
│   ├── siparis.py          # tedarikçiye sipariş: kalemler, teslim alma (alışla)
│   ├── iptal.py
│   ├── rapor.py            # kasa, gün sonu, dönem/aylık özet, Excel
│   ├── dokum.py            # cari hesap dökümü (yazdırılabilir HTML + Excel)
│   ├── fis_pdf.py          # sade fiş ve hesap ekstresi PDF'i (fpdf2), WhatsApp'tan göndermek için
│   ├── ayarlar.py          # ayarlar sekmesi okuma/yazma
│   └── ortak.py            # IsKuraliHatasi, YazmaPaketi, doğrulama yardımcıları
├── views/                  # her ekran bir dosya, sadece arayüz
│   ├── ana_sayfa.py
│   ├── islem_gir.py
│   ├── stok.py
│   ├── cariler.py
│   ├── kasa.py
│   ├── banka.py            # Banka hareketleri
│   ├── raporlar.py
│   ├── ayarlar.py
│   ├── sepet.py            # sayfa değil: kartlı ürün sepeti (faturalar, stok devri, Stok > Açıktan)
│   └── ortak.py            # sayfa değil: gönderim kilidi, tutar girişi, toast
├── utils/
│   ├── marka.py            # işletme adı, renkleri ve logo (tek kaynak)
│   ├── para.py             # Decimal, "1.234,56 ₺" biçimi
│   ├── tarih.py            # Europe/Istanbul, gg.aa.yyyy
│   └── telefon.py          # 05xx -> 905xx, wa.me linki
├── scripts/
│   ├── init_sheets.py      # sayfaları ve başlıkları oluşturur
│   ├── uyanik_tut.mjs      # Streamlit Cloud uygulamasını açar, uyuyorsa uyandırır (GitHub Actions)
│   └── seed_demo.py        # sahte demo veri (yalnızca test tablosuna)
└── tests/
    └── test_*.py           # services/ için, MemoryRepo ile
```

Kural: `views/` içinde iş kuralı olmaz. `services/` içinde `st.` çağrısı olmaz. Servisler `Repo` arayüzünü parametre olarak alır.

## 4. Veri modeli (Google Sheets sekmeleri)

Her sekmenin 1. satırı başlıktır. Kolon adları `core/schema.py` içinde tek yerde tanımlanır. Kimlikler: önek + zaman damgası + kısa rastgele (ör. `SAT-20261209-4F2A`).

| Sekme | Kolonlar |
|---|---|
| `urunler` | urun_id, ad, kategori, aciklama, aktif (1 aktif / 0 pasif / -1 silindi), olusturma |
| `varyantlar` | varyant_id, urun_id, renk, ebat, alis_fiyat, satis_fiyat, kritik_seviye, aktif |
| `cariler` | cari_id, tip (MUSTERI/TEDARIKCI), ad, telefon, adres, notlar, olusturma, aktif (boş/1 aktif / -1 silindi; sonradan eklendi, açılışta başlığa otomatik eklenir) |
| `islemler` | islem_id, tarih, tip (SATIS/ALIS/TAHSILAT/ODEME/GIDER/STOK_DUZELTME/DEPO_CIKIS/DEPO_GIRIS/ACILIS/VIRMAN/IADE/DEVIR/KART_ODEME/CARI_VIRMAN/SATIS_IADE/ALIS_IADE), cari_id, ara_toplam, indirim, toplam, pesinat, odeme_hesabi (NAKIT/BANKA/POS/YOK/CARI veya kart kimliği KRT-…), gider_kategori, aciklama, kullanici, iptal (0/1), iptal_ref |
| `islem_satirlari` | satir_id, islem_id, varyant_id, adet, birim_fiyat, birim_maliyet |
| `stok_hareketleri` | hareket_id, tarih, varyant_id, miktar (+/-), islem_id, tip |
| `kasa_hareketleri` | hareket_id, tarih, hesap (NAKIT/BANKA/POS), tutar (+/-), islem_id, aciklama, banka_id (hesap BANKA ise hangi banka; sonradan eklendi, eski satırlarda boş) |
| `cari_hareketleri` | hareket_id, tarih, cari_id, borc, alacak, islem_id, aciklama |
| `taksitler` | taksit_id, islem_id, cari_id, sira, vade, tutar, odenen, durum (BEKLIYOR/KISMI/ODENDI/IPTAL), son_odeme_tarihi |
| `teslimatlar` | teslimat_id, islem_id, cari_id, planlanan_tarih, adres, montaj (0/1), durum (BEKLIYOR/TESLIM_EDILDI/IPTAL), notlar |
| `tahsilat_dagitimlari` | dagitim_id, islem_id (tahsilat), taksit_id, tutar |
| `kredi_kartlari` | kart_id, ad, limit, kesim_gunu, son_odeme_gunu, aktif, olusturma (kart numarası TUTULMAZ) |
| `bankalar` | banka_id (önek `BNK`), ad, aciklama, aktif (1/0), olusturma (IBAN/hesap no TUTULMAZ) |
| `kart_hareketleri` | hareket_id, tarih, kart_id, tutar (+ harcama / − ödeme), islem_id, aciklama |
| `siparisler` | siparis_id, tarih, tedarikci_id, musteri_id (boş olabilir), beklenen_tarih, aciklama, kullanici, iptal (0/1), iptal_sebebi |
| `siparis_satirlari` | satir_id, siparis_id, varyant_id, adet, birim_fiyat (0 olabilir), notlar, iptal (0/1) |
| `siparis_teslimleri` | teslim_id, tarih, siparis_id, satir_id, adet, islem_id (bağlı ALIŞ; yalnızca "geldi" işaretiyse boş) |
| `ayarlar` | anahtar, deger — anahtarlar: `eksi_stok_izni` (0/1), `gider_kategorileri` (satır başına bir; varsayılan Kira, Elektrik, Nakliye, Yakıt, Araç bakım, Maaş, Diğer), `whatsapp_sablonu`, `pos_komisyon_oranlari` (satır başına bir oran; 1. satır tek çekim, n. satır n taksit), `fis_no_sifirlama` / `fis_no_sifirlama_alis` (satır başına bir islem_id; bkz. FİŞ NO) |
| `urun_parcalari` | parca_id (önek `PRC`), urun_id, parca_urun_id, adet (1 üründe kaç parça), aktif (1/0) |
| `log` | zaman, kullanici, eylem, kayit_id, detay |

Türetilen değerler SAKLANMAZ, hesaplanır:
- Stok adedi = `stok_hareketleri.miktar` toplamı (varyant bazında)
- Kasa bakiyesi = `kasa_hareketleri.tutar` toplamı (hesap bazında)
- Cari bakiye = Σborç − Σalacak (pozitif: cari bize borçlu)
- Banka bakiyesi = hesap BANKA olan `kasa_hareketleri.tutar` toplamı (banka_id bazında; boş banka_id = "Banka (seçilmemiş)" eski kayıtlar)
- Kart borcu = `kart_hareketleri.tutar` toplamı; kalan limit = limit − kart borcu
- Sipariş kaleminin gelen adedi = `siparis_teslimleri.adet` toplamı (bağlı alışı iptal edilmiş teslimler sayılmaz); kalan = adet − gelen (kalem/sipariş iptalse 0)

## 5. İş kuralları

Genel:
- Para hesapları `Decimal` ile yapılır, 2 haneye yuvarlanır (ROUND_HALF_UP). Sheets'e sayı olarak yazılır.
- Kayıt asla silinmez. Hata düzeltme = iptal + ters kayıt (bkz. İptal).
- Her yazma işlemi `log` sekmesine bir satır ekler.
- Bir işlemin tüm satırları (başlık, hareketler, taksit/varyant güncellemeleri, log) önce bellekte `YazmaPaketi` ile hazırlanır, doğrulanır, sonra `repo.uygula(...)` ile TEK atomik yazımla gönderilir (Sheets'te tek `spreadsheets.batchUpdate`: ya hepsi yazılır ya hiçbiri). Sekme sekme ayrı `append_rows` ile işlem yazma.
- İşlem kimliği arayüzde kayıttan ÖNCE üretilir, `st.session_state`'te tutulur ve yeniden denemede aynısı gönderilir. `@islem_servisi` aynı kimlik zaten kayıtlıysa yeniden yazmaz, mevcut sonucu döner. Bağlantı koptuğunda/yanıt kaybolduğunda `SheetsRepo` aynı kimlikle yazımın düşüp düşmediğini okuyarak kontrol eder; bilinmiyorsa `BelirsizKayitHatasi` verir ve ekran "İşlemin durumunu kontrol et" düğmesi gösterir.
- Oku-doğrula-yaz adımları (`@islem_servisi`, `@kilitli`) `repo.kilit()` altında çalışır; kilidin içindeki okumalar önbelleği atlar. Kilit süreç içidir: Streamlit Cloud'daki tek uygulama sürecindeki tüm oturumları korur, aynı anda elle çalıştırılan betikleri (init_sheets vb.) veya birden fazla süreci KORUMAZ.
- PDF'i WhatsApp'tan gönderme her yerde `views/ortak.pdf_paylas(pdf, ad, key, telefon=…)` ile yapılır: telefonun paylaş menüsü PDF dosyasıyla açılır (Web Share API); desteklenmezse PDF iner ve WhatsApp (carinin numarası varsa onun sohbeti) açılır; mesaj otomatik gönderilmez.
- Kayıt düğmeleri `views/ortak.kayit_dugmesi` ile yapılır: gönderim sırasında "Kaydediliyor…" ve pasif, başarıda işlem no ekranda kalır.

SATIŞ:
1. Satırlar: varyant, adet, birim fiyat (varsayılan = satis_fiyat, değiştirilebilir). İndirim tutar olarak girilir.
2. Stok kontrolü: adet > mevcut stok ise kaydı ENGELLE ve açık hata göster (ayarlardan "eksi stoğa izin ver" seçeneği, varsayılan kapalı).
3. Her satır için `stok_hareketleri` −adet. `birim_maliyet` = o anki varyant `alis_fiyat` (kâr hesabı için anlık görüntü).
4. Ödeme şekli:
   - PEŞİN (müşteri seçmek opsiyonel; boşsa işlem carisiz yazılır, `cari_id` boş): kasa + toplam.
   - TAKSİTLİ (müşteri ZORUNLU): cari borç + toplam. Peşinat > 0 ise kasa + peşinat ve cari alacak + peşinat. Kalan tutar taksit sayısına eşit bölünür; kuruş farkı SON taksite eklenir. Vadeler ilk vade tarihinden itibaren aylık (ay sonu taşmasında ayın son günü).
   - AÇIK HESAP/VERESİYE: taksitli ile aynı, tek taksit.
5. Teslimat istenirse `teslimatlar` kaydı açılır.

ALIŞ:
- Tedarikçi zorunlu. Her satır `stok_hareketleri` +adet. Varyantın `alis_fiyat` alanı son alış fiyatıyla güncellenir.
- Peşin ödendiyse kasa − toplam; değilse cari alacak + toplam (tedarikçiye borçlandık).

TAHSİLAT (müşteriden para):
- Kasa + tutar, cari alacak + tutar.
- Tahsilat ekranında taksit bilgisi (açık taksit tutarı/listesi, dağıtım) GÖSTERİLMEZ; yalnızca cari bakiye görünür, tutar borçtan fazlaysa bilgi notu çıkar.
- Müşterinin açık taksitleri varsa tutar en eski vadeden başlayarak dağıtılır (odenen artar, durum KISMI/ODENDI olur). Servis belirli bir taksit seçimini (`taksit_id`) destekler ama ekranda "Uygulanacak taksit" kutusu kullanıcı isteğiyle KALDIRILDI; dağıtım hep otomatiktir.
- Tahsilat ekranında Ödeme hesabı seçeneklerinde POS'un ADI "QNBpay" olarak yazar (kullanıcı isteği); değeri ve tüm kurallar POS'tur (kayıt `odeme_hesabi` = POS, kasa POS hesabı).
- POS KOMİSYONU: Ödeme hesabı POS seçilince ekranda "Çekim şekli" seçicisi çıkar: Tek çekim, 2 taksit … 9 taksit ve Komisyonsuz; her seçeneğin oranı (%) yanında yazar, varsayılan Tek çekim. Oranlar `ayarlar` sekmesinde `pos_komisyon_oranlari` anahtarında (satır başına bir oran; 1. satır tek çekim, n. satır n taksit; varsayılan 2,99 / 5,87 / 7,98 / 9,85 / 11,71 / 13,58 / 15,45 / 17,32 / 19,19) durur ve Ayarlar > Genel > POS komisyon oranları formundan değiştirilir (`ayarlar.pos_oranlari_ayarla`; eski kayıtlar değişmez). Servis `komisyon_orani` ile birlikte `pos_taksit` alır; komisyon giderinin açıklaması "3 taksit %7,98 POS komisyonu (…)" biçimindedir. Müşteriye cari alacak + TUTARIN TAMAMI, kasa POS + tutar; komisyon = tutar × oran / 100 (2 hane) AYNI atomik yazımda bağlı bir GİDER işlemi olarak yazılır: kimlik tahsilattan türetilir (`THS-…` → `GDR-…-K`, `tahsilat.komisyon_gider_id`), `gider_kategori` = "POS komisyonu", kasa POS − komisyon. Böylece kasada kalan POS'a geçen gelirdir, komisyon raporlarda ve kasada gider olarak görünür. Komisyon yalnızca POS'ta girilir, 0 ≤ oran < 100 ve tutardan küçük olmalı. Tahsilat iptal edilince bağlı komisyon gideri aynı iptal kimliğiyle birlikte iptal edilir; komisyon gideri tek başına da iptal edilebilir.
- QNBpay → BANKA (kullanıcı isteği: POS'tan çekilen para bankaya gider): QNBpay (POS) seçiliyken "Hangi bankaya geçti? *" altında aktif bankalar dokunarak seçilir; banka ZORUNLUDUR (tek banka varsa seçili gelir; hiç banka yoksa uyarı çıkar ve kayıt yapılmaz — "önce Banka > Bankalar'dan banka ekleyin"). Servis banka verilmezse eski davranışla POS'a yazar (eski kayıtlar/testler). Seçilirse `tahsilat(..., odeme_hesabi="POS", banka_id=…)`: işlem yine POS'tur (`odeme_hesabi` = POS, komisyon aynen), ama tahsilatın kasa hareketi (+tutar) ve komisyon giderinin kasa hareketi (−komisyon) hesap BANKA + o `banka_id` ile yazılır; POS'a hareket yazılmaz. Mavi bilgi "X bankasına geçen gelir: net" olur (ad "bank" içeriyorsa "X hesabına"). Ekstrede Nasıl = "QNBpay → X". Bankaya ve cariye aktarma birlikte olamaz.
- POS TAHSİLATINI CARİYE AKTARMA (EKRANDAN KALDIRILDI, kullanıcı isteğiyle yerine "Bankaya aktar" geldi; servis ve eski kayıtlar durur): POS seçiliyken "Parayı cariye aktar" anahtarı + cari seçimi (müşterinin kendisi ve Perakende Müşteri hariç; `tahsilat(..., pos_aktarim_cari_id=…)`, yalnızca POS'ta). Kart bizim POS'umuzdan çekilir, paranın TAMAMI cariye aktarılır. AYNI atomik yazımda tahsilat (POS + tutar, müşteriye alacak + tutar, taksit dağıtımı aynen) + komisyon gideri (POS − komisyon) + bağlı ÖDEME işlemi yazılır: kimlik tahsilattan türetilir (`THS-…` → `ODM-…-A`, `tahsilat.pos_aktarim_id`), `odeme_hesabi` = POS, kasa POS − tutar, hedef cariye cari borç + tutar. POS hareketlerinde giriş ve çıkış GÖRÜNÜR; komisyon bizden düşer (POS'ta −komisyon kalır). Kayıttan önce ekranda özet: "Müşteri borcu −X · Komisyon Y · Z hesabına aktarılan X". Tahsilat silinince (iptal) komisyon gideri ve bağlı ödeme aynı iptal kimliğiyle birlikte geri alınır (`iptal._bagli_islemler`); bağlı ödeme tek başına da silinebilir. Hedef cari ekstresinde "Para ödedik" olarak görünür.
- Dağılım `tahsilat_dagitimlari` sekmesine taksit başına bir satır olarak yazılır (log'a yalnızca insan okuyacağı özet).
- CARİYE AKTARIM (`odeme_hesabi` = `CARI`): müşterinin parası kasaya girmeden başka bir cariye gider (ör. müşterinin ödemesi doğrudan tedarikçiye). Kasa hareketi YAZILMAZ; müşteriye cari alacak + tutar (taksit dağıtımı aynen), hedef cariye cari borç + tutar. Tek işlemdir (tip TAHSILAT, `cari_id` = müşteri); iptalde iki cari hareketi birlikte ters kaydedilir. Hedef: müşterinin kendisi ve Perakende Müşteri olamaz. Hesap dökümünde hedef caride "Cariden aktarım" olarak görünür (`services/dokum.py` carinin işlemlerine ek olarak cari hareketi bu cariye dokunan işlemleri de alır).
- Cariye aktar diğer tiplerde de vardır (`services/aktarim.py`, parametre `aktarim_cari_id`): GİRİŞ tipleri (TAHSILAT, peşin SATIŞ ve satış peşinatı) karşı cariye cari BORÇ + tutar; ÇIKIŞ tipleri (ÖDEME, GİDER, peşin ALIŞ, İADE) karşı cariye cari ALACAK + tutar ("ödemeyi o cari bizim yerimize yaptı"). İşlemin kendi cari kayıtları kasa ödemesindeki gibi aynen yazılır. Karşı cari işlemin kendi carisi ve Perakende Müşteri olamaz. VİRMAN (yalnızca Nakit/Banka/POS arası), KART_ODEME, ACILIS ve DEVIR'de cariye aktar YOKTUR. Hedef cari dökümünde girişler "Cariden aktarım", çıkışlar "Cariye aktarım" olarak görünür.

BANKA HESAPLARI (`services/banka.py`, kullanıcı isteği): Banka > Bankalar sekmesinde banka eklenir (ad zorunlu + isteğe bağlı not; IBAN/hesap no için ALAN AÇMA, ad/not 6'dan fazla rakam içeremez; aynı ad engellenir), düzenlenir, pasifleştirilir (silinmez). Eklenen bankalar her yerde kullanılır: Ödeme hesabı Banka seçilince (Tahsilat, Gider, Ödeme, peşin Alış) altında "Hangi banka? *" aktif bankalar dokunarak seçilir (tek banka varsa seçili gelir); Kasa > Bankaya aktar'da hedef banka, Banka > Kasaya aktar'da kaynak banka seçilir (anahtar `BANKA:<banka_id>`; bankadan bankaya aktarım Banka > Kasaya aktar'da "Nereye?" ile olur), Banka > Açılış'ta her banka ayrı satırdır; Devir > Kasa / Banka'da banka seçilir; açılış her banka için ayrı tek kayıttır (`kasa.acilis_anahtari`). Servisler `banka_id` alır (`banka.hesap_bankasi`): hesap BANKA iken aktif banka tanımlıysa banka ZORUNLU, hiç banka yoksa boş kalır (eski davranış); hesap Banka değilken banka verilemez; pasif/bulunmayan banka engellenir. İptal ters kasa hareketine aynı `banka_id`'yi yazar. Ekstrede ve gider listelerinde Nasıl = "Banka (Ad)" (QNBpay komisyonu bankaya geçtiyse "QNBpay → Ad"). Banka (seçilmemiş) grubu boşsa, yani iptal edilmemiş hareketi yoksa ve bakiyesi 0 ise `banka.banka_bakiyeleri` onu hiç vermez ve hiçbir ekranda görünmez (kullanıcı isteği). Peşin satış/peşinat, iade ve kart borcu ödemesi (ekranları yok) banka yazmaz.

FATURA İADE (`services/fatura_iade.py`, kullanıcı isteği; mal geri gelir/gider, kasa YOK, `odeme_hesabi` = YOK):
- SATIŞ İADESİ (SATIS_IADE, önek `SIA`): müşteri zorunlu; her satır stok + adet (stok hareketi tipi SATIS_IADE); `birim_maliyet` = o anki alış fiyatı; müşteriye cari ALACAK + toplam (borcu azalır). Taksitlere dokunmaz. Raporlarda satıştan ve maliyetten düşülür (`rapor.donem_ozeti`, `en_cok_satanlar` adedi azaltır).
- ALIŞ İADESİ (ALIS_IADE, önek `AIA`): tedarikçi zorunlu; her satır stok − adet (stok yetmezse engellenir, eksi stok izni açık değilse; pasif ürün iade edilebilir); tedarikçiye cari BORÇ + toplam (ona borcumuz azalır). Varyantın alış fiyatı DEĞİŞMEZ.
- Ekstrede "Satış iadesi"/"Alış iadesi", fiş başlığı "Satış iade fişi"/"Alış iade fişi" (PDF'te "İadeden sonra borcu"); geçmiş alışverişlerde ve stok ekstresinde görünür. İptal genel kuralla geri alır. (Eski IADE = müşteriye PARA iadesi, ayrı işlemdir.)

ÖDEME (tedarikçiye para): kasa − tutar, cari borç + tutar.

GİDER: kasa − tutar, `gider_kategori` (Kira, Elektrik, Nakliye, Maaş, Diğer…). Cari yok. Ödeme ve peşin Alış ekranlarında da POS seçeneği YOKTUR (POS'a para girmez, kasa/banka ayrımı; `cikis_hesabi_sec(pos=False)` varsayılan). Gider ekranında Ödeme hesabı seçenekleri YALNIZCA Nakit / Banka'dır; POS ve Cariye aktar kullanıcı isteğiyle GÖSTERİLMEZ (`cikis_hesabi_sec(..., pos=False)`, `aktarim_key` verilmez; servis ve eski POS/cariye aktarılmış giderler, POS komisyonu dahil, aynen çalışır).

AÇILIŞ BAKİYESİ (ACILIS): NAKIT/BANKA/POS için başlangıç bakiyesi. Yalnızca kasa + tutar yazar (cari/stok yok); `odeme_hesabi` = hesap. Seçilen tarihin 00:00'ına yazılır (ileri tarih olamaz). Her hesap için tek geçerli açılış olur; değiştirmek için önce iptal edilir.

VİRMAN (VIRMAN): hesaplar arası aktarım. Kaynak hesaba − tutar, hedef hesaba + tutar olmak üzere iki kasa hareketi; `odeme_hesabi` = kaynak. Kaynak ile hedef aynı olamaz. Kaynak bakiyesi yetmiyorsa engellemeyen uyarı gösterilir. Raporlarda gelir/gider sayılmaz; tüm hesaplar birlikte gösterilirken (kasa dökümü, gün sonu TOPLAM) giriş/çıkış toplamına katılmaz.

MÜŞTERİYE İADE (IADE; EKRANI KALDIRILDI, kurallar servis ve eski kayıtlar için geçerlidir): alacaklı (bakiyesi eksi) müşteriye para iadesi. Kasa − tutar, cari borç + tutar. Tutar müşterinin alacağını (−bakiye) aşamaz: aşarsa uyarı gösterilir ve kayıt engellenir. Taksitlere dokunmaz. Yalnızca MUSTERI tipine yapılır.

DEVİR (DEVIR, önek `DVR`): programdan önceki cari bakiyesinin aktarılması. Yalnızca cari hareketi yazar (kasa/stok yok, satış/kâr raporuna girmez); `odeme_hesabi` = YOK. "Bize borçlu" (müşteri borcu / tedarikçide avansımız) → cari borç + tutar; aksi (müşteri avansı / tedarikçiye borcumuz) → cari alacak + tutar. Bize borçlu müşteride isteğe bağlı taksit planı açılır (satıştaki plan kuralları; ilk vade geçmiş tarih olabilir, o taksitler gecikmiş sayılır; tahsilat bunlara da dağıtılır). Devir tarihi ileri olamaz, o günün 00:00'ına yazılır. Perakende Müşteri'ye girilemez. Aynı cariye ikinci devir engellenmez, ekranda uyarılır. İptalde cari hareketi ters kaydı alınır, taksitleri IPTAL olur (ödemesi alınmışsa satıştaki gibi uyarı).

CARİ VİRMAN (CARI_VIRMAN, önek `CVR`, `services/cari_virman.py`): iki cari arasında bakiye aktarımı/mahsup; kasa, kart, stok YOK, gelir/gider sayılmaz; `odeme_hesabi` = YOK, `cari_id` = kaynak. Kaynak cariye cari ALACAK + tutar, hedef cariye cari BORÇ + tutar (ör. bize borçlu mağaza → borçlu olduğumuz tedarikçi: ikisi de kapanır). Kaynak ile hedef aynı olamaz, Perakende Müşteri seçilemez; açıklama isteğe bağlı. Ekranda kayıttan önce iki carinin "önce → sonra" bakiyesi günlük dille gösterilir. Ekstrede iki caride de "Cari virman" olarak, Nasıl = "X hesabına aktarıldı" / "X hesabından aktarıldı". İptal genel kuralla iki cari hareketini ters kaydeder.

KREDİ KARTI (işletmenin ticari kartları, `services/kart.py`; kullanıcı isteğiyle ekranı Banka > Kartlar sekmesindedir — ayrı menü YOK; arayüzde kartla ödeme YALNIZCA İşlem Gir > Ödeme'de "💳 Kredi kartı (şirket)" seçeneğiyle sunulur (`cikis_hesabi_sec(..., kart=True)`; seçilince "Hangi kart? *" aktif kartlar dokunarak seçilir, tek kart varsa seçili gelir; limit bilgisi, limit aşımında engellemeyen uyarı; hiç kart yoksa "önce Banka > Kartlar'dan ekleyin"); Gider ve Alış'ta kart YOK. Kart borcu ödemesi Banka > Kartlar > "Kart borcu öde": kart + Nereden (Kasa / her banka) + tutar (varsayılan kart borcu); `kart_borcu_ode(..., banka_id=…)` banka tanımlıysa bankayı zorunlu ister): kart tanımı ad + limit (+ isteğe bağlı hesap kesim günü ve son ödeme günü; ikisi birlikte girilir). Kart numarası/CVV için alan AÇMA; ad 6'dan fazla rakam içeremez. Ödeme, Gider ve peşin Alış'ta ödeme hesabı olarak aktif kart seçilebilir: `odeme_hesabi` = kart kimliği, kasa hareketi YAZILMAZ, `kart_hareketleri`'ne + tutar yazılır (cari/gider kayıtları aynen). Tutar kalan limiti aşarsa kayıt ENGELLENMEZ (kullanıcı isteği): ekranda sarı uyarı çıkar, kalan limit eksi görünür; pasif kart seçilemez. KART BORCU ÖDEMESİ (KART_ODEME, önek `KKO`): Nakit/Banka/POS'tan kasa − tutar, kart hareketi − tutar; gelir/gider sayılmaz. Kart başlangıç borcu: ACILIS, `odeme_hesabi` = kart, yalnızca kart + tutar, kart başına tek geçerli kayıt. Ekstre: son kesim tarihi (ay sonu taşmasında ayın son günü), ekstre borcu = kesime kadarki borç − kesimden sonraki ödemeler (≥0), son ödeme günü kesim gününden büyükse aynı ay, değilse ertesi ay. İptalde kart hareketlerinin işareti ters kopyası yazılır. Cari dökümünde kartla ödeme "Kredi kartı (Ad)" olarak görünür.

SİPARİŞ (`services/siparis.py`, önek `SPR`): tedarikçiye verilen sipariş; tedarikçi zorunlu, müşteri (siparişin kimin için verildiği; ekranda etiket sade "Müşteri") ve beklenen tarih isteğe bağlı; kalem = varyant + adet + birim fiyat (bilinmiyorsa 0) + not. Sipariş stok, kasa ve cari bakiyesini ETKİLEMEZ. TESLİM ALMA: gelen adet kalanı aşamaz; varsayılan olarak AYNI atomik yazımda ALIŞ kaydı oluşturulur (`alis.alis_paketi`, `@islem_servisi("ALIS")`: stok +, veresiye ise tedarikçiye alacak, peşinse Nakit/Banka/POS/kart; birim fiyat zorunlu) ve `siparis_teslimleri` satırları alışın kimliğiyle yazılır. İstenirse yalnızca "geldi" işaretlenir (alış/stok yok). Alış iptal edilirse o teslim sayılmaz, kalem yeniden bekler. Kalem veya sipariş iptali `iptal = 1` + isteğe bağlı sebep (log); gelmiş adetler kalır. Kayıt silinmez. Beklenen tarihi geçmiş açık sipariş gecikmiştir.

STOK DÜZELTME (sayım): fark kadar `stok_hareketleri`, açıklama isteğe bağlı. Tek ürün (`sayim_duzelt`) veya TOPLU SAYIM (`toplu_sayim`: {varyant: sayılan}, tek STOK_DUZELTME işlemi, yalnızca farkı olanlara hareket; hiçbiri değişmediyse engellenir).

DEPO GİRİŞ/ÇIKIŞ (`services/stok.py`, alış/satış dışı stok hareketi; kasa/cari YOK, `odeme_hesabi` = YOK, `cari_id` boş): DEPODAN ÇIKIŞ (DEPO_CIKIS, önek `DCK`; sebepler: Montajda kullanıldı / Fire / hasarlı / Numune / hediye / Diğer) her satıra stok − adet, stok yetmezse engellenir (eksi stok izni açık değilse); DEPOYA GİRİŞ (DEPO_GIRIS, önek `DGR`; sebepler: Montajdan çıktı (hazır ürün) / Diğer) stok + adet. Çok kalemli tek kayıt, aynı ürün satırları birleşir; `toplam` = Σ alis_fiyat × adet (bilgi amaçlı, raporlara girmez); `aciklama` = "sebep: açıklama"; stok hareketinin tipi işlem tipidir. İptal genel iptal kuralıyla stoğu geri alır.

ÜRÜN SİLME (`stok.kalem_sil`, ürün = tek renk/ebat; eski API `stok.urun_sil` tüm ürün kaydını siler): kayıt tablodan SİLİNMEZ; varyantın `aktif` değeri -1 olur, aynı ürün kaydında silinmemiş başka renk/ebat kalmadıysa ürünün `aktif` değeri de -1 olur, log `URUN_SIL`. Silinen ürün Stok listesinde, seçim kutularında, kritik stokta ve satış/alış/siparişte görünmez (`stok.urunler` varsayılan olarak silinenleri vermez; `VaryantSatiri.silindi` ürün ya da varyant -1 ise doğrudur); geçmiş işlemlerde, fişlerde ve ekstrelerde adı görünmeye devam eder. Silinen ürün aktifleştirilemez, düzenlenemez ve ikinci kez silinemez; aynı adla yeni ürün açılabilir. Ekranda Düzenle altında "🗑 Ürünü sil" onay kutusu (ürün başına ayrı, silince kapanır) ve Liste işlem kutusunda "🗑 Sil" (onay penceresi).

ÜRÜN = TEK RENK/EBAT (arayüzde "varyant" kavramı YOKTUR, kullanıcı isteği): her renk/ebat ayrı ürün olarak girilir. `stok.urun_ekle_tam` ad + kategori + renk + ebat + alış/satış fiyatı + kritik seviye + açılış stoğu ile TEK atomik yazımda 1 `urunler` + 1 `varyantlar` satırı (+ açılış stoğu sayım kaydı) yazar ve varyant_id döner; aynı ad farklı renk/ebatla serbesttir, ad + renk + ebat üçü aynıysa (büyük/küçük harf ve boşluk duyarsız, silinenler hariç) engellenir. `stok.urun_duzenle(varyant_id, …)` ad/kategori/açıklamayı ürün kaydında, renk/ebat/fiyat/kritik seviyeyi varyant kaydında günceller (eski kayıtta kardeş renkler varsa ad/kategori onlarda da değişir). `stok.kalem_aktiflik` pasifleştirir/aktifleştirir. Veri modeli değişmedi. RENK / DÖŞEME (kullanıcı isteği: aynı ürünün renkleri ayrı ayrı adla girilince çok kalem çıkıyordu): Yeni ürün'de "🎨 Renk / adet" anahtarı açılınca tek açılış stoğu yerine renk + adet satırları ("➕ Renk ekle", ✕ çıkar, altta "Toplam: N adet (M renk)") girilir; `urun_ekle_tam(..., renkler=[(renk, adet), …])` TEK atomik yazımda 1 `urunler` + her renk için 1 `varyantlar` (fiyatlar ve kritik seviye ortak, her rengin kendi açılış sayımı) yazar; boş satır atlanır, adsız adet / aynı renk iki kez / hiç renk yok engellenir. Stok > Düzenle'de "🎨 Bu ürüne renk ekle" (`varyant_ekle`, fiyatlar seçili renkle aynı). Stok listesinde aynı ürün kaydının renkleri TEK satırdır: Stok = toplam, "Renkler" sütunu (yalnızca renkli ürün varsa, Stok'tan sonra) "Mavi 10 · Yeşil 7"; Aktif ürün sayısı ürün kaydı sayısıdır; seçince kutuda renk dağılımı ve Düzenle/Hareketler için "Renk" seçici çıkar, Pasifleştir/Sil tüm renklere uygulanır. Satış/alış/iade "Ürün ekle" kutusunda renkli ürün TEK satırdır ("70x110 klb masa (4 renk · Stok: 8)", değer `URUN:<urun_id>`; tek renkliler eskisi gibi doğrudan); dokununca altında çerçeveli kutuda renk düğmeleri (`st.pills`, `{onek}renk_sec`, "Hazar (3)") ve ✕ vazgeç çıkar (kullanıcı isteği: renkler alt alta uzun liste olmasın); renge dokununca sepete "Ürün – Renk" adıyla eklenir ve kutu kapanır; stok renk bazında düşer, fişte renk adı yazar. Stok listesinin Renkler sütununda yalnızca stokta olan renkler yazar, stoksuzlar "+N renk stok yok" (hiçbirinde stok yoksa "N renk, stok yok").

BİRLİKTE DÜŞEN PARÇA (`services/parca.py`, kullanıcı isteği: sandalye satılınca bacak stoktan düşsün ama fişte/ekstrede görünmesin): Stok > Düzenle > "🔗 Birlikte düşen parça"da ürüne (tüm renkleri için) parça ürünü + 1 üründe kaç adet bağlanır (`parca_bagla`; aynı parça yeniden bağlanırsa adedi güncellenir; `parca_kaldir` `aktif` = 0 yazar, kayıt silinmez). Satışta ve satış iadesinde ürün kartında parçanın aktif renkleri düğmedir (`{onek}parca_{varyant}`, "Siyah (60)" + "Parçasız"; tek seçenek varsa seçili gelir; seçilmeden kayıt yapılamaz); satır sözlüğünde `parca_id` olarak servise gider. Parça YALNIZCA `stok_hareketleri`'ne tip `PARCA` ile yazılır (satış −, satış iadesi +; adet × bağdaki adet), `islem_satirlari`'na YAZILMAZ: fiş, PDF, cari ekstresi ve raporlarda görünmez, tutarı ve maliyeti yoktur (ürünün alış fiyatı parçayı içerir). Parça stoğu yetmezse ENGELLENMEZ (kullanıcı isteği): sarı uyarı çıkar, stok eksiye düşer; iptalde de parça eksi stok engeline takılmaz. İptal parçayı da geri alır. Parçanın stok ekstresinde "Satış · müşteri · ürünle birlikte" yazar. Alış, alış iadesi ve stok devrinde parça düşmez.

CARİ SİLME (`cari.cari_sil`, `cari.silme_engeli`): kayıt tablodan SİLİNMEZ; carinin `aktif` değeri -1 olur, log `CARI_SIL`. Silinen cari `cari.cari_listesi` (varsayılan), seçim kutuları ve aynı ad uyarısında görünmez; geçmiş işlemlerde, fişlerde, ekstre/raporlarda adı görünmeye devam eder; düzenlenemez ve ona yeni işlem girilemez (servisler `ortak.silinmis_cari_engeli` ile engeller; iptal etkilenmez). Silme ENGELLENİR: Perakende Müşteri, bakiye ≠ 0 ("önce hesabı kapatın ya da yanlış işlemleri silin"), ödenmemiş taksit, açık sipariş (tedarikçi ya da müşteri olarak). Aynı adla yeni cari açılabilir.

İŞLETME ADI VE LOGO (kullanıcı isteği): her yerde "B&K Home" yazar; "B&K" bakır, "Home" yeşil (logodaki gibi). Tek kaynak `utils/marka.py` (`FIRMA`, `FIRMA_RENKLI`, `MADALYON`, `marka_html`). Fiş, önizleme, ekstre ve dökümlerde, sol menüde ve giriş ekranında ismin solunda logodaki madalyon (`static/logo-madalyon.jpg`, beyaz zeminli) durur; PDF'lerde `fis_pdf._belge_basligi`, HTML'de resim gömülüdür. Düz metin olan yerlerde (sekme başlığı, manifest, WhatsApp şablonu) renksizdir; tabloda eski varsayılan WhatsApp şablonu aynen duruyorsa yenisi kullanılır, elle değiştirilmişse dokunulmaz.

FİŞ NO (`dokum.fis_numaralari`, kullanıcı isteği): satış, alış, satış iadesi ve alış iadesi fişleri tip başına ayrı, `islemler` sekmesindeki kayıt sırasıyla otomatik numaralanır ("0001"…; tüm cariler ortak sıra, eski kayıtlar dahil). SAKLANMAZ, hesaplanır: kayıtlar silinmediği ve hep sona eklendiği için değişmez; iptal edilen fişin numarası yeniden verilmez (sekmeden elle satır silinir/sıralanırsa kayar). Ekstre açıklamasında, fişte (HTML ve PDF, tarihin altında "Fiş No") ve satış özetinde yazar; işlem no'dan ayrıdır. Satış, alış ve iade fatura önizlemesinde kaydedilince alınacak numara yazar (`dokum.siradaki_fis_no(repo, tip)`). SIFIRLAMA (kullanıcı isteği): Ayarlar > Genel > "Fiş numaraları"nda satış ve alış için ayrı onay kutusu + "🔄 0001'den başlat" (`ayarlar.fis_no_sifirla(repo, k, tip)`; iadeler sıfırlanmaz). `ayarlar` sekmesinde `fis_no_sifirlama` (satış) / `fis_no_sifirlama_alis` anahtarına o andaki son işlemin islem_id'si eklenir (satır başına bir); o işleme kadarkiler "Eski-0012" (ikinci sıfırlamada "Eski2-…") görünür, işlem kayıtları değişmez, geri alma yoktur.

PERAKENDE MÜŞTERİ KALDIRILDI (kullanıcı isteği: "komple sistemden sil"): `schema.PERAKENDE_CARI_ID` (`CAR-PERAKENDE`) artık oluşturulmaz; `semayi_hazirla` eski tabloda bulursa satırı SİLMEZ, bir kez `aktif` = -1 + log `CARI_SIL` (kullanıcı "sistem") yazar; `ortak.cari_silindi_mi` bu kimliği işaretsiz olsa da silinmiş sayar. Böylece hiçbir listede/seçimde görünmez, ona işlem girilemez; geçmiş işlemlerde adı görünmeye devam eder. Kurallarda geçen "Perakende Müşteri olamaz/hariç" engelleri eski kayıtlar için durur.

Şemaya sonradan eklenen kolonlar (`aktif` gibi) `SheetsRepo.sekme_hazirla` tarafından mevcut başlığın SONUNA eklenir ("kolon_eklendi"); mevcut satırlar değişmez, boş okunur.

STOK HAREKET GEÇMİŞİ (`stok.hareket_gecmisi`): bir varyantın tüm hareketleri, en yeni önce, her satırda o hareketten sonraki kalan; aynı saniyedekiler yazım sırasıyla. `iptaller=False` iptal edilen işlemlerin asıl ve ters hareketlerini atlar (birbirini sıfırladıkları için kalan değişmez).

İPTAL:
- `islemler.iptal = 1`, `islemler.iptal_ref` = iptal kimliği (`IPT-...`); tüm bağlı stok/kasa/kart hareketlerinin işareti ters çevrilmiş kopyaları, cari hareketlerinin borç/alacak yeri değiştirilmiş kopyaları yeni hareket olarak AYNI `islem_id` ile eklenir (stok ters kaydının tipi `IPTAL`, kasa/cari açıklaması "İptal (IPT-...)" ile başlar); bağlı taksitler ve bekleyen teslimatlar IPTAL olur. Tüm işlem tipleri (ACILIS, VIRMAN, IADE dahil) iptal edilebilir. Tahsilat iptalinde `tahsilat_dagitimlari` okunur, eksi işaretli kopyaları yazılır ve taksitlerin `odenen` değeri dağılım toplamından yeniden hesaplanır. Ödemesi alınmış taksiti olan satış iptal edilmeden önce uyarı gösterilir. İptal stoğu eksiye düşürecekse (eksi stok izni kapalıyken) engellenir. İptal sebebi isteğe bağlıdır; yazılırsa log'a yazılır (boşsa "Sebep: —"). İptal tek atomik yazımdır; yarıda kalmış eski bir iptal yeniden çalıştırılırsa ters kayıtlar asıl hareketlerle tek tek eşleştirilir (çoklu küme), yalnızca EKSİK olanlar eklenir ve önceki `IPT-` kimliği yeniden kullanılır — tek bir ters kayıt iptalin bittiğine kanıt sayılmaz.

AYARLAR: `ayarlar` sekmesinde anahtar/değer. Sekmede olmayan anahtar için `schema.AYAR_VARSAYILANLARI` kullanılır; `init_sheets.py` eksik anahtarları varsayılanla ekler, mevcutlara dokunmaz.

RAPORLAR: iptal edilen işlemler hariç. Satış = indirim sonrası `toplam`; brüt kâr = satış − Σ(birim_maliyet × adet); net = brüt kâr − giderler. Taksit tahsilat oranı = vadesi bugüne kadar gelmiş (IPTAL olmayan) taksitlerde Σmin(odenen, tutar) / Σtutar.

GECİKME: `vade < bugün` ve `odenen < tutar` olan taksit gecikmiştir.

WHATSAPP HATIRLATMA: `https://wa.me/90XXXXXXXXXX?text=...` linki üretilir (mesaj URL-encode). Telefon `0` ile veya `+90` ile girilse de normalize edilir. Hiçbir mesaj otomatik gönderilmez; sadece link açılır.

## 6. Ekranlar (st.navigation ile kenar menüsü)

1. **Ana Sayfa**: YALNIZCA işletme logosu (`static/logo.jpg`: özgün dosya, yeniden sıkıştırılmaz; `/app/static/` üzerinden `<img>` ile; logonun koyu zeminiyle aynı tonda koyu kartın içinde, kenarları zemine erir; görseldeki kayma CSS ile düzeltilip madalyon ve "B&K home" yazısı tam ortalanır); logonun altında ayrı "BK Mobilya" başlığı ve ev simgesi YOK (kullanıcı isteği); altında "Kritik stok" kartı (sayı rozeti; ürün, stok / kritik seviye; yoksa "Kritik seviyede ürün yok"). Satış gir / Tahsil et düğmeleri, bugünkü satış/tahsilat ve kasa özeti kullanıcı isteğiyle KALDIRILDI.
2. **İşlem Gir**: üstte işlem seçici (Fatura / Tahsilat / Gider / Ödeme / Devir; İade ekranı kullanıcı isteğiyle KALDIRILDI, `iade` servisi ve eski kayıtlar durur); yalnızca seçilen ekran çizilir. FATURA: Satış, Alış ve iadeler tek başlıktadır; içinde etiketsiz seçici (`fatura_tur`) 2×2 düğmedir: üstte "🛒 Satış / 📥 Alış", altında "↩️ Satış iade / ↪️ Alış iade" (kullanıcı isteği; CSS grid). İADE ekranları (`iade_ekrani`) alış düzenindedir: Müşteri */Tedarikçi * → şu anki borç → Ürün ekle (satış iadesinde satış, alış iadesinde alış fiyatıyla; önek `siade_k_`/`aiade_k_`) → kartlar → özet ("Bu iade", "Önceki …", "İadeden sonra …") → Not ekle → "🧾 Fatura önizlemesi" (`tip="SATIS_IADE"`/`"ALIS_IADE"`) → çubukta "✔ İadeyi kaydet" (alış iadesinde stok yetmezse pasif) (yasal fatura kesilmez; uzun açıklama notu kullanıcı isteğiyle kaldırıldı). DEVİR: "👥 Cari / 📦 Stok / 🏦 Kasa / Banka" seçicisi (`devir_tur`): Cari devri (DEVIR, aşağıdaki kurallar); Stok devri (`stok.stok_devri`: programdan önceki depo stoğu, DEPO_GIRIS tipinde, açıklama "Devir (programdan önceki stok): …", çok kalemli; birim fiyat alış fiyatıdır, > 0 girilirse varyantın `alis_fiyat`ı güncellenir; kasa/cari yok, raporlara girmez); Kasa / Banka devri (ACILIS, `kasa.acilis_bakiyesi`; hesap yalnızca Nakit / Banka, POS yok; hesap başına tek kayıt, girilmişse bilgi notu ve Kasa > Açılış'tan (nakit) ya da Banka > Açılış'tan silme yolu); 📅 Yıl sonu (kullanıcı isteği): "Yıl sonu devir bakiyesi" başlığı, yıl seçici ("2026'dan 2027'ye devir"), bilgi notu "2026'dan 2027'ye devir bakiyesi" — yıl bittiyse 31.12 kapanışı, bitmediyse bugüne kadarki; `rapor.yil_sonu_devri`: Nakit/POS/her banka devreden, kasa+banka toplamı, stok adedi ve alış fiyatıyla değeri, bakiyesi ≠ 0 cariler (Bize borçlu / Biz borçluyuz); KAYIT YAZMAZ (bakiyeler yeni yıla kendiliğinden devreder). Kartla ödeme yalnızca Ödeme ekranında ("💳 Kredi kartı (şirket)"). SATIŞ FATURASI iki sayfadır (kullanıcı isteği): 1) önce Müşteri * seçilir (Perakende Müşteri listede yok); müşteri seçilmeden ürün kutusu açılmaz; seçilince altında "Şu anki borcu: X" (`cari.bakiye`; eksiyse "alacağı"); aynı sayfada ürünler, özet ve not; İNDİRİM alanı YOKTUR ve "Sepete ekle" düğmesi YOKTUR (kullanıcı isteği): "Ürün ekle" kutusundan ürün seçilince 1 adet, satış fiyatıyla sepete eklenir (aynı ürün yeniden seçilirse adedi artar), kutu boşalır; sepet KARTLARDIR (`kart_sepeti`, satış ve alışta ortak; tablo/`data_editor` YOK): her ürün çerçeveli kart — kalın ad, "Depoda N adet · satır tutarı", −/+ adet kutusu (`{onek}adet_{varyant}`, iki eşit sütun ki telefonda −/+ görünsün), birim fiyat (`tutar_girisi(..., gizli_etiket=True)`, `{onek}fiyat_{varyant}`), ✕ çıkar (`sil_{onek}{varyant}`; düğme anahtarı `sat_` ile BAŞLAMAZ, kalıcı önek düğmeye değer atayamaz); stok yetmezse kartta uyarı; altında özet kutusu ("Bu satış (N adet)", "Önceki borcu", "Satıştan sonra borcu"); "📝 Not ekle (isteğe bağlı)" açılır bölümünde açıklama (`sat_aciklama`); altında kapalı duran "🧾 Fatura önizlemesi" (kullanıcı isteği; `fis_pdf.onizleme_html`: PDF fişiyle aynı düzen ve bilgiler, Fiş No dahil, sepetle birlikte güncellenir, KAYIT YAZMAZ, not görünmez; satış, alış ve iadelerde); ödeme şekli seçicisi YOKTUR, satış YALNIZCA "Açık hesap (veresiye)" (`satis.acik_hesap_satis`) — peşin, taksitli, peşinat, taksit sayısı, vade ve ödeme hesabı/cariye aktar ekranda YOKTUR (servisler eski kayıtlar ve testler için durur); alttaki yapışkan çubukta "N ürün · M adet", toplam ve "✔ Satışı kaydet" yan yana (`alt_cubuk`; yapışma Streamlit'in `stLayoutWrapper` sarmalayıcısına uygulanır). ALIŞ FATURASI aynı düzendedir (kullanıcı isteği): Tedarikçi * → "Tedarikçiye borcumuz: X" → Ürün ekle (alış fiyatıyla, önek `alis_k_`) → kartlar → Ödeme (Veresiye / Peşin ödendi + ödeme hesabı) → özet ("Bu alış", "Önceki borcumuz", "Alıştan sonra borcumuz"; peşinde değişmez) → Not ekle → "🧾 Fatura önizlemesi" (`tip="ALIS"`; peşinde PDF gibi hesap durumu yazmaz) → çubukta "✔ Alışı kaydet"; hatalı fiyatta kaydet pasif. Kayıttan sonra satıştaki gibi "🧾 Alış özeti" (`alis_ozet` durumu, `fatura_ozeti_sayfasi`): Fiş No, ürünler, PDF / WhatsApp, "➕ Yeni alış". Stok devri de aynı kart sepetini kullanır (kullanıcı isteği: yanlış sayılan adet silinmeden kartta değiştirilir; önek `sdv_k_`, alış fiyatıyla); sayfa değişiminde `sat_` önekli değerler korunur. 2) Kayıttan sonra doğrudan "🧾 Satış özeti" (`satis_ozet` durumu: müşteri, tarih, ürünler, indirim, toplam, hesaba yazılan borç) ve "📲 PDF'i WhatsApp'tan gönder" + "⬇ PDF indir" (`views/ortak.pdf_paylas`, `fis_pdf.fis_pdf` sade fişi) ve "➕ Yeni satış". Son giderler listesi (`rapor.gider_listesi`, en yeni 5) yalnızca GEÇERLİ giderleri gösterir: silinen (iptal edilen) gider listeden kalkar (kullanıcı isteği); sütunlar Tarih, Kategori, Tutar, Nasıl, Açıklama. Varyant seçim kutusunda "Ürün – Renk – Ebat (Stok: N)" gösterilir. Açık hesap (veresiye) satışta vade SORULMAZ: kayıt için vade = bugün + 30 gün yazılır, ekranda özet kutusunda "Satıştan sonra borcu" gösterilir. Satış ekranında teslimat/montaj kaydı alanı YOKTUR (Teslimat ekranı kaldırıldı; servis `teslimat` parametresi isteğe bağlı kalır).
3. **Stok**: sekmeler Liste / Yeni ürün / Düzenle / Hareketler / Ekstre / Açıktan (emojisiz, telefonda tek satır). AÇIKTAN (kullanıcı isteği: iade ürünler için faturasız stok girişi/çıkışı): "📥 Açıktan giriş / 📤 Açıktan çıkış" seçicisi (`acik_yon`), fiyatsız kart sepeti (`kart_sepeti(..., fiyatsiz=True)`, önek `acik_giris_k_`/`acik_cikis_k_`), isteğe bağlı not, kaydet; YALNIZCA stok değişir, kasa ve cari YOK (hesaptan da düşülecekse Satış iade / Alış iade). Kayıt `stok.depoya_giris`/`depodan_cikis` ile, sebep `stok.ACIK_GIRIS`/`ACIK_CIKIS`; çıkışta stok yetmezse engellenir (eksi stok izni yoksa); altta "Kayıtlar" tablosu (`stok.acik_hareketler`, silinebilir); ürün ekstresinde "Açıktan giriş"/"Açıktan çıkış" yazar; birlikte düşen parça burada kendiliğinden eklenmez. EKSTRE (kullanıcı isteği: Cariler ekstresi gibi; `stok.urun_ekstresi(varyant_id, baslangic, bitis)`): ürün seçilir, 📅 (varsayılan tüm geçmiş, istenirse dönem → "Devreden"); çerçevede Giren / Çıkan adet, "Güncel stok: N adet · değer" (dönemde "Dönem sonu stok", değer = kalan × alış fiyatı); PDF / WhatsApp düğmesi kullanıcı isteğiyle YOK; tablo en yeni üstte: Tarih, İşlem (Satış / Alış / Açılış stoğu / Stok devri / Sayım / Depoya giriş / Depodan çıkış), Açıklama (satış/alışta cari adı · adet × birim fiyat), Giren, Çıkan, Kalan (yürüyen), İşlem no; iptal edilenler gizli; satırlar silinebilir, tek satır seçilince satış/alışsa fişi açılır (`views/ortak.fis_goster`). Liste: üstte Aktif ürün, Kritik seviyede, Stok değeri (alış) ve altında Stok değeri (satış) (kullanıcı isteği; Σ satış fiyatı × eksi olmayan stok, aktif ürünler); yalnızca arama kutusu (Kategori filtresi, "Sadece kritik" ve "Pasifleri göster" kullanıcı isteğiyle kaldırıldı), silinmemiş tüm ürünler, pasifler en altta gri, kritik turuncu, eksi stok kırmızı; tablo sütunları sırasıyla Ürün, Stok, (renkli ürün varsa Renkler), Alış, Satış fiyatı, Kritik seviye, Durum (kullanıcı isteği) (Kategori, Renk, Ebat sütunları kullanıcı isteğiyle YOK). Yeni ürün: ad*, alış fiyatı, satış fiyatı, açılış stoğu, kritik seviye → `urun_ekle_tam` (satışa hazır); isteğe bağlı "🎨 Renk / adet" (bkz. RENK / DÖŞEME); ebat, kategori ve açıklama SORULMAZ (aynı ad ikinci kez açılamaz). `st.form` KULLANILMAZ ki fiyat kutusundan çıkınca "3.000,00" biçimine girsin; kayıttan sonra `yu_surum` artar ve kutular boşalır. Düzenle: ürün seç ("Ürün – Renk – Ebat", pasifse "(pasif)") → aynı alanlar (açılış stoğu hariç) → `urun_duzenle`; Pasifleştir/Aktifleştir; 🗑 Ürünü sil. Hareketler (ürün seç → tarih, hareket, ±adet, kalan, açıklama; iptal edilen işlemin asıl ve IPTAL hareketleri HEP gizli). Varyant/Fiyat sekmesi kullanıcı isteğiyle KALDIRILDI (`varyant_ekle`, `varyant_fiyat_guncelle`, `varyant_aktiflik`, `urun_ekle`, `urun_guncelle`, `urun_sil` servisleri eski API olarak durur). Eski sebepli Depo giriş/çıkış ve Sayım sekmeleri kullanıcı isteğiyle KALDIRILDI; `depodan_cikis`/`depoya_giris` servislerini artık Açıktan sekmesi kullanır, `toplu_sayim`/`sayim_duzelt` ve geçmiş kayıtlar durur.
(Siparişler ve Kredi Kartları ekranları kullanıcı isteğiyle menüden ve koddan KALDIRILDI; `siparis` ve `kart` servisleri, sekmeleri ve eski kayıtları durur: iptal, cari silme kontrolü (açık sipariş), eski kart hareketlerinin adları çalışır.)
(Taksitler ve Teslimat ekranları kullanıcı isteğiyle menüden KALDIRILDI; `taksitler` ve `teslimatlar` sekmeleri, taksit planı, tahsilat dağıtımı ve iptal kuralları servislerde aynen çalışır, mevcut kayıtlar korunur.)
5. **Cariler**: müşteri/tedarikçi listesi ve bakiyesi; durum müşteri ve tedarikçide aynı dille yazılır: pozitif "Bize borçlu", negatif "Biz borçluyuz" (arayüzde "avans" kelimesi KULLANILMAZ); toplamlar cari tipine göre ayrı; listede cariye dokununca geçmiş alışverişleri (iptal edilmemiş satış/alış, en yeni önce: tarih, ürünler, tutar; `dokum.alisverisler`) açılır, satıra dokununca fişi görünür; sekmeler Liste / Yeni / Düzenle / Ekstre / Virman (telefonda tek satıra sığar); Virman sekmesi: Nereden, Nereye, tutar, açıklama, önce → sonra önizlemesi; cari ekle/düzenle (tip — müşteri/tedarikçi — yalnızca cariye hiç işlem girilmemişse değiştirilebilir; iptal edilmiş işlem de sayılır, `cari.islemi_var_mi`); hesap ekstresi GÜNLÜK DİLLE (`dokum.hesap_hareketleri`; 📅 düğmesi, varsayılan tüm geçmiş, istenirse tarih aralığı; iptal edilenler HEP gizli): müşteride sütunlar "Satış / borç" ve "Tahsilat", tedarikçide "Alış / borç" ve "Ödeme", her satırda İşlem (Satış / Alış / Tahsilat / Ödeme / İade / Devir / Cari virman), Açıklama (`dokum.satir_aciklamasi`: satış/alış/iadede ürünler DEĞİL fiş numarası, "0012 nolu satış" (kullanıcı isteği; bkz. FİŞ NO), diğerlerinde açıklama; para hareketinde nereden/nereye önde, ör. "Banka (Onb) — …"), Kalan (yürüyen bakiye, sayı), Durum (`dokum.durum_metni`: Bize borçlu / Biz borçluyuz / Kapalı); "Nasıl" sütunu ve "Aldığımız para / Para aldık" ifadeleri kullanıcı isteğiyle YOK; peşin satış/alış da görünür (mal ve para aynı satırda); üstte iki toplam ve "Güncel bakiye: X ₺ (Bize borçlu)" (`dokum.guncel_bakiye_metni`; dönem seçiliyse "Dönem sonu bakiyesi"), altında "📲 Ekstreyi PDF olarak WhatsApp'tan gönder" ve "⬇ PDF indir" (`fis_pdf.ekstre_pdf`, profesyonel A4 düzeni: solda logo + renkli işletme adı, sağda kahve renkte "HESAP EKSTRESİ", altında çizgi; Cari / tür ve Dönem / düzenleme tarihi; açık kahve başlıklı, zebra satırlı tablo Tarih, İşlem, Açıklama, Satış / borç, Tahsilat, Kalan, Durum; dönem seçiliyse ilk satır "Devreden"; en altta kalın Toplam satırı; SAĞ ALTTA çerçeveli "Güncel bakiye  X ₺ (Bize borçlu)" kutusu; üstte toplam/kalan YAZILMAZ; "fatura yerine geçmez" notu ve sayfa no; işlem no ve iletişim bilgisi YAZILMAZ; dosya adı ASCII); bir satıra dokununca altında o işlemin sade fişi açılır; ekstrenin altında "Son alışveriş": carinin en son satış/alışının sade fişi (`dokum.son_alisveris` + `dokum.fis_html`). Fiş yalnızca ne alındı/satıldı, ne zaman ve bedeli (ürün, adet, birim fiyat, indirim, toplam) gösterir; işlem no, taksit, vade, bakiye ve iletişim bilgisi YAZILMAZ; yazdırılabilir HTML olarak görünür, altında "📲 PDF'i WhatsApp'tan gönder" ve "⬇ PDF indir" vardır (`fis_pdf.fis_pdf`; PDF'te kullanıcı isteğiyle hesap durumu VARDIR: A5, solda logo + renkli işletme adı, sağda kahve "SATIŞ FİŞİ"/"ALIŞ FİŞİ", altında çizgi; cari adı ve tarih (kullanıcı isteğiyle "Müşteri"/"Tarih" başlık yazıları YOK); açık kahve başlıklı zebra ürün tablosu; açık kahve "Toplam" şeridi; altında sırasıyla "Bu satış" ve "Önceki borcu" (o işlemden hemen önceki bakiye = `i.bakiye − (borç − alacak)`; sonraki işlemler fişi değiştirmez; müşteride borcu/alacağı, tedarikçide borcumuz/alacağımız) ve koyu kahve zeminli beyaz yazılı belirgin "Satıştan sonra borcu" şeridi (`_ayrilma`: Alıştan/Tahsilattan…); iptal edilen işlemde hesap durumu yazılmaz; işlem no ve iletişim bilgisi yine YAZILMAZ), "fatura yerine geçmez" notu taşır, kullanıcı metinleri kaçışlanır, dosya adı ASCII. (Ayrıntılı tüm işlem dökümü `services/dokum.py` içinde servis olarak durur: `cari_dokumu`, `dokum_html`, `dokum_excel`.)
6. **Kasa** (YALNIZCA NAKİT, kullanıcı isteği: kasa ile banka ayrıldı; banka ve QNBpay hareketleri Banka ekranındadır): üstte "Kasa bakiyesi"; sekmeler Hareketler / Giderler / Gün sonu / Bankaya aktar / Açılış (emojisiz, telefonda tek satır). TARİH ARALIĞI ayrı Başlangıç/Bitiş kutularıyla DEĞİL, "💰 Kasa" başlığının yanındaki 📅 düğmesiyle seçilir (açılır kutuda tek aralık seçici, varsayılan son 30 gün; seçili aralık başlığın altında yazar) ve Hareketler ile Giderler sekmelerinin ikisine de uygulanır; Gün sonu kendi gün seçicisini kullanır. Hareketler: yalnızca NAKIT hareketleri, yürüyen bakiye (Hesap seçici ve Hesap sütunu YOK). GİDERLER sekmesi (`rapor.gider_listesi`, `GiderSatiri.hesap` = NAKIT olanlar): seçili tarih aralığındaki iptal edilmemiş NAKİTTEN ödenen giderler; kategori filtresi, toplam, kategori kırılımı; sütunlar Tarih, Kategori, Tutar (Açıklama ve İşlem no kullanıcı isteğiyle YOK); işlem kutusunda Sil'in altında "📄 Ekstre": seçilen giderlerin sade gider fişi (tarih, kategori, nereden ödendi, tutar, açıklama) tablonun altında açılır/kapanır, PDF/WhatsApp YOK (kullanıcı isteği) (bankadan ödenen giderler ve QNBpay kesintileri Banka hareketlerinde, hepsi Raporlar'da). Gün sonu: Nakit açılış/giriş/çıkış/kapanış ve işlem tipine göre net. BANKAYA AKTAR: nakit → seçilen banka (`kasa.virman(kaynak="NAKIT", hedef="BANKA", hedef_banka_id=…)`; hiç banka yoksa "önce banka ekleyin"). Açılış: yalnızca Nakit (bankalarınki Banka > Açılış'ta). Hareketler listesinde iptal edilen işlemin asıl ve iptal (ters) kasa hareketleri HEP GİZLİDİR (`rapor.kasa_dokumu(iptaller=False)`): giriş/çıkışa katılmaz, tutarları devire eklenir, dönem sonu bakiyesi değişmez. Kayıtlar tabloda durur.
6a. **Banka** (`views/banka.py`): sekmeler Hareketler / Kasaya aktar / Açılış / Kartlar / Bankalar. Hareketler: banka hesabının TÜM hareketleri (`rapor.kasa_dokumu(hesap="BANKA", banka=…)`): üstte banka süzgeci (Tümü / her banka / varsa "Banka (seçilmemiş)"); başlık yanındaki 📅 ile varsayılan "Tüm geçmiş", istenirse tarih aralığı; bakiye (seçili bankanınki), Giriş, Çıkış, Tümü'nde banka bazında bakiyeler; tablo Tarih, Saat, (Tümü'nde Banka), İşlem, Cari, Açıklama, Giriş, Çıkış, Bakiye (yürüyen); iptal edilenler HEP gizli; satırlar `silinebilir_tablo` ile silinebilir; işlem kutusunda Sil'in altında "📄 Hesap ekstresi" (`silinebilir_tablo(..., ek=…)`, `dokum.islem_carisi`): seçilen işlem(ler) tek bir silinmemiş cariye aitse Cariler > Ekstre o cariyle açılır (`_git_ekstre` durumu), carisiz işlemde (gider, virman, açılış) pasif. Eski POS hesabında hareket ya da bakiye varsa Hareketler süzgecinde "QNBpay (eski)" de çıkar (`kasa_dokumu(hesap="POS")`, bakiyesi, açıklama notu; satırlar silinebilir) ki bakiyenin nereden geldiği görülsün. KASAYA AKTAR: "Hangi bankadan? *" (aktif bankalar; eski POS hesabında bakiye kaldıysa "QNBpay (eski)" da çıkar, Hareketler'de bilgi notu), "Nereye?" (varsayılan Kasa, diğer bankalar), tutar, açıklama; `kasa.virman`, bakiye yetmezse engellemeyen uyarı. AÇILIŞ: her aktif banka (banka yoksa tek "Banka") ayrı satır, girilmiş açılışlar (pasif banka, eski POS dahil) tabloda silinebilir. KARTLAR (şirket kredi kartları): tablo Kart, Borç, Limit, Kalan limit, Durum; açılır bölümler "💸 Kart borcu öde", "📜 Kart hareketleri" (`kart.hareketler`, iptal edilenler gizli, satırlar silinebilir), "🧾 Başlangıç borcu" (`kart_acilis_borcu`, kart başına bir), "➕ Kart ekle" (ad + limit; kart numarası/CVV alanı YOK), "✏️ Kartı düzenle" (ad, limit, aktif; silinmez). Bankalar: liste (ad, bakiye, not, durum), "➕ Banka ekle", "✏️ Bankayı düzenle" (ad, not, aktif).
8. **Raporlar**: üstte Yıl / Ay seçimi (iki sekmeye de uygulanır); sekmeler Özet / Favoriler. FAVORİLER (kullanıcı isteği; `rapor.favoriler`, seçili ay): 🏆 Ayın favori ürünü (adede göre, ürünün renkleri birlikte; en çok giden rengi), 💰 En çok kazandıran (brüt kâr), 🎨 Favori renk, 👤 Ayın müşterisi (alışveriş tutarı), 📅 En iyi gün (satış tutarı), En çok satan 5 ürün (renk dağılımıyla), En çok alışveriş yapan 5 müşteri; satış iadeleri düşülür (en iyi gün hariç), iptaller ve birlikte düşen parçalar sayılmaz; satış yoksa (ya da tek bir bilgi eksikse) kartlar, 5 ürün sırası ve müşteri tablosu yine görünür, karşılığında "Veri yok" yazar (kullanıcı isteği: sayfa boş durmasın); kartlar `st.html`, kullanıcı metinleri kaçışlanır. ÖZET: aylık satış, brüt kâr (satış − birim_maliyet×adet), giderler, net; en çok satan varyantlar (taksit tahsilat oranı kartları kullanıcı isteğiyle ekrandan KALDIRILDI; `rapor.taksit_tahsilat_orani` servisi durur); Excel olarak indir (tüm sekmeler tek dosya, openpyxl). Kullanıcı metinleri metin hücresi olarak yazılır, asla formül olmaz; tutar/adet kolonları sayı kalır.
9. **Ayarlar**: gider kategorileri, eksi stok izni, POS komisyon oranları (tek çekim … 9 taksit), satış / alış fişi numarasını sıfırlama, WhatsApp mesaj şablonu, işlem geçmişi (log) görüntüleme, işlem iptali (tarih aralığı 📅 ile, varsayılan son 30 gün). İŞLEM GEÇMİŞİ: yalnızca 📅 tarih düğmesi (varsayılan "Tüm geçmiş"); Eylem / Ara / Kullanıcı filtreleri kullanıcı isteğiyle KALDIRILDI; sütun sırası Zaman, Eylem, Detay, Kullanıcı, Kayıt ("Durum" sütunu kaldırıldı). SİLİNEN (iptal edilen) İŞLEMLER GÖSTERİLMEZ (kullanıcı isteği): `kayit_id`si iptal edilmiş bir işleme ait satırlar — işlemin kendi satırı ve onu silen IPTAL satırı — listeden gizlenir; log kaydı tabloda durur, silinmez. İşlem geçmişi tablosunda kutucuk vardır (`silinebilir_tablo`): `kayit_id` bir işleme aitse satır silinebilir (iptal + ters kayıt; stok, kasa/banka, cari, taksit, tahsilat dağıtımı ve bağlı POS komisyonu birlikte geri alınır; silme sırası ne olursa olsun tümü silinince bakiyeler başlangıca döner, `tests/test_log_silme.py`); ayar/ürün/cari satırlarında silinecek işlem yoktur. Log kaydı silinmez; silme yeni bir IPTAL satırı ekler ve ikisi de listeden kalkar. Alış iptali varyantın son alış fiyatını geri almaz (Stok > Düzenle'den değiştirilir).

TABLODAN SİLME (`views/ortak.silinebilir_tablo`): işlem satırları gösteren tablolarda (Kasa Hareketler ve Giderler, Stok Hareketler, Cariler ekstre ve geçmiş alışverişler, İşlem Gir son giderler, Banka, Ayarlar > İşlem geçmişi) her satırın başında kutucuk vardır (çoklu seçim). Kutucuk işaretlenince tablonun HEMEN ALTINDA çerçeveli işlem kutusu açılır: "N satır seçildi — ne yapılsın?", "🗑 Sil" ve "✖ Seçimi kaldır" düğmeleri (araç çubuğuna simge/JS EKLENMEZ). Cariler ekstresi ve geçmiş alışverişlerde tek satır seçiliyse o işlemin fişi de görünür. "🗑 Sil"e basınca onay penceresi (`st.dialog`) işaretli işlemleri, uyarıları/engelleri ve isteğe bağlı sebebi gösterir; "Evet, sil" her işlemi `iptal.iptal_et` ile iptal eder (kayıt tablodan SİLİNMEZ, ters kayıt yazılır; iptal edilenler listelerde gizli olduğu için satır kaybolur). Başarıdan sonra tablo seçimleri temizlenir (`tablo_anahtari` sürümü artar). Kasa Açılış tablosu da böyledir (girilmemiş satırda silinecek kayıt yoktur).
Kayıt listeleri de aynı kutuyu kullanır (`secimli_tablo` + `islem_kutusu`; düğmeler sekmeye geçişte `st.tabs(key=…)` ile ilgili sekmeyi açar ve seçimi oraya taşır):
- Cariler listesi (tek seçim): Hesap ekstresi, Düzenle, WhatsApp'tan yaz (telefon varsa), 🗑 Cariyi sil (onay penceresi, bkz. CARİ SİLME); geçmiş alışverişler altında açılır.
- Stok listesi (çoklu): tek seçimde ✏️ Düzenle ve 📜 Hareketler; her zaman Pasifleştir/Aktifleştir (`stok.kalem_aktiflik`) ve 🗑 Sil (onay penceresi, `stok.kalem_sil`).
Salt özet tablolarda (raporlar, kritik stok, gün sonu, kategori kırılımı, ödeme planı önizlemesi) kutucuk yoktur.

Arayüz kuralları: NAKIT hesabı arayüzde, fişte, ekstrede ve Excel'de "Kasa" diye yazılır, "Nakit" yazılmaz (kullanıcı isteği; kayıt değeri yine NAKIT; `HESAP_AD` sözlükleri); "İptal edilenleri göster" anahtarı HİÇBİR ekranda YOKTUR (kullanıcı isteği): iptal edilen işlemler listelerde hep gizlidir, kayıtlar tabloda durur (servislerdeki `iptaller=True` seçeneği eski API olarak kalır); LİSTE/RAPOR FİLTRESİNDEKİ tarih aralıkları ayrı Başlangıç/Bitiş kutularıyla DEĞİL, 📅 düğmesiyle seçilir (`views/ortak.takvim(key, gun=…, tum_gecmis=…)`: açılır kutuda "Tüm geçmiş" anahtarı + tek aralık seçici, yanında seçili aralık yazar; Kasa ve Banka başlık yanında aynı düzeni kullanır); kayıt girişindeki tarihler (vade, devir/açılış tarihi, gün sonu günü) tek tarih kutusu kalır; açıklama ve sebep alanlarının HİÇBİRİ zorunlu değildir (etiketlerinde * olmaz, boş bırakılınca kayıt engellenmez); geniş düzen (`layout="wide"`), telefonda (390 px) da kullanılabilir olmalı; taksit/teslimat kartlarında müşteri, vade/tarih, kalan/durum önde, işlem no ve notlar açılır bölümde; tarihler gg.aa.yyyy; tutarlar "1.234,56 ₺"; tutar girişleri `views/ortak.tutar_girisi` ile yapılır: metin kutusudur (number_input binlik ayıracı gösteremez), kutudan çıkınca "10.000,00" biçimine girer, Türkçe yazımı `utils/para.tutar_coz` okur, belirsiz/hatalı yazımda kutunun altında uyarı çıkar ve o çalıştırmada hiçbir kayıt yapılmaz (form içinde de); telefonda rakam klavyesi açılır (`inputmode="decimal"`); adet/taksit sayısı gibi küçük tam sayılar +/− düğmeli sayı kutusu kalır; seçim kutularında (selectbox/multiselect) listeden seçenek seçilince (dokunma ya da Enter) kutudan çıkılır: telefonda klavye kapanır, imleç kalmaz (`views/ortak._SECIM_KLAVYESI`, `stil_yukle` her sayfada ekler; yazarak arama aynen çalışır); her kayıttan sonra `st.toast` ile onay; hatalar Türkçe ve anlaşılır.

Telefonda uygulama gibi kullanım ("Ana Ekrana Ekle"): `static/` klasöründeki simgeler (logodaki madalyon, logonun koyu zemin tonunda; "B&K home" yazısı küçük boyutta okunmadığı için simgede yok; maskable sürümde madalyon güvenli alanda; simge değişince `?v=N` sürümü artırılır) ve `manifest.webmanifest` (`display: standalone`, ad "B&K Home") `/app/static/` altından sunulur; `views/ortak.stil_yukle` her sayfada (giriş ekranı dahil) `apple-touch-icon`, `manifest` ve `apple-mobile-web-app-*` etiketlerini uygulama belgesine ve — Streamlit Cloud çerçevesi aynı alan adında olduğu için — en üst belgeye ekler. Telefonda veri/önbellek TUTULMAZ, tüm veri Google Sheets'tedir. İleride ayrı bir PWA arayüzüne geçilirse `services/` ve Sheets verisi aynen kullanılır.

## 7. Güvenlik ve gizlilik (ZORUNLU)

- İlk kurulum: secrets'ta hiç `[app]/[auth]/[gcp]` yoksa giriş yerine `core/kurulum.py` yardımcısı gösterilir; girdilerden secrets metnini üretir, hiçbir değeri saklamaz/loglamaz. Secrets girilince bir daha görünmez. `?tani=1` her durumda tanılamayı gösterir.
- Giriş: `st.login()` ile Google OIDC. `st.user.is_logged_in` değilse yalnızca giriş butonu göster ve `st.stop()`.
- Beyaz liste: `st.secrets["app"]["allowed_emails"]` içindeki e-postalar dışındaki herkese "Yetkiniz yok" göster, `st.logout` butonu ver, `st.stop()`. Kontrol `app.py` en başta, her sayfadan önce çalışır.
- Sırlar yalnızca `st.secrets` üzerinden okunur. Kodda, testlerde, README'de gerçek anahtar, e-posta, tablo kimliği OLMAZ.
- `.gitignore` en az: `.streamlit/secrets.toml`, `*.json` (servis hesabı anahtarı), `__pycache__/`, `.venv/`, `*.xlsx`.
- Müşteriden yalnızca ad, telefon, adres tutulur. TC kimlik no, kart bilgisi, IBAN için ALAN AÇMA.
- Hata mesajlarında ve loglarda müşteri telefonu/adresi yazdırma.
- `seed_demo.py` yalnızca sahte veri üretir ve gerçek tabloya yazmadan önce onay ister.

## 8. Google Sheets erişimi

- `SheetsRepo` gspread ile bağlanır. Servis hesabı bilgisi secrets'ta TEK PARÇA JSON METNİ olarak durur: `json.loads(st.secrets["gcp"]["service_account_json"])` ile okunur ve `gspread.service_account_from_dict(...)` ile kullanılır. Tablo kimliği: `st.secrets["app"]["spreadsheet_id"]`.
- Secrets yapısı (değerler örnektir, gerçekleri yalnızca Streamlit Cloud'da durur):
  ```toml
  [app]
  spreadsheet_id = "..."
  allowed_emails = ["...", "..."]
  [auth]
  redirect_uri = "..."
  cookie_secret = "..."
  client_id = "..."
  client_secret = "..."
  server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"
  [gcp]
  service_account_json = '''{ ... }'''
  ```
- Okuma: uygulamada tüm sekmeler TEK istekte (`values_batch_get`) okunur ve `st.cache_data(ttl=300)` ile önbelleğe alınır; önbellek anahtarında yazım sayacı vardır, her yazmadan sonra önbellek temizlenir (süre yalnızca tabloya elle yapılan değişiklikleri etkiler). Kilit içindeki taze okuma da tek toplu istektir. Açılıştaki şema kontrolü hazır tabloda 2 istektir (sekme listesi + tüm başlık satırları); yalnızca eksik/hatalı sekme tek tek hazırlanır. Sekme başına okuma (`_oku_ham`) yalnızca önbelleksiz kullanımda (betikler, testler) kalır.
- İşlem yazımı: `uygula` → tek `batchUpdate` (appendCells + updateCells, metin `stringValue`, sayı `numberValue`; formül yorumlanmaz).
- Kota hatası (429) alınırsa üstel bekleme ile en fazla 3 deneme.
- `MemoryRepo`: aynı arayüz, sözlük tabanlı; testlerde ve `APP_MODE=demo` ile yerel denemede kullanılır.
- UYANIK TUTMA: ücretsiz Streamlit Cloud ~12 saat ziyaretsiz kalan uygulamayı uyutur. `.github/workflows/uyanik_tut.yml` her 6 saatte bir (ve elle "Run workflow") `scripts/uyanik_tut.mjs`'i çalıştırır: uygulamayı gerçek tarayıcıyla (çalıştırıcıdaki Chrome + `playwright-core`, yalnızca iş akışında kurulur, uygulama bağımlılığı DEĞİL) açar, "Yes, get this app back up!" düğmesi varsa basar, uygulama yüklenene kadar (en çok 5 dk) bekler; giriş yapmaz. Adres depo sırrı `UYGULAMA_ADRESI`'nden okunur (koda/günlüğe yazılmaz). Zamanlanmış çalışmada iş akışı API ile yeniden etkinleştirilir (herkese açık depoda 60 gün sessizlikte kapanmasın). Ücretsizdir (herkese açık depoda Actions dakikası ücretsiz).
- `scripts/init_sheets.py`: eksik sekmeleri oluşturur, başlıkları yazar; Perakende Müşteri OLUŞTURMAZ (eski tablodaysa bir kez silindi işaretler). Mevcut veriye dokunmaz (idempotent).

## 9. Geliştirme fazları

Her fazın sonunda: `pytest` geçer, `streamlit run app.py` hatasız açılır, değişiklik commit edilir. Bir fazı bitirmeden diğerine geçme.

- **Faz 0 – İskelet**: klasörler, requirements, .gitignore, config.toml, auth + beyaz liste, Repo arayüzü + MemoryRepo + SheetsRepo, schema.py, init_sheets.py, boş sayfalarla navigasyon.
- **Faz 1 – Stok ve Cariler**: ürün/varyant/cari CRUD, stok hesaplama, sayım düzeltme.
- **Faz 2 – Alış, Peşin Satış, Gider**: işlem servisleri ve İşlem Gir ekranı; testler (stok azalır/artar, kasa doğru).
- **Faz 3 – Taksit**: taksitli satış, plan üretimi (kuruş farkı testi), tahsilat dağıtımı, Taksitler ekranı, WhatsApp linki, Ödeme.
- **Faz 4 – Ana Sayfa, Kasa, Teslimat**.
- **Faz 5 – Raporlar, Excel indir, İptal/ters kayıt, Ayarlar, log ekranı**.

Zorunlu testler (en az): taksit bölme ve kuruş farkı; ay sonu vadeleri (31 Ocak → 28/29 Şubat); yetersiz stokta satış engeli; tahsilatın en eski taksitten dağıtılması; iptalin tüm bakiyeleri sıfırlaması; telefon normalizasyonu; atomik yazım, kopan bağlantı/kaybolan yanıt sonrası güvenli yeniden deneme, yarım iptalin tamamlanması, eşzamanlı satış/tahsilat (`tests/test_guvenilirlik.py`).

## 10. Yapma listesi

- Ücretli servis, SMS API, e-fatura entegrasyonu ekleme.
- Veriyi uygulama klasörüne (CSV/SQLite) kaydetme — Streamlit Cloud dosya sistemi kalıcı değil.
- Kayıt silme.
- Sırları koda veya commit'e koyma.
- Yeni bağımlılık eklemeden önce sor.
