# BK Mobilya Ticari Program

BK Mobilya için web tabanlı ön muhasebe + stok + taksit takip programı
(Streamlit + Google Sheets). Yasal fatura kesmez; fatura GİB portalından kesilir.
Ayrıntılı şartname: `CLAUDE.md`.

## Yerel deneme (girişsiz, sahte veri)

```bash
pip install -r requirements.txt
APP_MODE=demo streamlit run app.py
```

Demo modunda Google girişi atlanır ve veriler bellekte tutulur (uygulama kapanınca silinir).
`APP_MODE` değişkenini Streamlit Cloud'da **tanımlamayın**.

## Testler

```bash
pytest
```

## Canlı kurulum (Streamlit Community Cloud)

1. Google Cloud'da bir servis hesabı oluşturun, JSON anahtarını indirin
   (dosyayı repoya koymayın; `*.json` zaten `.gitignore`'da).
2. Boş bir Google Sheets tablosu açın ve servis hesabının e-postasıyla **Düzenleyen** olarak paylaşın.
3. Google OAuth istemcisi (Web uygulaması) oluşturun; yönlendirme adresi
   `https://<uygulama-adresi>/oauth2callback`.
4. `.streamlit/secrets.toml.example` dosyasını örnek alarak sırları
   Streamlit Cloud → App settings → Secrets alanına girin.
5. Sekmeleri bir kez oluşturun (yerelde, `.streamlit/secrets.toml` ile):
   ```bash
   python scripts/init_sheets.py
   ```
   Betik idempotenttir: eksik sekmeleri ve başlıkları ekler, mevcut veriye dokunmaz.
   Yeni bir sürüm yeni sekme getirdiyse (ör. `tahsilat_dagitimlari`) betiği tekrar
   çalıştırmanız yeterlidir.

## Klasör yapısı

- `app.py` – giriş, beyaz liste, menü
- `core/` – şema, kimlik üretimi, veri erişimi (`MemoryRepo`, `SheetsRepo`), auth
- `services/` – iş kuralları (Streamlit'ten bağımsız)
- `views/` – ekranlar
- `utils/` – para, tarih yardımcıları
- `scripts/` – kurulum betikleri
- `tests/` – pytest
