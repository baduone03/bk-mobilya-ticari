"""Ana Sayfa: işletme logosu (ortalanmış, koyu kartta) ve kritik stok.

Logo `static/logo.jpg` (enableStaticServing ile /app/static/) özgün dosyadır, yeniden
sıkıştırılmaz. Logonun kendi koyu zeminiyle aynı tonda bir kartın içinde durur; kenarları
kart zeminine yumuşakça erir.
"""
import html

import streamlit as st

from services import stok
from views.ortak import bekleyen_bildirimi_goster, repo

bekleyen_bildirimi_goster()
R = repo()

st.html("""
<style>
  /* Logonun kendi koyu zemini ile aynı tonda kart: logo kenarları bu zemine erir. */
  .bk-kapak { display: flex; justify-content: center; border-radius: 20px;
              padding: 22px 12px; overflow: hidden;
              background: linear-gradient(160deg, #31353a 0%, #25282c 40%, #16191c 72%,
                                          #121417 100%);
              box-shadow: 0 10px 28px rgba(0,0,0,.25); }
  /* Görselde madalyon ve yazı 13 px sağda, üstte 64 px boşluk var: kırpıp ortalıyoruz. */
  .bk-logo { width: min(300px, 76vw); aspect-ratio: 640 / 590; overflow: hidden; }
  .bk-logo img { display: block; width: 100%; height: auto; margin-top: -8.4%;
                 transform: translateX(-2.03%);
                 -webkit-mask-image:
                   linear-gradient(to right, transparent 2%, #000 16%, #000 84%, transparent 98%),
                   linear-gradient(to bottom, transparent 4%, #000 12%, #000 98.5%, transparent);
                 -webkit-mask-composite: source-in;
                 mask-image:
                   linear-gradient(to right, transparent 2%, #000 16%, #000 84%, transparent 98%),
                   linear-gradient(to bottom, transparent 4%, #000 12%, #000 98.5%, transparent);
                 mask-composite: intersect; }
</style>
<div class="bk-kapak"><div class="bk-logo">
  <img src="app/static/logo.jpg" alt="B&amp;K Home logosu">
</div></div>
""")



# --- Kritik stok -----------------------------------------------------------------
kritik = stok.kritik_varyantlar(R)
if not kritik:
    govde = '<div class="bk-bos">✓ Kritik seviyede ürün yok</div>'
else:
    govde = "".join(
        f'<div class="bk-satir"><span class="ad">'
        f'{html.escape(" – ".join(p for p in (v.urun_ad, v.renk, v.ebat) if p))}</span>'
        f'<span class="adet{" eksi" if v.stok < 0 else ""}">{v.stok}'
        f'<small> / kritik {v.kritik_seviye}</small></span></div>'
        for v in kritik)
st.html(f"""
<style>
  .bk-kart {{ border: 1px solid rgba(0,0,0,.10); border-radius: 14px; overflow: hidden;
              margin-top: 18px; background: #fff; }}
  .bk-kart .bas {{ display: flex; justify-content: space-between; align-items: center;
                   padding: 12px 16px; font-weight: 700; font-size: 1.05rem;
                   border-bottom: 1px solid rgba(0,0,0,.08); background: #faf6f0; }}
  .bk-kart .rozet {{ background: {"#c2410c" if kritik else "#1f6b4a"}; color: #fff;
                     border-radius: 999px; padding: 2px 10px; font-size: .85rem; }}
  .bk-satir {{ display: flex; justify-content: space-between; gap: 12px;
               padding: 11px 16px; border-bottom: 1px solid rgba(0,0,0,.06); }}
  .bk-satir:last-child {{ border-bottom: 0; }}
  .bk-satir .ad {{ overflow-wrap: anywhere; }}
  .bk-satir .adet {{ font-weight: 700; color: #c2410c; white-space: nowrap; }}
  .bk-satir .adet.eksi {{ color: #b91c1c; }}
  .bk-satir small {{ font-weight: 400; color: #888; }}
  .bk-bos {{ padding: 14px 16px; color: #1f6b4a; }}
</style>
<div class="bk-kart">
  <div class="bas"><span>Kritik stok</span><span class="rozet">{len(kritik)}</span></div>
  {govde}
</div>
""")
