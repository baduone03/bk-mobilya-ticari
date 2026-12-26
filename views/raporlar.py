from datetime import date
from html import escape

import pandas as pd
import streamlit as st

from core.repo import RepoHatasi
from services import rapor
from utils.para import tl
from utils.tarih import bugun, gosterim, simdi
from views.ortak import bekleyen_bildirimi_goster, metrik, repo

bekleyen_bildirimi_goster()
R = repo()
g = bugun()

AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos",
         "Eylül", "Ekim", "Kasım", "Aralık"]

st.title("📊 Raporlar")

c1, c2, _ = st.columns([1, 1, 2])
yil = c1.selectbox("Yıl", list(range(g.year, g.year - 6, -1)), key="rapor_yil")
ay = c2.selectbox("Ay", list(range(1, 13)), index=g.month - 1, key="rapor_ay",
                  format_func=lambda a: AYLAR[a - 1])
bas, bit = rapor.ay_araligi(yil, ay)

tab_ozet, tab_favori = st.tabs(["Özet", "Favoriler"], key="rapor_sekme")

with tab_ozet:
    o = rapor.donem_ozeti(R, bas, bit)

    st.subheader(f"{AYLAR[ay - 1]} {yil}")
    m1, m2, m3, m4 = st.columns(4)
    metrik(m1, "Satış", tl(o.satis), f"{o.satis_sayisi} satış · indirim sonrası")
    metrik(m2, "Brüt kâr", tl(o.brut_kar), f"Maliyet {tl(o.maliyet)}")
    metrik(m3, "Giderler", tl(o.gider))
    metrik(m4, "Net", tl(o.net), "Brüt kâr − giderler")

    k1, k2 = st.columns(2)
    with k1:
        st.markdown("**En çok satanlar (bu ay)**")
        cok = rapor.en_cok_satanlar(R, bas, bit)
        if cok:
            st.dataframe(pd.DataFrame([{
                "Ürün": c.etiket, "Adet": c.adet, "Ciro": tl(c.ciro), "Brüt kâr": tl(c.brut_kar),
            } for c in cok]), hide_index=True)
            st.caption("Ciro satır fiyatlarından hesaplanır; işlem indirimi ürünlere dağıtılmaz.")
        else:
            st.info("Bu ay satış yok.")
    with k2:
        st.markdown("**Giderler (kategoriye göre)**")
        kirilim = rapor.gider_kirilimi(R, bas, bit)
        if kirilim:
            st.dataframe(pd.DataFrame([{"Kategori": k, "Tutar": tl(v)} for k, v in kirilim.items()]),
                         hide_index=True)
        else:
            st.info("Bu ay gider yok.")

    st.divider()
    st.subheader(f"{yil} yılı aylık özet")
    aylar = rapor.aylik_ozet(R, yil)
    satirlar = [{
        "Ay": AYLAR[i], "Satış adedi": a.satis_sayisi, "Satış": tl(a.satis), "Maliyet": tl(a.maliyet),
        "Brüt kâr": tl(a.brut_kar), "Gider": tl(a.gider), "Net": tl(a.net),
    } for i, a in enumerate(aylar) if yil < g.year or i < g.month]
    toplam = rapor.donem_ozeti(R, date(yil, 1, 1), date(yil, 12, 31))
    satirlar.append({"Ay": "TOPLAM", "Satış adedi": toplam.satis_sayisi, "Satış": tl(toplam.satis),
                     "Maliyet": tl(toplam.maliyet), "Brüt kâr": tl(toplam.brut_kar),
                     "Gider": tl(toplam.gider), "Net": tl(toplam.net)})
    st.dataframe(pd.DataFrame(satirlar), hide_index=True)
    st.caption("İptal edilen işlemler raporlara dahil edilmez. Brüt kâr = satış − (satış anındaki "
               "alış fiyatı × adet).")

    st.divider()
    st.subheader("⬇️ Excel olarak indir")
    st.caption("Tüm sekmeler tek dosyada (yedek olarak da saklayabilirsiniz).")
    if st.button("Excel dosyasını hazırla", key="excel_hazirla"):
        try:
            st.session_state["_excel"] = (rapor.excel_disa_aktar(R), simdi())
        except RepoHatasi as e:
            st.error(f"Dosya hazırlanamadı: {e}")
    if "_excel" in st.session_state:
        veri, zaman = st.session_state["_excel"]
        st.download_button(
            f"bk-mobilya-{zaman:%Y%m%d-%H%M}.xlsx dosyasını indir", data=veri,
            file_name=f"bk-mobilya-{zaman:%Y%m%d-%H%M}.xlsx", type="primary",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        st.caption(f"Hazırlanma: {gosterim(zaman)} {zaman:%H:%M}")

# ---------------------------------------------------------------------------
# Favoriler (kullanıcı isteği): ayın favori ürünü, rengi, müşterisi, en iyi günü
# ---------------------------------------------------------------------------
_FAVORI_STIL = """<style>
.fv-b{background:#8b5a2b;color:#fff;border-radius:14px;padding:16px 18px;margin-bottom:10px}
.fv-b .et{font-size:14px;opacity:.85}.fv-b .ad{font-size:24px;font-weight:700;margin:4px 0}
.fv-g{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:6px}
.fv-k{background:#faf6f0;border:1px solid #e6dccf;border-radius:14px;padding:12px 14px;
min-width:0;overflow-wrap:anywhere}
.fv-k .et{font-size:13px;color:#7a6a58}.fv-k .ad{font-size:17px;font-weight:700;margin:3px 0}
.fv-k .al{font-size:13px;color:#7a6a58}
.fv-s{margin:12px 0}.fv-s .us{display:flex;justify-content:space-between;gap:10px}
.fv-s .al{font-size:13px;color:#7a6a58}
.fv-c{background:#f0e8dd;border-radius:6px;height:8px;margin:5px 0 3px}
.fv-c div{background:#8b5a2b;border-radius:6px;height:8px}
.fv-k.yok .ad,.fv-s.yok b{color:#a89a88;font-weight:500}
</style>"""
GUNLER = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]


VERI_YOK = "Veri yok"


def _kart(etiket: str, bilgi: tuple[str, str] | None, aciklama: str) -> str:
    """Favori kartı; bilgi yoksa kart yine görünür: "Veri yok" + kartın ne gösterdiği."""
    ad, alt = bilgi or (VERI_YOK, aciklama)
    return (f"<div class='fv-k{'' if bilgi else ' yok'}'><div class='et'>{etiket}</div>"
            f"<div class='ad'>{escape(ad)}</div><div class='al'>{escape(alt)}</div></div>")


def _urun_satiri(sira: int, x: rapor.FavoriUrun | None, en_cok: int) -> str:
    if x is None:
        return (f"<div class='fv-s yok'><div class='us'><b>{sira}. {VERI_YOK}</b><b>—</b></div>"
                "<div class='fv-c'></div></div>")
    renkler = " · " + escape(", ".join(f"{r} {n}" for r, n in x.renkler[:4])) if x.renkler else ""
    return (f"<div class='fv-s'><div class='us'><b>{sira}. {escape(x.ad)}</b>"
            f"<b>{x.adet} adet</b></div><div class='fv-c'>"
            f"<div style='width:{max(4, round(100 * x.adet / en_cok))}%'></div></div>"
            f"<div class='al'>{tl(x.ciro)}{renkler}</div></div>")


with tab_favori:
    f = rapor.favoriler(R, bas, bit)
    st.subheader(f"{AYLAR[ay - 1]} {yil} favorileri")
    u = f.urunler[0] if f.urunler else None
    if u:
        ad, alt = u.ad, f"{u.adet} adet satıldı · {tl(u.ciro)}"
    else:
        ad, alt = VERI_YOK, "Bu ay satış yapılınca en çok satan ürün burada görünür"
    html = (f"<div class='fv-b'><div class='et'>🏆 Ayın favori ürünü</div>"
            f"<div class='ad'>{escape(ad)}</div><div>{alt}</div>"
            + (f"<div class='et'>En çok {escape(u.renkler[0][0])} ({u.renkler[0][1]} adet)</div>"
               if u and u.renkler else "") + "</div>")
    k, renk = f.en_karli, f.renkler[0] if f.renkler else None
    m, gun = f.musteriler[0] if f.musteriler else None, f.gun
    kartlar = (
        _kart("💰 En çok kazandıran", k and (k.ad, f"{tl(k.brut_kar)} brüt kâr"),
              "En çok kâr bırakan ürün")
        + _kart("🎨 Favori renk", renk and (renk[0], f"{renk[1]} adet"), "En çok satılan renk")
        + _kart("👤 Ayın müşterisi", m and (m[0], f"{tl(m[1])} · {m[2]} satış"),
                "En çok alışveriş yapan müşteri")
        + _kart("📅 En iyi gün", gun and (f"{gun[0].day} {AYLAR[gun[0].month - 1]} "
                                          f"{GUNLER[gun[0].weekday()]}",
                                          f"{tl(gun[1])} · {gun[2]} satış"),
                "En çok satış yapılan gün"))
    st.html(_FAVORI_STIL + html + f"<div class='fv-g'>{kartlar}</div>")

    st.markdown("**En çok satan 5 ürün**")
    st.html("".join(_urun_satiri(n, x, u.adet if u else 1)
                    for n, x in enumerate(f.urunler[:5] or [None] * 5, start=1)))
    st.markdown("**En çok alışveriş yapan müşteriler**")
    st.dataframe(pd.DataFrame([{"Müşteri": ad, "Tutar": tl(t), "Satış": str(n)}
                               for ad, t, n in f.musteriler[:5]]
                              or [{"Müşteri": VERI_YOK, "Tutar": "—", "Satış": "—"}]),
                 hide_index=True)
    st.caption("Ürünün renkleri birlikte sayılır, satış iadeleri düşülür. Silinen "
               "satışlar dahil değildir. Başka bir ay için yukarıdan ayı değiştirin.")
