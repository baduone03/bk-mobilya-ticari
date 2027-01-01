"""Kartlı sepet: İşlem Gir faturaları, stok devri ve Stok > Açıktan ekranında ortak (sayfa değil)."""
from decimal import Decimal

import streamlit as st

from services import ayarlar, parca, stok
from utils.para import tl, tl_metin, tutar_coz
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
    st.session_state.pop(f"{onek}padet_{vid}", None)


PARCASIZ = "YOK"   # ayak kutusunda "Ayaksız"
AYAK_NOTU = (
    "Ürün hangi ayakla gidiyorsa **onu seçin**; o ayak stoktan düşer, fişte görünmez.\n\n"
    "Ayağın **satış fiyatı ürünün fiyatına eklenir**, fişte tek fiyat yazar "
    "(masa 6.200 + ayak 500 = 6.700).\n\n"
    "Ayağa fiyat girdiyseniz ürünün alış ve satış fiyatı **ayaksız** hali olmalı; yoksa ayak "
    "iki kez sayılır. Ayağın fiyatı boşsa hiçbir şey eklenmez.\n\n"
    "**Masa ayağı takım** sayılır (1 masa = 1 takım), sandalye ayağı tane sayılır.\n\n"
    "Ayaksız satıyorsanız **\"Ayaksız\"** seçin; hiçbir ayak düşmez.")


def _parca_hazirla(s: dict, onek: str, urun_ad: str, bagli: list,
                   ayaklar: list) -> tuple[dict, list[str]]:
    """Ayak kutusunun seçenekleri ve varsayılanı; seçili ayağın satış fiyatını kartın fiyat
    kutusuna ekler. Fiyat kutusu çizilmeden ÖNCE çağrılır. s["ayak_fiyat"]: birim fiyatın
    içindeki ayak payı (ayak değişince çıkarılıp yenisi eklenir)."""
    vid = s["varyant_id"]
    key, akey = f"{onek}parca_{vid}", f"{onek}padet_{vid}"
    smap = {o.varyant.varyant_id: o for o in [*ayaklar, *bagli]}   # bağlı olanın adedi geçerli
    sira = [o.varyant.varyant_id for o in bagli]
    sira += [PARCASIZ] + [i for i in smap if i not in sira]
    if st.session_state.get(key) not in sira:
        st.session_state[key] = PARCASIZ if not bagli else sira[0] if len(bagli) == 1 else None
        st.session_state.pop(akey, None)

    ek = Decimal(0)
    if o := smap.get(st.session_state[key]):
        n = (1 if parca.takim_mi(o.varyant.urun_ad, urun_ad)
             else int(st.session_state.get(akey) or o.adet))
        ek = o.varyant.satis_fiyat * n
    eski = Decimal(s.get("ayak_fiyat") or 0)
    if ek != eski:
        fkey = f"{onek}fiyat_{vid}"
        try:
            mevcut = tutar_coz(st.session_state[fkey])
        except ValueError:   # hatalı yazılmış fiyat: düzeltilince eklenir
            return smap, sira
        yeni = parca.ayakli_fiyat(mevcut, eski, ek)
        st.session_state[fkey] = tl_metin(yeni) if yeni else ""
        s["ayak_fiyat"] = str(ek)
    return smap, sira


def _parca_sec(s: dict, onek: str, urun_ad: str, adet: int, smap: dict, sira: list[str],
               zorunlu: bool, iade: bool) -> None:
    """Kartta ürünle birlikte verilen (iadede geri gelen) ayağın seçimi; s["parca_id"]:
    None = henüz seçilmedi, "" = ayaksız. Ürüne daha önce bağlanmış ayaklar listede öndedir
    ve seçim zorunludur; hiç bağlanmamışsa kutu "Ayaksız" gelir."""
    vid = s["varyant_id"]
    key, akey = f"{onek}parca_{vid}", f"{onek}padet_{vid}"

    def takim(i):
        return parca.takim_mi(smap[i].varyant.urun_ad, urun_ad)

    def ad(i):
        return ("Ayaksız" if i == PARCASIZ else str(i) if i not in smap else
                f"{kisa_ad(smap[i].varyant)} (Stok: {smap[i].varyant.stok}"
                + (" takım)" if takim(i) else ")"))

    sec = st.selectbox("🔗 Ayak" + (" *" if zorunlu else ""), sira, index=None, key=key,
                       format_func=ad, placeholder="Ayağı seçin…",
                       on_change=lambda: st.session_state.pop(akey, None), help=AYAK_NOTU)
    if sec not in smap:
        s["parca_id"] = "" if sec == PARCASIZ else None
        return
    ek, birim = Decimal(s.get("ayak_fiyat") or 0), Decimal(s["birim_fiyat"])
    fiyat_notu = ""
    if ek and birim > ek:
        fiyat_notu = (f"  \n:gray[{tl(birim - ek)} ürün + {tl(ek)} ayak =] **{tl(birim)}** "
                      ":gray[(fişte tek fiyat)]")
    duser = "a döner" if iade else "tan düşer"
    if takim(sec):   # masa ayağı: 1 masa = 1 takım, adet sorulmaz
        st.markdown(f"**{adet} takım ayak** stok{duser} · :gray[Fişte görünmez]" + fiyat_notu)
        s["parca_id"], s["parca_adet"] = sec, 1
        return
    st.session_state.setdefault(akey, smap[sec].adet)
    a1, a2 = st.columns(2, vertical_alignment="bottom")
    with a1:
        n = int(st.number_input("1 üründe kaç ayak", min_value=1, step=1, format="%d", key=akey))
    a2.markdown(f"**{adet * n} ayak** stok{duser}"
                "  \n:gray[Fişte görünmez]")
    if fiyat_notu:
        st.markdown(fiyat_notu.strip())
    s["parca_id"], s["parca_adet"] = sec, n


def parca_eksik(satirlar: list[dict]) -> bool:
    """Parçası olan üründe henüz seçim yapılmamış mı?"""
    return any(s.get("parca_id", "") is None for s in satirlar)


def parca_uyarisi(satirlar: list[dict], geri: dict[str, int] | None = None) -> None:
    """Parça stoğu yetmiyorsa uyarır (kaydı engellemez). geri: bkz. kart_sepeti."""
    vmap = {v.varyant_id: v for v in _aktifler()}
    gereken: dict[str, int] = {}
    for s in satirlar:
        if s.get("parca_id"):
            gereken[s["parca_id"]] = (gereken.get(s["parca_id"], 0)
                                      + int(s["adet"]) * int(s["parca_adet"]))
    for vid, n in gereken.items():
        v = vmap[vid]
        n += sum(int(s["adet"]) for s in satirlar if s["varyant_id"] == vid)
        var = v.stok + (geri or {}).get(vid, 0)
        if n > var:
            st.warning(f"{kisa_ad(v)} yetmiyor: depoda {var}, gereken {n}. "
                       "Yine de kaydedebilirsiniz; stok eksiye düşer.")


def kart_sepeti(skey: str, onek: str, fiyat_alani: str, *, stok_uyarisi: bool,
                parcali: str = "", fiyatsiz: bool = False,
                geri: dict[str, int] | None = None) -> list[dict]:
    """Satış/alış faturası sepeti: her ürün bir kart (ad, depodaki adet, −/+ adet,
    birim fiyat, tutar, ✕). "Sepete ekle" düğmesi yoktur.

    parcali: "satis" / "iade" ise ürünle verilen ayak kartta seçilir.
    fiyatsiz: yalnızca adet sorulur (açıktan giriş/çıkış).
    geri: düzenlenen faturada zaten düşülmüş adetler (depodakine eklenerek bakılır)."""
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
    ayaklar = parca.ayaklar(repo()) if parcali else []
    ayak_urunleri = {o.varyant.urun_id for o in ayaklar}
    eksi_izni = ayarlar.oku(repo()).eksi_stok_izni
    for s in satirlar:
        vid = s["varyant_id"]
        v = tum.get(vid)
        adet_key, fiyat_key = f"{onek}adet_{vid}", f"{onek}fiyat_{vid}"
        st.session_state.setdefault(adet_key, int(s["adet"]))
        if fiyat_key not in st.session_state:
            st.session_state[fiyat_key] = tl_metin(Decimal(s["birim_fiyat"])) \
                if Decimal(s["birim_fiyat"]) else ""
        ayak_sorulur = bool(v and ayaklar) and v.urun_id not in ayak_urunleri   # ayağın kendisine sorulmaz
        if ayak_sorulur:
            bagli = parcalar.get(v.urun_id, [])
            smap, sira = _parca_hazirla(s, onek, v.urun_ad, bagli, ayaklar)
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
            faturada = (geri or {}).get(vid, 0)
            ust.markdown(f"**{ad}**  \n:gray[Depoda {v.stok if v else 0}"
                         + (f" + faturada {faturada}" if faturada else " adet") + "]"
                         + ("" if fiyatsiz else f" · **{tl(fiyat * adet)}**"))
            s["adet"], s["birim_fiyat"] = adet, str(fiyat)
            if stok_uyarisi and v and adet > v.stok + faturada and not eksi_izni:
                st.warning(f"Yetersiz stok: en çok {v.stok + faturada} adet yazabilirsiniz."
                           if faturada else f"Yetersiz stok: depoda {v.stok} adet var.")
            s.pop("parca_id", None)
            s.pop("parca_adet", None)
            if ayak_sorulur:
                _parca_sec(s, onek, v.urun_ad, adet, smap, sira, bool(bagli), parcali == "iade")
    if parcali and not ayaklar:
        st.caption("🔗 Ayak seçebilmek için önce Stok > Yeni ürün'den ayağı ekleyin "
                   "(ör. \"Sandalye ayağı\").")
    return satirlar
