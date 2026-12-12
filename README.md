# BK Mobilya Ticari Program

BK Mobilya için web tabanlı ön muhasebe + stok + taksit takip programı
(Streamlit + Google Sheets). Satış, alış, tahsilat, ödeme ve gider tek ekrandan girilir;
stok, kasa, cari bakiyeler ve taksitler otomatik güncellenir.

- **Yasal fatura kesmez**; fatura GİB portalından ayrıca kesilir.
- Maliyet: sıfır (Streamlit Community Cloud + Google Sheets, ücretsiz katmanlar).
- **İlk kurulum için adım adım kılavuz: [`KURULUM.md`](KURULUM.md)** (yalnızca tarayıcı yeterli).
- Ayrıntılı şartname ve iş kuralları: [`CLAUDE.md`](CLAUDE.md).

## Ekranlar

Ana Sayfa · İşlem Gir (Satış / Tahsilat / Gider / Alış / Ödeme / İade / Devir) · Stok · Taksitler ·
Cariler · Kasa · Teslimat · Raporlar (Excel indir) · Ayarlar (iptal, işlem geçmişi)

---

## 1. Yerel deneme (giriş ve Google hesabı gerekmez)

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

APP_MODE=demo streamlit run app.py                  # boş, bellekte
APP_MODE=demo DEMO_VERI=1 streamlit run app.py      # sahte örnek veriyle
```

Demo modunda Google girişi atlanır, veriler bellekte tutulur ve uygulama kapanınca silinir.
Windows PowerShell'de: `$env:APP_MODE="demo"; streamlit run app.py`

Testler:

```bash
pytest
```

---

## 2. Canlı kurulum özeti

Aşağıdaki adımlar bir kez yapılır. Örneklerdeki `...` ve büyük harfli değerler yer tutucudur;
**gerçek anahtarları, e-postaları ve tablo kimliğini hiçbir zaman repoya koymayın.**

### 2.1 Google Sheets ve servis hesabı (veri deposu)

1. [Google Cloud Console](https://console.cloud.google.com/)'da bir proje açın.
2. **APIs & Services → Library**: *Google Sheets API* ve *Google Drive API*'yi etkinleştirin.
3. **IAM & Admin → Service Accounts → Create**: bir servis hesabı oluşturun (rol gerekmez).
4. Servis hesabında **Keys → Add key → JSON**: anahtar dosyası iner.
   Bu dosyayı repoya koymayın (`*.json` zaten `.gitignore`'da); içeriği 2.3'te secrets'a gider.
5. Google Drive'da boş bir Google Sheets tablosu oluşturun. **Paylaş** ile servis hesabının
   e-posta adresine (`...@...iam.gserviceaccount.com`) **Düzenleyen** yetkisi verin.
6. Tablo kimliği, tablo adresindeki `/d/` ile `/edit` arasındaki metindir.

### 2.2 Google ile giriş (OIDC)

1. **APIs & Services → OAuth consent screen**: uygulama adını girin, tür *External*;
   test kullanıcılarına iki kullanıcının Google hesabını ekleyin.
2. **Credentials → Create credentials → OAuth client ID → Web application**.
   *Authorized redirect URIs* alanına ekleyin:
   - yerel: `http://localhost:8501/oauth2callback`
   - canlı: `https://UYGULAMA-ADI.streamlit.app/oauth2callback`
3. Çıkan *Client ID* ve *Client secret* 2.3'te kullanılır.

### 2.3 Sırlar (secrets)

Yapı `.streamlit/secrets.toml.example` dosyasındadır. Yerelde bu dosyayı
`.streamlit/secrets.toml` olarak kopyalayıp doldurun (bu dosya commit **edilmez**);
canlıda aynı içeriği Streamlit Cloud'da **App settings → Secrets** alanına yapıştırın.

```toml
[app]
spreadsheet_id = "TABLO_KIMLIGI"
allowed_emails = ["kullanici1@example.com", "kullanici2@example.com"]

[auth]
redirect_uri = "https://UYGULAMA-ADI.streamlit.app/oauth2callback"
cookie_secret = "UZUN_RASTGELE_METIN"
client_id = "GOOGLE_OAUTH_CLIENT_ID"
client_secret = "GOOGLE_OAUTH_CLIENT_SECRET"
server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"

[gcp]
service_account_json = '''{ "type": "service_account", "...": "..." }'''
```

- `allowed_emails`: yalnızca bu adresler girebilir; diğerleri "Yetkiniz yok" görür.
- `cookie_secret` için uzun rastgele bir metin üretin, ör. `python -c "import secrets; print(secrets.token_hex(32))"`.
- `service_account_json`: 2.1'de inen JSON dosyasının **tüm içeriği**, tek parça metin olarak.

### 2.4 Sekmeleri oluşturma

Yerelde, doldurulmuş `.streamlit/secrets.toml` ile bir kez çalıştırın:

```bash
python scripts/init_sheets.py
```

Eksik sekmeleri ve başlıkları oluşturur, varsayılan ayarları ve "Perakende Müşteri" carisini
ekler. **Mevcut veriye dokunmaz**; yeni sürüm yeni sekme getirdiğinde tekrar çalıştırmanız
yeterlidir. Tablodaki boş "Sayfa1" sekmesini isterseniz elle silebilirsiniz.

İsteğe bağlı: ayrı bir **test** tablosuna sahte veri yüklemek için
`python scripts/seed_demo.py` (önce tablo adını sorar; gerçek tabloya çalıştırmayın).
Yazmadan denemek için `python scripts/seed_demo.py --kuru`.

### 2.5 Streamlit Community Cloud'a yayınlama

1. [share.streamlit.io](https://share.streamlit.io/) → **New app** → bu repo, dal ve `app.py`.
2. **Advanced settings → Secrets**: 2.3'teki içeriği yapıştırın.
3. Yayınlandıktan sonra uygulama adresinin 2.2'deki redirect URI ile aynı olduğunu kontrol edin.

> `APP_MODE` değişkenini Streamlit Cloud'da **tanımlamayın** (secrets'ın en üst düzeyine de
> yazmayın): tanımlanırsa giriş atlanır ve veriler bellekte tutulur.

---

## 3. Kullanım notları

- **Kayıt silinmez.** Hatalı işlem Ayarlar → İşlem iptali ile ters kayıtla geri alınır.
  Ödemesi alınmış taksitli satış iptal edilince ödenen tutar müşterinin alacağı (avans)
  olarak kalır; para geri verildiyse İşlem Gir → Müşteriye iade ile kaydedin.
- **İlk kurulum:** Kasa → Açılış bakiyesi sekmesinden Nakit/Banka/POS'taki mevcut parayı girin.
- **Virman:** POS'tan bankaya geçen para veya bankaya yatırılan nakit Kasa → Virman ile girilir;
  gelir/gider sayılmaz.
- **Yedek:** Raporlar → "Excel dosyasını hazırla" tüm sekmeleri tek `.xlsx` dosyasında indirir.
- **WhatsApp:** Taksitler ekranındaki buton hazır mesajla WhatsApp'ı açar; mesaj otomatik
  gönderilmez. Mesaj şablonu Ayarlar'dan değiştirilir.
- Google Sheets'e elle veri yazmayın; başlık satırlarını değiştirmeyin.
- **Telefona uygulama gibi ekleme:** veriler yine Google Sheets'te kalır, telefonda veri tutulmaz.
  - iPhone: Safari'de uygulamayı açın → Paylaş → **Ana Ekrana Ekle** → Ekle. "BK Mobilya"
    simgesiyle tam ekran açılır. İlk açılışta Google ile bir kez giriş yapılır (ana ekran
    uygulamasının girişi Safari'den ayrıdır). Giriş ekranında takılırsa simgeyi silip tekrar
    ekleyin ve "Web Uygulaması Olarak Aç" seçeneğini kapatın: o zaman Safari'de açılır.
  - Android: Chrome'da açın → ⋮ → **Ana ekrana ekle / Uygulamayı yükle**.

## 4. Klasör yapısı

- `app.py` – giriş, beyaz liste, menü
- `core/` – şema (tek kaynak), kimlik üretimi, veri erişimi (`MemoryRepo`, `SheetsRepo`), giriş
- `services/` – iş kuralları (Streamlit'ten bağımsız, testli); `kasa.py` açılış/virman, `iade.py` müşteriye iade
- `views/` – ekranlar
- `utils/` – para, tarih, telefon yardımcıları
- `scripts/` – `init_sheets.py`, `seed_demo.py`
- `static/` – telefon ana ekranı için simgeler ve `manifest.webmanifest` (`/app/static/` altından sunulur)
- `tests/` – pytest (servisler `MemoryRepo` ile)
