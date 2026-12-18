# BK Mobilya — Adım Adım Kurulum ve İlk Kullanım Kılavuzu

Bu kılavuz programı **sıfırdan, yalnızca tarayıcı kullanarak** canlıya almak ve
düzenli kullanmaya başlamak içindir. Bilgisayara Python kurmak gerekmez: uygulama ilk
açılışta Google Sheets tablosundaki sekmeleri ve başlıkları kendisi oluşturur.

Toplam süre: yaklaşık 45–60 dakika. Hepsi ücretsizdir.

> **Güvenlik kuralı:** Aşağıda elde edeceğiniz anahtar dosyası, client secret ve tablo
> kimliği yalnızca uygulamanın **İlk kurulum** ekranına ve Streamlit Cloud'daki **Secrets**
> kutusuna yazılır. GitHub'a, WhatsApp'a,
> e-postaya koymayın; ekran görüntüsünü paylaşmayın.

---

## Kontrol listesi (sırayla)

- [ ] 0. Hazırlık: Google hesabı, GitHub hesabı, uygulama adı
- [ ] 1. Google Sheets tablosunu oluştur
- [ ] 2. Google Cloud: proje + API'ler + servis hesabı + anahtar
- [ ] 3. Streamlit Cloud'da yayınla (henüz ayarsız) → "İlk kurulum" ekranı açılır
- [ ] 4. Google ile giriş (OAuth) ayarı — yönlendirme adresini kurulum ekranından alın
- [ ] 5. Kurulum ekranında secrets metnini üret, tabloyu paylaş, Secrets'a yapıştır
- [ ] 6. İlk giriş ve kontrol
- [ ] 7. Programa başlangıç verilerini gir (kasa, cariler, **devir bakiyeleri**, stok)
- [ ] 8. Telefona kısayol ekle
- [ ] 9. Yayın sonrası kontroller

## 0. Hazırlık

1. Programı yönetecek **bir Google hesabı** seçin (ör. dükkânın Gmail'i). Tablo ve Google
   Cloud projesi bu hesapta duracak.
2. Programa girecek iki kişinin **Gmail adreslerini** not edin (Doğukan ve dayısı).
   Yalnızca bu adresler girebilecek.
3. **GitHub** hesabınızla bu repoya erişebildiğinizi kontrol edin.
4. Bir **uygulama adı** seçin; adres bu olacak: `https://UYGULAMA-ADI.streamlit.app`
   (ör. `bk-mobilya-ticari`; küçük harf, tire kullanılabilir). Bu adı 3. adımda kullanacaksınız.

## 1. Google Sheets tablosu

1. [sheets.google.com](https://sheets.google.com) → **Boş** tablo → adı: `BK Mobilya Veri`.
2. Adres çubuğundaki adres şuna benzer:
   `https://docs.google.com/spreadsheets/d/`**`1AbC...xyz`**`/edit`
   Bu adresi olduğu gibi bir kenara kopyalayın (kurulum ekranı kimliği kendisi ayıklar).
3. Tabloya elle hiçbir şey yazmayın. Sekmeleri program oluşturacak.

## 2. Google Cloud: servis hesabı (programın tabloya yazması için)

1. [console.cloud.google.com](https://console.cloud.google.com/) → üstte proje seçici →
   **Yeni proje** → ad: `bk-mobilya` → Oluştur. Projenin seçili olduğundan emin olun.
2. Sol menü **APIs & Services → Library**:
   - `Google Sheets API` → **Enable**
   - `Google Drive API` → **Enable**
3. **IAM & Admin → Service Accounts → Create service account**
   - Ad: `bk-mobilya-sheets` → **Create and continue** → rol seçmeyin → **Done**.
4. Oluşan servis hesabına tıklayın → **Keys → Add key → Create new key → JSON → Create**.
   Bilgisayara bir `.json` dosyası iner. **Bu dosya şifre gibidir.**
5. Tabloyu bu servis hesabıyla paylaşmayı 5. adımda yapacaksınız; kurulum ekranı hangi
   adresle paylaşılacağını size gösterecek.

> Kuruluş politikası "anahtar oluşturma kapalı" derse kişisel Gmail ile açılmış bir
> projede deneyin.

## 3. Streamlit Community Cloud'da yayınlama (ilk kez, ayarsız)

1. [share.streamlit.io](https://share.streamlit.io/) → **GitHub ile giriş** → depoya erişim izni verin.
2. **Create app → Deploy a public app from GitHub** (repo özel olsa da bu seçenek):
   - Repository: `baduone03/bk-mobilya-ticari`
   - Branch: `main`
   - Main file path: `app.py`
   - **App URL**: 0.4'te seçtiğiniz ad.
3. **Advanced settings → Python version: 3.12**. Secrets kutusunu **boş bırakın**.
4. **Deploy**. İlk açılış 2–5 dakika sürebilir.
5. Uygulama **"BK Mobilya — İlk kurulum"** ekranıyla açılır. Bu ekran yalnızca ayarlar
   henüz girilmemişken görünür; girdiğiniz hiçbir bilgiyi kaydetmez. Sekmeyi açık bırakın.
   Ekranda "Google Cloud'da 'Authorized redirect URI' olarak bunu girin:" satırındaki
   adresi (`https://UYGULAMA-ADI.streamlit.app/oauth2callback`) kopyalayın.

> `APP_MODE` diye bir ayar **eklemeyin**; eklenirse giriş atlanır ve veriler kalıcı olmaz.

## 4. Google ile giriş (OAuth)

2. adımdaki Google Cloud projesinde:

1. **APIs & Services → OAuth consent screen** (yeni arayüzde **Google Auth Platform**):
   - Uygulama adı: `BK Mobilya`, destek e-postası: kendi adresiniz.
   - Kitle / User type: **External**.
   - **Test users** bölümüne iki kişinin Gmail adresini ekleyin.
   - Yayın durumu "Testing" kalabilir; iki kişilik kullanım için yeterlidir.
2. **Credentials → Create credentials → OAuth client ID** (yeni arayüzde **Clients → Create client**):
   - Tür: **Web application**, ad: `BK Mobilya Web`.
   - **Authorized redirect URIs** → 3.5'te kopyaladığınız adresi yapıştırın.
   - **Create** → çıkan **Client ID** ve **Client secret** değerlerini kopyalayın.

## 5. Ayarları (secrets) kurulum ekranıyla hazırlayın

1. 3.5'teki **İlk kurulum** ekranına dönün ve doldurun:
   - Uygulama adresi: kendiliğinden dolu gelir.
   - Google Sheets tablo adresi: 1. adımdaki tablonun adres çubuğundaki adresi, olduğu gibi.
   - Gmail adresleri: giriş yapacak iki kişi, virgülle.
   - Client ID ve Client secret: 4.2'den.
   - Servis hesabı JSON: 2.4'te inen dosyayı **not defteriyle** açın, tamamını kopyalayıp yapıştırın.
2. **Secrets metnini hazırla**'ya basın. Eksik/yanlış bir şey varsa kırmızı uyarıyla söyler.
   `cookie_secret` gibi teknik değerleri kendisi üretir.
3. Ekranın söylediği servis hesabı adresiyle Google Sheets tablosunu **Paylaş →
   Düzenleyen** olarak paylaşın ("Bildirim gönder" işaretini kaldırın).
4. Üretilen metnin sağ üstündeki **kopyala** simgesine basın →
   share.streamlit.io → uygulama → **⋮ → Settings → Secrets** → yapıştırın → **Save**.
5. Bir dakika bekleyip uygulama sayfasını yenileyin: **Google ile giriş yap** düğmesi gelmelidir.

> Metni WhatsApp'a, e-postaya veya GitHub'a koymayın; yalnızca Secrets kutusuna yapıştırın.
> Kurulum ekranını kapatırsanız sorun değil: secrets girilene kadar uygulama adresinde
> yeniden açılır.

### Elle hazırlamak isterseniz

Şablon depodaki `.streamlit/secrets.toml.example` dosyasındadır. Not defterinde doldurun
(Word kullanmayın: tırnakları bozar); `cookie_secret` için 40+ karakterlik rastgele
harf/rakam yazın; servis hesabı JSON'unu `'''` … `'''` arasına bütün olarak yapıştırın.

## 6. İlk giriş ve kontrol

1. `https://UYGULAMA-ADI.streamlit.app` adresini açın → **Google ile giriş yap**.
2. "Google bu uygulamayı doğrulamadı" uyarısı çıkarsa: **Gelişmiş → BK Mobilya'ya git
   (güvenli değil)**. Bu, uygulamanın "Testing" durumunda olmasından kaynaklanır; normaldir.
3. Ana Sayfa açılmalı. Google Sheets tablosunu yenileyin: `urunler`, `islemler`, `kasa_hareketleri`
   gibi sekmeler ve `cariler` içinde **Perakende Müşteri** oluşmuş olmalı.
   Boş "Sayfa1" sekmesini silebilirsiniz.
4. İkinci kişi de kendi telefonundan giriş yapıp denesin.

### Giriş olmazsa

Adresin sonuna `?tani=1` ekleyin: `https://UYGULAMA-ADI.streamlit.app/?tani=1`
Ekran, sırları göstermeden hangi ayarın eksik/hatalı olduğunu ✅/❌ ile listeler.

| Görülen | Sebep / çözüm |
|---|---|
| `redirect_uri_mismatch` | 4.2'deki adres ile secrets'taki `redirect_uri` ve gerçek uygulama adresi birebir aynı değil (http/https, sonda `/`). |
| `access_denied` / "erişim engellendi" | Gmail adresi 4.1'de **Test users** listesinde değil. |
| "Yetkiniz yok" | Adres `allowed_emails` içinde yok veya yanlış yazılmış. |
| "Veri tablosuna bağlanılamadı" / sekme bulunamadı | Tablo servis hesabıyla **Düzenleyen** olarak paylaşılmamış (5.3), tablo adresi yanlış veya Sheets/Drive API açılmamış (2.2). |
| Secrets biçim hatası | Kıvrık tırnak, eksik `'''` veya `[app]` gibi başlık hatası. `?tani=1` satır numarasını gösterir. |

Secrets'ı değiştirmek için: share.streamlit.io → uygulama → **⋮ → Settings → Secrets** → Save
(uygulama birkaç saniyede kendini yeniden başlatır).

## 7. Başlangıç verileri (bu sırayla)

Tek seferlik; sonra günlük kullanıma geçilir.

1. **Ayarlar → Genel**: gider kategorilerini (Kira, Elektrik, Nakliye, Maaş, Diğer…) ve
   WhatsApp mesajını kontrol edin. "Eksi stoğa izin ver" kapalı kalsın.
2. **Kasa → Açılış bakiyesi**: bugün kasada olan nakit, bankadaki para ve POS'ta bekleyen
   tutarı ayrı ayrı girin. Her hesap için bir kez girilir.
3. **Cariler**: tedarikçileri ekleyin. Size borcu olan müşterileri ekleyin.
4. **Stok**: ürünleri, sonra her ürünün varyantlarını (renk + ebat, alış/satış fiyatı,
   kritik seviye) ekleyin. Dükkândaki mevcut adedi varyant eklerken **Açılış stoğu**
   alanına yazın. Sonradan fark çıkarsa **Sayım düzeltme** kullanın.
5. **Programdan önceki borç ve alacaklar → İşlem Gir → 📒 Devir.** Defterdeki her cari
   için bir kez, **bugün itibarıyla kalan** tutarı girin:
   - Durum seçenekleri carinin tipine göre çıkar: *Müşteri bize borçlu* / *Müşterinin bizde
     alacağı (avans)* / *Tedarikçiye borcumuz* / *Tedarikçide avansımız*.
   - Müşterinin eski taksitleri sürüyorsa **Kalan tutarı taksitlere böl**'ü açın; kalan taksit
     sayısını ve **sıradaki taksitin vadesini** girin. Vadesi geçmiş taksitler hemen
     "Geciken" listesine düşer, WhatsApp hatırlatması ve tahsilat normal çalışır.
   - Devir kasaya ve stoğa dokunmaz, satış/kâr raporuna girmez (o satışlar geçmişte yapıldı).
   - Aynı cariye ikinci kez devir girerken ekran uyarır. Yanlış girdiyseniz
     **Ayarlar → İşlem iptali** ile iptal edip doğrusunu girin.
   - Devirleri bitirince **Cariler** ekranındaki toplamları defterinizle karşılaştırın.
6. İlk günlük işlemi deneyin: küçük bir **Gider** girin, kasada düştüğünü görün, sonra
   **Ayarlar → İşlem iptali** ile iptal edip kasanın geri geldiğini görün.

### Günlük kullanım özeti

| Ne oldu? | Nereye? |
|---|---|
| Ürün sattım | Ana Sayfa → **Satış gir** (Peşin / Taksitli / Açık hesap) |
| Müşteri ödeme yaptı | Ana Sayfa → **Tahsil et** veya Taksitler → kart → Tahsil et |
| Mal aldım | İşlem Gir → Alış |
| Tedarikçiye para verdim | İşlem Gir → Ödeme |
| Kira/elektrik/nakliye | İşlem Gir → Gider |
| POS'tan bankaya geçti, nakit yatırdım | Kasa → Virman |
| Yanlış girdim | Ayarlar → İşlem iptali (silinmez, ters kayıt atılır) |
| Mal teslim edildi | Teslimat → Teslim edildi |
| Gün sonu | Kasa → Gün sonu |
| Yedek | Raporlar → Excel dosyasını hazırla (haftada bir önerilir) |

Kurallar:
- Google Sheets tablosuna **elle yazmayın, satır silmeyin, başlıkları değiştirmeyin.**
- Kaydet'e bastıktan sonra "Kaydediliyor…" bitene kadar bekleyin. İnternet koparsa
  çıkan **İşlemin durumunu kontrol et** düğmesine basın; aynı işlemi baştan girmeyin.
- Program yasal fatura kesmez; fatura GİB portalından ayrıca kesilir.

## 8. Telefona kısayol

- **iPhone (Safari):** uygulama adresini açın → Paylaş → **Ana Ekrana Ekle**.
- **Android (Chrome):** ⋮ → **Ana ekrana ekle**.

Bir kez Google ile giriş yaptıktan sonra uygulama giriş çerezini saklar; her açılışta
tekrar giriş istememesi beklenir (bkz. 9. adım).

## 9. Yayın sonrası kontroller

İlk hafta içinde bir kez yapın:

- [ ] Telefonda giriş yap → tarayıcıyı **1 dk**, **3 dk**, **5 dk** arka planda bırakıp dön:
      menü giriş istemeden açılmalı.
- [ ] Sayfayı yenile: yine giriş istemeden açılmalı.
- [ ] Kenar menüsünde **Çıkış yap** → giriş ekranı gelmeli.
- [ ] Listede olmayan bir Gmail ile dene → "Yetkiniz yok" görülmeli.
- [ ] İlk gerçek satış, tahsilat ve bir iptal sonrası Google Sheets'te ilgili satırlar
      tam ve **tek** olarak görünmeli.
- [ ] Raporlar → Excel indir → dosya açılıyor mu?

Uygulama uzun süre kullanılmazsa Streamlit Cloud onu uyutur; açarken "Yes, get this app
back up" düğmesine basmak yeterlidir, veriler Google Sheets'te durduğu için kaybolmaz.

### Uygulamayı uyanık tutma (GitHub ile, ücretsiz)

Depodaki `.github/workflows/uyanik_tut.yml` her 6 saatte bir uygulamayı açar; uyuyorsa
uyandırır. Bir kez şu ayar yapılır:

1. GitHub'da depo → **Settings** → **Secrets and variables** → **Actions** →
   **New repository secret**.
2. Name: `UYGULAMA_ADRESI`, Secret: uygulamanın adresi (`https://UYGULAMA-ADI.streamlit.app`)
   → **Add secret**.
3. **Actions** sekmesi → solda **Uygulamayı uyanık tut** → **Run workflow** ile bir kez
   deneyin; yeşil tik "Uygulama zaten uyanıktı" ya da "Uygulama uyandırıldı" demektir.

## Güncelleme ve bakım

- Kodda yapılan değişiklik GitHub'da `main` dalına birleştirildiğinde Streamlit Cloud
  uygulamayı kendiliğinden günceller. Yeni sürüm yeni sekme gerektirirse onu da ilk
  açılışta kendisi ekler; mevcut verilere dokunmaz.
- Yetkili kişi değişirse: Secrets'ta `allowed_emails` ve Google Cloud'da **Test users**
  listesini birlikte güncelleyin.
- Anahtar dosyası kaybolur ya da sızarsa: Google Cloud → servis hesabı → Keys → eskisini
  silin, yenisini oluşturun, Secrets'taki `service_account_json`'u değiştirin.
