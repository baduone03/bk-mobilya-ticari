// Streamlit Community Cloud'daki uygulamayı uyanık tutar.
//
// Ücretsiz Streamlit Cloud, bir süre (yaklaşık 12 saat) hiç ziyaret edilmeyen uygulamayı
// uyutur; sonra açan kişi "Yes, get this app back up!" düğmesine basıp beklemek zorunda
// kalır. Bu betik uygulamayı gerçek bir tarayıcıyla açar (yalın HTTP isteği uygulamayı
// uyanık saymaz), uyuyorsa uyandırma düğmesine basar ve uygulama yüklenene kadar bekler.
//
// GitHub Actions (.github/workflows/uyanik_tut.yml) düzenli aralıklarla çalıştırır.
// Adres UYGULAMA_ADRESI ortam değişkeninden okunur (GitHub'da depo sırrı); günlüğe yazılmaz.
// Giriş yapılmaz: giriş ekranının açılması uygulamayı uyanık tutmaya yeter.
//
// Elle deneme: UYGULAMA_ADRESI=https://… node scripts/uyanik_tut.mjs

import { createRequire } from "node:module";

const adres = (process.env.UYGULAMA_ADRESI || "").trim();
if (!/^https?:\/\//.test(adres)) {
  console.error("UYGULAMA_ADRESI tanımlı değil. GitHub > Settings > Secrets and variables > " +
                "Actions > New repository secret: ad UYGULAMA_ADRESI, değer uygulamanın adresi " +
                "(https://….streamlit.app).");
  process.exit(1);
}

// GitHub'da playwright-core kurulur; yerelde kurulu playwright da olur.
const gerekli = createRequire(import.meta.url);
let pw;
try { pw = gerekli("playwright-core"); } catch { pw = gerekli("playwright"); }
const { chromium } = pw;

const UYANDIR = /get this app back up|wake.*up/i;          // uyku ekranındaki düğme
const YUKLENDI = '[data-testid="stApp"], [data-testid="stAppViewContainer"]';

async function uygulamaGorundu(sayfa) {
  // Uygulama çoğu zaman Streamlit Cloud çerçevesinin içinde (iframe) açılır.
  for (const f of sayfa.frames()) {
    if (await f.locator(YUKLENDI).count().catch(() => 0)) return true;
  }
  return false;
}

async function uyandirmaDugmesi(sayfa) {
  for (const f of sayfa.frames()) {
    const d = f.getByRole("button", { name: UYANDIR });
    if (await d.count().catch(() => 0)) return d.first();
  }
  return null;
}

const tarayici = await chromium.launch({
  headless: true,
  ...(process.env.CHROME_YOLU ? { executablePath: process.env.CHROME_YOLU } : {}),
});
let sonuc = 1;
try {
  const sayfa = await tarayici.newPage();
  await sayfa.goto(adres, { waitUntil: "domcontentloaded", timeout: 90_000 });

  let uyandirildi = false;
  const bitis = Date.now() + 5 * 60_000;                  // en çok 5 dakika bekle
  while (Date.now() < bitis) {
    if (await uygulamaGorundu(sayfa)) {
      sonuc = 0;
      break;
    }
    const d = !uyandirildi && await uyandirmaDugmesi(sayfa);
    if (d) {
      console.log("Uygulama uyuyordu; uyandırma düğmesine basıldı, açılması bekleniyor…");
      await d.click();
      uyandirildi = true;
    }
    await sayfa.waitForTimeout(5_000);
  }
  if (sonuc === 0) {
    await sayfa.waitForTimeout(15_000);                    // oturum bağlansın
    console.log(uyandirildi ? "Uygulama uyandırıldı ve açık." : "Uygulama zaten uyanıktı.");
  } else {
    console.error("Uygulama 5 dakikada açılmadı. Streamlit Cloud panelinden kontrol edin.");
  }
} catch (e) {
  console.error("Uygulama açılamadı:", e.message);
} finally {
  await tarayici.close();
}
process.exit(sonuc);
