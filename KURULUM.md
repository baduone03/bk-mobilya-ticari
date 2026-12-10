# BK Mobilya — Adım Adım Kurulum ve İlk Kullanım Kılavuzu

Bu kılavuz programı **sıfırdan, yalnızca tarayıcı kullanarak** canlıya almak ve
düzenli kullanmaya başlamak içindir. Bilgisayara Python kurmak gerekmez: uygulama ilk
açılışta Google Sheets tablosundaki sekmeleri ve başlıkları kendisi oluşturur.

Toplam süre: yaklaşık 45–60 dakika. Hepsi ücretsizdir.

> **Güvenlik kuralı:** Aşağıda elde edeceğiniz anahtar dosyası, client secret ve tablo
> kimliği yalnızca Streamlit Cloud'daki **Secrets** kutusuna yazılır. GitHub'a, WhatsApp'a,
> e-postaya koymayın; ekran görüntüsünü paylaşmayın.

---

## Kontrol listesi (sırayla)

- [ ] 0. Hazırlık: Google hesabı, GitHub hesabı, uygulama adı
- [ ] 1. Google Sheets tablosunu oluştur
- [ ] 2. Google Cloud: proje + API'ler + servis hesabı + anahtar
- [ ] 3. Tabloyu servis hesabıyla paylaş
- [ ] 4. Google ile giriş (OAuth) ayarı
- [ ] 5. Secrets metnini hazırla
- [ ] 6. Streamlit Cloud'da yayınla
- [ ] 7. İlk giriş ve kontrol
- [ ] 8. Programa başlangıç verilerini gir
- [ ] 9. Telefona kısayol ekle
- [ ] 10. Yayın sonrası kontroller

---

## 0. Hazırlık

1. Programı yönetecek **bir Google hesabı** seçin (ör. dükkânın Gmail'i). Tablo ve Google
   Cloud projesi bu hesapta duracak.
2. Programa girecek iki kişinin **Gmail adreslerini** not edin (Doğukan ve dayısı).
   Yalnızca bu adresler girebilecek.
3. **GitHub** hesabınızla bu repoya erişebildiğinizi kontrol edin.
4. Bir **uygulama adı** seçin; adres bu olacak: `https://UYGULAMA-ADI.streamlit.app`
   (ör. `bk-mobilya-ticari`; küçük harf, tire kullanılabilir). Bu adresi 4. ve 6. adımda
   aynen kullanacaksınız.

## 1. Google Sheets tablosu

1. [sheets.google.com](https://sheets.google.com) → **Boş** tablo → adı: `BK Mobilya Veri`.
2. Adres çubuğundaki adres şuna benzer:
   `https://docs.google.com/spreadsheets/d/`**`1AbC...xyz`**`/edit`
   Kalın kısım **tablo kimliğidir**; bir kenara not edin.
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
5. Servis hesabının e-posta adresini kopyalayın
   (`bk-mobilya-sheets@...iam.gserviceaccount.com`).

> Kuruluş politikası "anahtar oluşturma kapalı" derse kişisel Gmail ile açılmış bir
> projede deneyin.

## 3. Tabloyu servis hesabıyla paylaş

1. 1. adımdaki tabloyu açın → sağ üst **Paylaş**.
2. 2.5'te kopyaladığınız servis hesabı adresini yazın → yetki **Düzenleyen** →
   "Bildirim gönder" işaretini kaldırın → **Paylaş**.

## 4. Google ile giriş (OAuth)

Aynı Google Cloud projesinde:

1. **APIs & Services → OAuth consent screen** (yeni arayüzde **Google Auth Platform**):
   - Uygulama adı: `BK Mobilya`, destek e-postası: kendi adresiniz.
   - Kitle / User type: **External**.
   - **Test users** bölümüne iki kişinin Gmail adresini ekleyin.
   - Yayın durumu "Testing" kalabilir; iki kişilik kullanım için yeterlidir.
2. **Credentials → Create credentials → OAuth client ID** (yeni arayüzde **Clients → Create client**):
   - Tür: **Web application**, ad: `BK Mobilya Web`.
   - **Authorized redirect URIs** → ekleyin:
     `https://UYGULAMA-ADI.streamlit.app/oauth2callback`
     (0.4'te seçtiğiniz ad; sonunda `/` yok).
   - **Create** → çıkan **Client ID** ve **Client secret** değerlerini not edin.

## 5. Secrets metnini hazırlayın

Bir not defterinde (Not Defteri / TextEdit "düz metin") aşağıdaki şablonu doldurun.
Word kullanmayın: tırnakları kıvrık tırnağa çevirir ve giriş bozulur.

```toml
[app]
spreadsheet_id = "1. ADIMDAKI TABLO KIMLIGI"
allowed_emails = ["birinci@gmail.com", "ikinci@gmail.com"]

[auth]
redirect_uri = "https://UYGULAMA-ADI.streamlit.app/oauth2callback"
cookie_secret = "EN AZ 32 KARAKTERLIK RASTGELE METIN"
client_id = "4. ADIMDAKI CLIENT ID"
client_secret = "4. ADIMDAKI CLIENT SECRET"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"

[gcp]
service_account_json = '''
BURAYA 2.4'TE INEN JSON DOSYASININ TAMAMI ({ ile baslayip } ile biter)
'''
```

İpuçları:
- `cookie_secret`: rastgele uzun bir metin; ör. bir şifre üreticiden 40 karakterlik
  harf+rakam. Bir kez belirleyin ve değiştirmeyin (değişirse herkes yeniden giriş yapar).
- JSON dosyasını not defteriyle açın, **hepsini** kopyalayıp üç tek tırnak (`'''`)
  arasına yapıştırın. İçindeki `\n` işaretlerine dokunmayın.
- Tırnaklar düz olmalı: `"` ve `'`.
- E-postaları küçük harfle yazın.

## 6. Streamlit Community Cloud'da yayınlama

1. [share.streamlit.io](https://share.streamlit.io/) → **GitHub ile giriş** → depoya erişim izni verin.
2. **Create app → Deploy a public app from GitHub** (repo özel olsa da bu seçenek):
   - Repository: `baduone03/bk-mobilya-ticari`
   - Branch: `main`
   - Main file path: `app.py`
   - **App URL**: 0.4'te seçtiğiniz ad (redirect URI ile birebir aynı olmalı).
3. **Advanced settings**:
   - Python version: **3.12**
   - **Secrets** kutusuna 5. adımdaki metnin tamamını yapıştırın → **Save**.
4. **Deploy**. İlk açılış 2–5 dakika sürebilir.

> `APP_MODE` diye bir ayar **eklemeyin**; eklenirse giriş atlanır ve veriler kalıcı olmaz.

## 7. İlk giriş ve kontrol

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
| "Veri tablosuna bağlanılamadı" / sekme bulunamadı | Tablo servis hesabıyla **Düzenleyen** olarak paylaşılmamış (3. adım), tablo kimliği yanlış veya Sheets/Drive API açılmamış (2.2). |
| Secrets biçim hatası | Kıvrık tırnak, eksik `'''` veya `[app]` gibi başlık hatası. `?tani=1` satır numarasını gösterir. |

Secrets'ı değiştirmek için: share.streamlit.io → uygulama → **⋮ → Settings → Secrets** → Save
(uygulama birkaç saniyede kendini yeniden başlatır).

## 8. Başlangıç verileri (bu sırayla)

Tek seferlik; sonra günlük kullanıma geçilir.

1. **Ayarlar → Genel**: gider kategorilerini (Kira, Elektrik, Nakliye, Maaş, Diğer…) ve
   WhatsApp mesajını kontrol edin. "Eksi stoğa izin ver" kapalı kalsın.
2. **Kasa → Açılış bakiyesi**: bugün kasada olan nakit, bankadaki para ve POS'ta bekleyen
   tutarı ayrı ayrı girin. Her hesap için bir kez girilir.
3. **Cariler**: tedarikçileri ekleyin. Size borcu olan müşterileri ekleyin.
4. **Stok**: ürünleri, sonra her ürünün varyantlarını (renk + ebat, alış/satış fiyatı,
   kritik seviye) ekleyin. Dükkândaki mevcut adedi varyant eklerken **Açılış stoğu**
   alanına yazın. Sonradan fark çıkarsa **Sayım düzeltme** kullanın.
5. **Programdan önceki borçlar/taksitler**: programda "eski borç devri" için ayrı bir
   işlem **yoktur**. Satış olarak girilirse stok ve bu ayın satış/kâr raporu bozulur.
   Bu yüzden eski taksitleri şimdilik defterden takip edip yeni satışları programa girin;
   eski borçların da programda görünmesi istenirse bunun için ayrı bir "Devir bakiyesi"
   özelliği eklenmesi gerekir.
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

## 9. Telefona kısayol

- **iPhone (Safari):** uygulama adresini açın → Paylaş → **Ana Ekrana Ekle**.
- **Android (Chrome):** ⋮ → **Ana ekrana ekle**.

Bir kez Google ile giriş yaptıktan sonra uygulama giriş çerezini saklar; her açılışta
tekrar giriş istememesi beklenir (bkz. 10. adım).

## 10. Yayın sonrası kontroller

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

## Güncelleme ve bakım

- Kodda yapılan değişiklik GitHub'da `main` dalına birleştirildiğinde Streamlit Cloud
  uygulamayı kendiliğinden günceller. Yeni sürüm yeni sekme gerektirirse onu da ilk
  açılışta kendisi ekler; mevcut verilere dokunmaz.
- Yetkili kişi değişirse: Secrets'ta `allowed_emails` ve Google Cloud'da **Test users**
  listesini birlikte güncelleyin.
- Anahtar dosyası kaybolur ya da sızarsa: Google Cloud → servis hesabı → Keys → eskisini
  silin, yenisini oluşturun, Secrets'taki `service_account_json`'u değiştirin.
