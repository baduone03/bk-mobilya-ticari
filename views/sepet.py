"""Kartlı sepet: İşlem Gir faturaları, stok devri ve Stok > Açıktan ekranında ortak (sayfa değil)."""
from decimal import Decimal

import streamlit as st

from services import ayarlar, parca, stok
from utils.para import tl, tl_metin
from views.ortak import repo, tutar_girisi


def _aktifler() -> list:
    return stok.varyant_listesi(repo(), sadece_aktif=True)


# ---------------------------------------------------------------------------
# Kartlı sepet (satış ve alış faturası): ürün seçilince kart olarak eklenir; kartta
# adet (−/+), birim fiyat, satır tutarı ve ✕. Adet ve fiyat kutularının anahtarı
# `{onek}adet_{varyant}` / `{onek}fiyat_{varyant}`; sepet listesi her çalıştırmada
# kutulardan güncellenir.
# ---------------------------------------------------------------------------
def kisa_ad(v) -> str:
    return " – ".join(p for p in (v.urun_ad, v.renk, v.ebat) if p)


URUN_ONEK = "URUN:"   # seçim kutusunda renkli ürünün tek satırı (renk ayrıca seçilir)


def _sepete_ekle(skey: str, onek: str, fiyat_alani: str, secim_key: str | None = None) -> None:
    """Ürün seçilince 1 adet, varsayılan fiyatla sepete eklenir; aynı ürün yeniden
    seçilirse adedi artar. Seçim kutusu boşalır. Renkli ürün seçilirse önce renk sorulur."""
    secim_key = secim_key or f"{onek}urun_sec"
    vid = st.session_state.get(secim_key)
    st.session_state[secim_key] = None
    if isinstance(vid, str) and vid.startswith(URUN_ONEK):
        st.session_state[f"{onek}renk_urun"] = vid[len(URUN_ONEK):]
        return
    if secim_key.endswith("renk_sec"):
        st.session_state.pop(f"{onek}renk_urun", None)
    v = next((x for x in _aktifler() if x.varyant_id == vid), None)
    if v is None:
        return
    satirlar = st.session_state.setdefault(skey, [])
    adet_key, fiyat_key = f"{onek}adet_{vid}", f"{onek}fiyat_{vid}"
    for s in satirlar:
        if s["varyant_id"] == vid:
            s["adet"] = int(st.session_state.get(adet_key, s["adet"]) or 1) + 1
            st.session_state[adet_key] = s["adet"]
            return
    fiyat = getattr(v, fiyat_alani)
    satirlar.append({"varyant_id": vid, "adet": 1, "birim_fiyat": str(fiyat)})
    st.session_state[adet_key] = 1
    st.session_state[fiyat_key] = tl_metin(fiyat) if fiyat else ""


def sepetten_cikar(skey: str, onek: str, vid: str) -> None:
    st.session_state[skey] = [s for s in st.session_state.get(skey, []) if s["varyant_id"] != vid]
    st.session_state.pop(f"{onek}adet_{vid}", None)
    st.session_state.pop(f"{onek}fiyat_{vid}", None)
    st.session_state.pop(f"{onek}parca_{vid}", None)


PARCASIZ = "YOK"   # "Birlikte düşen parça" seçiminde parça verilmedi


def _parca_sec(s: dict, onek: str, adet: int, secenek: list, iade: bool) -> None:
    """Kartta birlikte düşen (iadede geri gelen) parçanın seçimi; s["parca_id"]:
    None = henüz seçilmedi, "" = parçasız."""
    key = f"{onek}parca_{s['varyant_id']}"
    smap = {o.varyant.varyant_id: o for o in secenek}
    if st.session_state.get(key) not in (*smap, PARCASIZ):
        st.session_state[key] = next(iter(smap)) if len(smap) == 1 else None
    tek_urun = len({o.varyant.urun_id for o in secenek}) == 1

    def ad(i):
        if i == PARCASIZ:
            return "Parçasız"
        v = smap[i].varyant
        return f"{v.renk if tek_urun and v.renk else kisa_ad(v)} ({v.stok})"

    baslik = secenek[0].varyant.urun_ad if tek_urun else "Birlikte verilen parça"
    sec = st.pills(f"🔗 {baslik} *", [*smap, PARCASIZ], key=key, format_func=ad)
    if sec in smap:
        s["parca_id"] = sec
        st.caption(f"{adet * smap[sec].adet} adet stok" + ("a döner" if iade else "tan düşer")
                   + " · fişte görünmez")
    else:
        s["parca_id"] = "" if sec == PARCASIZ else None
        if sec is None:
            st.caption(":orange[Hangisi olduğunu seçin.]")


def parca_eksik(satirlar: list[dict]) -> bool:
    """Parçası olan üründe henüz seçim yapılmamış mı?"""
    return any(s.get("parca_id", "") is None for s in satirlar)


def parca_uyarisi(satirlar: list[dict]) -> None:
    """Parça stoğu yetmiyorsa uyarır (kaydı engellemez)."""
    vmap = {v.varyant_id: v for v in _aktifler()}
    secenek = parca.secenekler(repo())
    gereken: dict[str, int] = {}
    for s in satirlar:
        if s.get("parca_id"):
            o = next(o for o in secenek[vmap[s["varyant_id"]].urun_id]
                     if o.varyant.varyant_id == s["parca_id"])
            gereken[s["parca_id"]] = gereken.get(s["parca_id"], 0) + int(s["adet"]) * o.adet
    for vid, n in gereken.items():
        v = vmap[vid]
        n += sum(int(s["adet"]) for s in satirlar if s["varyant_id"] == vid)
        if n > v.stok:
            st.warning(f"{kisa_ad(v)} yetmiyor: depoda {v.stok}, gereken {n}. "
                       "Yine de kaydedebilirsiniz; stok eksiye düşer.")


def kart_sepeti(skey: str, onek: str, fiyat_alani: str, *, stok_uyarisi: bool,
                parcali: str = "", fiyatsiz: bool = False) -> list[dict]:
    """Satış/alış faturası sepeti: her ürün bir kart (ad, depodaki adet, −/+ adet,
    birim fiyat, tutar, ✕). "Sepete ekle" düğmesi yoktur.

    parcali: "satis" / "iade" ise ürüne bağlı parça (ör. bacak) kartta seçilir.
    fiyatsiz: yalnızca adet sorulur (açıktan giriş/çıkış)."""
    satirlar: list[dict] = st.session_state.setdefault(skey, [])
    aktifler = _aktifler()
    vmap = {v.varyant_id: v for v in aktifler}
    if not vmap:
        st.info("Aktif ürün yok. Önce Stok ekranından ürün ekleyin.")
        return []
    # Aynı ürünün birden çok rengi varsa seçim kutusunda ürün TEK satırdır
    gruplar: dict[str, list] = {}
    for v in aktifler:
        gruplar.setdefault(v.urun_id, []).append(v)
    secenekler, etiketler = [], {}
    for uid, g in gruplar.items():
        if len(g) > 1:
            k = URUN_ONEK + uid
            ebat = f" – {g[0].ebat}" if g[0].ebat and len({x.ebat for x in g}) == 1 else ""
            etiketler[k] = (f"{g[0].urun_ad}{ebat} ({len(g)} renk · "
                            f"Stok: {sum(x.stok for x in g)})")
            secenekler.append(k)
        else:
            etiketler[g[0].varyant_id] = g[0].etiket
            secenekler.append(g[0].varyant_id)
    secim_key = f"{onek}urun_sec"
    st.session_state.setdefault(secim_key, None)
    st.selectbox("Ürün ekle", secenekler, index=None, key=secim_key,
                 placeholder="🔍 Ürün ara ve dokun…",
                 format_func=lambda i: etiketler.get(i, i),
                 on_change=_sepete_ekle, args=(skey, onek, fiyat_alani))
    renk_urun = st.session_state.get(f"{onek}renk_urun")
    if renk_urun in gruplar:
        g = gruplar[renk_urun]
        with st.container(border=True, key=f"renksec_{onek}"):
            r1, r2 = st.columns([6, 1], vertical_alignment="center")
            r1.markdown(f"**{g[0].urun_ad}** · :gray[renk seçin]")
            r2.button("✕", key=f"renk_kapat_{onek}", help="Vazgeç",
                      on_click=lambda: st.session_state.pop(f"{onek}renk_urun", None))
            rkey = f"{onek}renk_sec"
            st.session_state.setdefault(rkey, None)
            gm = {x.varyant_id: x for x in g}
            st.pills("Renk", list(gm), key=rkey, label_visibility="collapsed",
                     format_func=lambda i: f"{gm[i].renk or '—'} ({gm[i].stok})",
                     on_change=_sepete_ekle, args=(skey, onek, fiyat_alani, rkey))
    if not satirlar:
        st.caption("Sepet boş. Ürün seçtikçe burada kart olarak eklenir.")
        return []

    tum = {v.varyant_id: v for v in stok.varyant_listesi(repo())}
    parcalar = parca.secenekler(repo()) if parcali else {}
    eksi_izni = ayarlar.oku(repo()).eksi_stok_izni
    for s in satirlar:
        vid = s["varyant_id"]
        v = tum.get(vid)
        adet_key, fiyat_key = f"{onek}adet_{vid}", f"{onek}fiyat_{vid}"
        st.session_state.setdefault(adet_key, int(s["adet"]))
        if fiyat_key not in st.session_state:
            st.session_state[fiyat_key] = tl_metin(Decimal(s["birim_fiyat"])) \
                if Decimal(s["birim_fiyat"]) else ""
        with st.container(border=True, key=f"skart_{onek}{vid}"):
            c1, c2 = st.columns([6, 1], vertical_alignment="top")
            ad = kisa_ad(v) if v else vid
            ust = c1.empty()   # ad + depodaki adet + satır tutarı (kutulardan sonra yazılır)
            c2.button("✕", key=f"sil_{onek}{vid}", help="Sepetten çıkar",
                      on_click=sepetten_cikar, args=(skey, onek, vid))
            # Adet kutusu dar olursa −/+ düğmeleri gizlenir: iki eşit sütun
            d1, d2 = st.columns(2, vertical_alignment="center")
            with d1:
                adet = int(st.number_input("Adet", min_value=1, step=1, format="%d",
                                           key=adet_key, label_visibility="collapsed"))
            with d2:
                fiyat = (Decimal(s["birim_fiyat"]) if fiyatsiz else
                         tutar_girisi(f"{ad} fiyatı", key=fiyat_key, gizli_etiket=True))
            ust.markdown(f"**{ad}**  \n:gray[Depoda {v.stok if v else 0} adet]"
                         + ("" if fiyatsiz else f" · **{tl(fiyat * adet)}**"))
            s["adet"], s["birim_fiyat"] = adet, str(fiyat)
            if stok_uyarisi and v and adet > v.stok and not eksi_izni:
                st.warning(f"Yetersiz stok: depoda {v.stok} adet var.")
            s.pop("parca_id", None)
            if parcali and v and parcalar.get(v.urun_id):
                _parca_sec(s, onek, adet, parcalar[v.urun_id], parcali == "iade")
    return satirlar
