"""İşlem Gir: fatura (satış / alış), tahsilat, gider, ödeme, devir.

Telefonda hızlı kullanım için sekmeler yerine işlem seçici kullanılır; yalnızca seçilen
işlemin ekranı çizilir. Satış iki sayfadır: müşteri + ürünler + açık hesap (kaydet) →
satış özeti ve PDF fişi WhatsApp'tan paylaşma. `sat_` önekli değerler sayfalar arasında
korunur (views.ortak.kalici_durumu_koru).
"""
from datetime import timedelta
from decimal import Decimal

import pandas as pd
import streamlit as st

from core import schema
from services import (
    alis,
    ayarlar,
    cari,
    devir,
    dokum,
    fatura_iade,
    fis_pdf,
    gider,
    kasa,
    parca,
    rapor,
    satis,
    stok,
    tahsilat,
    taksit,
)
from services import banka as banka_srv
from services import kart as kart_srv
from services import odeme as odeme_srv
from services.ortak import IsKuraliHatasi, islem_durumu, satirlari_coz
from utils.para import tl, tl_metin
from utils.tarih import bugun, gosterim
from views.ortak import (
    bekleyen_bildirimi_goster,
    genis_dugme,
    kalici_temizle,
    kayit_dugmesi,
    kayit_sonucu_goster,
    kullanici,
    metrik,
    pdf_paylas,
    repo,
    silinebilir_tablo,
    tutar_girisi,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

HESAP_AD = {"NAKIT": "Kasa", "BANKA": "Banka", "POS": "POS"}
# Şirket kredi kartları Banka > Kartlar'da tanımlanır; yalnızca Ödeme ekranında
# "💳 Kredi kartı (şirket)" seçeneğiyle kullanılır (kullanıcı isteği).
KARTLAR = {k.kart_id: k for k in kart_srv.kartlar(R, yalniz_aktif=True)}
KART = "__KART__"   # radyo seçeneği; kayıtta seçilen kartın kimliği yazılır
KART_AD = "💳 Kredi kartı (şirket)"
CIKIS_AD = {**HESAP_AD, **{kid: k.etiket for kid, k in KARTLAR.items()}}
AYAR = ayarlar.oku(R)
EKSI_STOK_IZNI = AYAR.eksi_stok_izni

ISLEMLER = ["📄 Fatura", "💵 Tahsilat", "🧾 Gider", "📤 Ödeme", "📒 Devir"]
# 2×2 düğme: üst satır Satış / Alış, altında Satış iade / Alış iade (kullanıcı isteği)
FATURA_TURLERI = ["Satış", "Alış", "Satış iade", "Alış iade"]
FATURA_SIMGE = {"Satış": "🛒", "Alış": "📥", "Satış iade": "↩️", "Alış iade": "↪️"}

st.title("➕ İşlem Gir")
if st.session_state.get("islem_secim") not in (*ISLEMLER, None):
    st.session_state["islem_secim"] = ISLEMLER[0]
st.session_state.setdefault("islem_secim", ISLEMLER[0])
secim = st.segmented_control("İşlem", ISLEMLER, key="islem_secim", label_visibility="collapsed")
if secim is None:  # seçili olana tekrar basınca boşalmasın
    secim = st.session_state.get("_son_islem", ISLEMLER[0])
st.session_state["_son_islem"] = secim

aktif_varyantlar = stok.varyant_listesi(R, sadece_aktif=True)
PARCALAR = parca.secenekler(R)   # ürün → birlikte düşen parça seçenekleri (ör. bacak)
cariler = cari.cari_listesi(R)
musteriler = [c for c in cariler if c.tip == "MUSTERI" and not cari.sabit_mi(c.cari_id)]
tedarikciler = [c for c in cariler if c.tip == "TEDARIKCI"]
cari_etiket = {c.cari_id: c.ad for c in cariler}
BANKA_AD = banka_srv.banka_adlari(R)


def surum(ad: str) -> int:
    """Form girişlerinin anahtar eki: kayıttan sonra artırılarak girişler boşaltılır."""
    return st.session_state.get(f"_surum_{ad}", 0)


def surum_artir(ad: str) -> None:
    st.session_state[f"_surum_{ad}"] = surum(ad) + 1


def alt_cubuk(ad: str):
    """Telefonda ekranın altına yapışan toplam/kaydet çubuğu (CSS: app.py)."""
    try:
        return st.container(key=f"alt_cubuk_{ad}")
    except TypeError:
        return st.container()


AKTAR = schema.CARI_AKTARIM
AKTAR_AD = "🔁 Cariye aktar"


def aktarim_secimi(key: str, *, giris: bool, tutar=Decimal(0), haric: str | None = None) -> str | None:
    """"Cariye aktar" seçilince karşı cari seçimi ve bakiyeye etkisi. Seçilen cari_id döner.

    giris=True: para bize gelecekti, doğrudan karşı cariye gitti (karşı cariye borç).
    giris=False: ödemeyi karşı cari bizim yerimize yaptı (karşı cariye alacak).
    """
    hmap = {c.cari_id: c for c in sorted(
        (c for c in cariler if c.cari_id != haric and not cari.sabit_mi(c.cari_id)),
        key=lambda c: (c.tip != "TEDARIKCI", c.ad.casefold()))}
    if not hmap:
        st.info("Aktarılacak başka cari yok. Önce Cariler ekranından cari ekleyin.")
        return None
    kid = st.selectbox(
        "Paranın aktarıldığı cari *" if giris else "Ödemeyi yapan / hesabına yazılacak cari *",
        list(hmap), index=None, key=key, placeholder="Tedarikçi veya cari seçin…",
        format_func=lambda i: f"{hmap[i].etiket} — {'Tedarikçi' if hmap[i].tip == 'TEDARIKCI' else 'Müşteri'}")
    if kid:
        tutar = tutar or Decimal(0)
        b = cari.bakiye(R, kid)
        yeni = b + tutar if giris else b - tutar
        st.caption(f"{hmap[kid].ad}: {dokum.bakiye_metni(b, hmap[kid].tip)} → aktarımdan sonra "
                   f"**{dokum.bakiye_metni(yeni, hmap[kid].tip)}**")
    return kid


def yer_metni(hesap: str, karsi: str | None) -> str:
    """Başarı mesajında paranın nereden/nereye gittiği."""
    if hesap == AKTAR:
        return f"→ {cari_etiket.get(karsi, '')} hesabına aktarıldı"
    return f"({CIKIS_AD.get(hesap) or HESAP_AD.get(hesap, hesap)})"


def banka_sec(key: str, *, etiket: str = "Hangi banka? *", zorunlu: bool = True,
              tutar=None, cikis: bool = False) -> str | None:
    """Banka > Bankalar'da tanımlı aktif bankalardan dokunarak seçim.

    Seçilen bankanın kimliğini döner; hiç banka tanımlı değilse "" (eski davranış:
    banka seçilmeden kaydedilir), seçim yapılmadıysa None."""
    aktif = banka_srv.bankalar(R, pasifler=False)
    if not aktif:
        if zorunlu:
            st.caption("🏦 Banka > Bankalar'dan banka eklerseniz burada hangi banka olduğunu "
                       "seçersiniz.")
        return ""
    secenek = {b.banka_id: b for b in aktif}
    bid = st.segmented_control(
        etiket, list(secenek), format_func=lambda i: secenek[i].ad, key=key,
        default=next(iter(secenek)) if zorunlu and len(secenek) == 1 else None)
    if bid in secenek:
        b = secenek[bid]
        st.caption(f"🏦 {b.ad} bakiyesi: {tl(b.bakiye)}")
        if cikis and tutar and (u := kasa.bakiye_uyarisi(R, "BANKA", tutar, bid)):
            st.warning(u)
        return bid
    if zorunlu:
        st.warning("Hangi banka olduğunu seçin.")
    return None


def banka_degeri(key: str, hesap: str) -> str:
    """banka_sec ile seçilen banka (hesap Banka değilse "")."""
    return (st.session_state.get(key) or "") if hesap == "BANKA" else ""


def cikis_hesabi_sec(etiket: str, key: str, tutar, *, aktarim_key: str | None = None,
                     haric: str | None = None,
                     pos: bool = False, kart: bool = False) -> tuple[str, bool, str | None]:
    """Nakit/Banka/POS, kredi kartı veya "Cariye aktar" seçimi.

    (hesap, kayda engel var mı, karşı cari) döner. Engel: kart limiti aşıldı ya da
    cariye aktarımda cari seçilmedi."""
    secenek = {**{h: ad for h, ad in HESAP_AD.items() if pos or h != "POS"},
               **({AKTAR: AKTAR_AD} if aktarim_key else {}),
               **({KART: KART_AD} if kart else {})}
    yardim = []
    if kart:
        yardim.append("Kredi kartı: para kasadan çıkmaz; tutar kartın borcuna yazılır.")
    if aktarim_key:
        yardim.append("Cariye aktar: ödemeyi başka bir cari bizim yerimize yaptı; kasadan para "
                      "çıkmaz, o cariye borçlanırız (müşteriyse onun borcundan düşülür).")
    hesap = st.radio(etiket, list(secenek), format_func=secenek.get, horizontal=True, key=key,
                     help=" ".join(yardim) or None)
    if hesap == AKTAR:
        karsi = aktarim_secimi(aktarim_key, giris=False, tutar=tutar, haric=haric)
        return hesap, not karsi, karsi
    if hesap == "BANKA":
        return hesap, banka_sec(f"{key}_banka", tutar=tutar, cikis=True) is None, None
    if hesap != KART:
        return hesap, False, None
    if not KARTLAR:
        st.warning("Henüz kart yok: önce Banka > Kartlar'dan şirket kartını ekleyin.")
        return hesap, True, None
    kid = st.segmented_control(
        "Hangi kart? *", list(KARTLAR), format_func=lambda i: KARTLAR[i].ad, key=f"{key}_kart",
        default=next(iter(KARTLAR)) if len(KARTLAR) == 1 else None)
    if kid not in KARTLAR:
        st.warning("Hangi kartla ödendiğini seçin.")
        return hesap, True, None
    hesap = kid
    k = KARTLAR[hesap]
    tutar = tutar or Decimal(0)
    st.caption(f"💳 **{k.ad}** · Limit {tl(k.limit)} · Borç {tl(k.borc)} · "
               f"Kalan limit **{tl(k.kalan_limit)}**"
               + (f" → bu işlemden sonra **{tl(k.kalan_limit - tutar)}**" if tutar > 0 else ""))
    uyari = kart_srv.limit_uyarisi(R, hesap, tutar) if tutar > 0 else None
    if uyari:
        st.warning(uyari)   # engellemez: kalan limit eksiye düşebilir
    return hesap, False, None


def ara_toplam(satirlar: list[dict]):
    try:
        return satis.ozet_hesapla(satirlari_coz(satirlar, fiyat_sifir_olabilir=True), 0).ara_toplam
    except IsKuraliHatasi:
        return None


# ---------------------------------------------------------------------------
# SATIŞ — 2 sayfa: (müşteri + ürünler + açık hesap, kaydet) → satış özeti + PDF paylaş
# ---------------------------------------------------------------------------
SATIS_OZET = "satis_ozet"   # kaydedilen satış: {"cari": …, "islem": …} (sat_ öneki DEĞİL)


def satis_temizle() -> None:
    st.session_state["sepet_satis"] = []
    kalici_temizle("sat_")


def yeni_satis() -> None:
    st.session_state.pop(SATIS_OZET, None)
    st.session_state.pop("_kayit_sonuc_satis", None)   # views.ortak._k("satis", "sonuc")


SAT_SEPET = "sepet_satis"
ALIS_SEPET = "sepet_alis"


# ---------------------------------------------------------------------------
# Kartlı sepet (satış ve alış faturası): ürün seçilince kart olarak eklenir; kartta
# adet (−/+), birim fiyat, satır tutarı ve ✕. Adet ve fiyat kutularının anahtarı
# `{onek}adet_{varyant}` / `{onek}fiyat_{varyant}`; sepet listesi her çalıştırmada
# kutulardan güncellenir.
# ---------------------------------------------------------------------------
def _kisa_ad(v) -> str:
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
    v = next((x for x in aktif_varyantlar if x.varyant_id == vid), None)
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


def _sepetten_cikar(skey: str, onek: str, vid: str) -> None:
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
        return f"{v.renk if tek_urun and v.renk else _kisa_ad(v)} ({v.stok})"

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
    vmap = {v.varyant_id: v for v in aktif_varyantlar}
    gereken: dict[str, int] = {}
    for s in satirlar:
        if s.get("parca_id"):
            o = next(o for o in PARCALAR[vmap[s["varyant_id"]].urun_id]
                     if o.varyant.varyant_id == s["parca_id"])
            gereken[s["parca_id"]] = gereken.get(s["parca_id"], 0) + int(s["adet"]) * o.adet
    for vid, n in gereken.items():
        v = vmap[vid]
        n += sum(int(s["adet"]) for s in satirlar if s["varyant_id"] == vid)
        if n > v.stok:
            st.warning(f"{_kisa_ad(v)} yetmiyor: depoda {v.stok}, gereken {n}. "
                       "Yine de kaydedebilirsiniz; stok eksiye düşer.")


def kart_sepeti(skey: str, onek: str, fiyat_alani: str, *, stok_uyarisi: bool,
                parcali: str = "") -> list[dict]:
    """Satış/alış faturası sepeti: her ürün bir kart (ad, depodaki adet, −/+ adet,
    birim fiyat, tutar, ✕). "Sepete ekle" düğmesi yoktur.

    parcali: "satis" / "iade" ise ürüne bağlı parça (ör. bacak) kartta seçilir."""
    satirlar: list[dict] = st.session_state.setdefault(skey, [])
    vmap = {v.varyant_id: v for v in aktif_varyantlar}
    if not vmap:
        st.info("Aktif ürün yok. Önce Stok ekranından ürün ekleyin.")
        return []
    # Aynı ürünün birden çok rengi varsa seçim kutusunda ürün TEK satırdır
    gruplar: dict[str, list] = {}
    for v in aktif_varyantlar:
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

    tum = {v.varyant_id: v for v in stok.varyant_listesi(R)}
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
            ad = _kisa_ad(v) if v else vid
            ust = c1.empty()   # ad + depodaki adet + satır tutarı (kutulardan sonra yazılır)
            c2.button("✕", key=f"sil_{onek}{vid}", help="Sepetten çıkar",
                      on_click=_sepetten_cikar, args=(skey, onek, vid))
            # Adet kutusu dar olursa −/+ düğmeleri gizlenir: iki eşit sütun
            d1, d2 = st.columns(2, vertical_alignment="center")
            with d1:
                adet = int(st.number_input("Adet", min_value=1, step=1, format="%d",
                                           key=adet_key, label_visibility="collapsed"))
            with d2:
                fiyat = tutar_girisi(f"{ad} fiyatı", key=fiyat_key, gizli_etiket=True)
            ust.markdown(f"**{ad}**  \n:gray[Depoda {v.stok if v else 0} adet] · "
                         f"**{tl(fiyat * adet)}**")
            s["adet"], s["birim_fiyat"] = adet, str(fiyat)
            if stok_uyarisi and v and adet > v.stok and not EKSI_STOK_IZNI:
                st.warning(f"Yetersiz stok: depoda {v.stok} adet var.")
            s.pop("parca_id", None)
            if parcali and v and PARCALAR.get(v.urun_id):
                _parca_sec(s, onek, adet, PARCALAR[v.urun_id], parcali == "iade")
    return satirlar


def ozet_kutusu(satirlar: list[tuple[str, str]], son: tuple[str, str], key: str) -> None:
    """Toplam / önceki / sonraki bakiye kutusu (yalnızca sayılar ve sabit metin)."""
    govde = "".join(f"<div class='oz-s'><span>{a}</span><span>{b}</span></div>"
                    for a, b in satirlar)
    with st.container(border=True, key=key):
        st.markdown(f"{govde}<div class='oz-s oz-son'><span>{son[0]}</span>"
                    f"<span>{son[1]}</span></div>", unsafe_allow_html=True)


def musteri_borc_metni(bakiye: Decimal) -> tuple[str, str]:
    """Müşteri bakiyesi günlük dille: ("borcu", tutar) / ("alacağı", tutar)."""
    return ("alacağı", tl(-bakiye)) if bakiye < 0 else ("borcu", tl(bakiye))


def tedarikci_borc_metni(bakiye: Decimal) -> tuple[str, str]:
    """Tedarikçi bakiyesi bizim açımızdan: ("borcumuz", tutar) / ("alacağımız", tutar)."""
    return ("alacağımız", tl(bakiye)) if bakiye > 0 else ("borcumuz", tl(-bakiye))


def sayim_metni(satirlar: list[dict]) -> str:
    return f"{len(satirlar)} ürün · {sum(int(s['adet']) for s in satirlar)} adet"


def satis_ekrani() -> None:
    ozet = st.session_state.get(SATIS_OZET)
    if ozet:
        satis_ozeti_sayfasi(ozet["cari"], ozet["islem"])
        return
    kayit_sonucu_goster("satis")
    mmap = {c.cari_id: c for c in musteriler}

    # 1) Önce müşteri ve şu anki borcu
    st.session_state.setdefault("sat_musteri", None)
    musteri = st.selectbox("Müşteri *", list(mmap), index=None, key="sat_musteri",
                           placeholder="Müşteri seçin…",
                           format_func=lambda i: mmap[i].etiket if i in mmap else str(i))
    if not mmap:
        st.info("Önce Cariler ekranından müşteri ekleyin.")
    if musteri not in mmap:
        st.caption("Satış için önce müşteriyi seçin; ardından ürünleri ekleyin.")
        return
    onceki = cari.bakiye(R, musteri)
    ne, tutar = musteri_borc_metni(onceki)
    st.markdown(f":gray[Şu anki {ne}:] **:orange[{tutar}]**")

    # 2) Ürün kartları, özet, not
    satirlar = kart_sepeti(SAT_SEPET, "sat_", "satis_fiyat", stok_uyarisi=True, parcali="satis")
    parca_uyarisi(satirlar)
    toplam = ara_toplam(satirlar) if satirlar else None
    if satirlar and toplam is not None:
        adet = sum(int(s["adet"]) for s in satirlar)
        sonra = onceki + toplam
        ne2, tutar2 = musteri_borc_metni(sonra)
        ozet_kutusu([(f"Bu satış ({adet} adet)", tl(toplam)), (f"Önceki {ne}", tutar)],
                    (f"Satıştan sonra {ne2}", tutar2), "ozet_satis")
    if satirlar:
        st.session_state.setdefault("sat_aciklama", "")
        with st.expander("📝 Not ekle (isteğe bağlı)",
                         expanded=bool(st.session_state.get("sat_aciklama"))):
            st.text_input("Not", key="sat_aciklama", placeholder="ör. teslim cumartesi")
        if toplam is not None:
            # Kaydetmeden önce müşteriye gidecek fişin görünümü (kayıt yazmaz)
            adlar = {v.varyant_id: _kisa_ad(v) for v in aktif_varyantlar}
            with st.expander("🧾 Fatura önizlemesi"):
                st.html(fis_pdf.satis_onizleme_html(
                    mmap[musteri].ad,
                    [dokum.UrunSatiri(adlar.get(s["varyant_id"], "Ürün"), int(s["adet"]),
                                      Decimal(s["birim_fiyat"])) for s in satirlar],
                    onceki, bugun()))

    g = st.session_state

    def kaydet_satis(kimlik):
        # Açık hesapta vade sorulmaz; kayıt için 30 gün sonrası yazılır (ekranda gösterilmez).
        return satis.acik_hesap_satis(R, K, satirlar=list(satirlar), cari_id=musteri,
                                      vade=bugun() + timedelta(days=30),
                                      aciklama=g.get("sat_aciklama", ""),
                                      eksi_stok_izni=EKSI_STOK_IZNI, islem_id=kimlik)

    def basari(iid):
        st.session_state[SATIS_OZET] = {"cari": musteri, "islem": iid}
        return f"Satış kaydedildi — İşlem no: {iid} — {tl(toplam)}"

    def sorgu(kimlik):
        i = islem_durumu(R, kimlik)
        if not i:
            return None
        st.session_state[SATIS_OZET] = {"cari": i["cari_id"], "islem": kimlik}
        return f"Satış kaydedilmiş: {kimlik} — {tl(i['toplam'])}"

    with alt_cubuk("satis"):
        c1, c2 = st.columns([1, 1], vertical_alignment="center")
        c1.markdown((f":gray[{sayim_metni(satirlar)}]  \n" if satirlar else "")
                    + f"**{tl(toplam) if toplam is not None else '—'}**")
        with c2:
            kayit_dugmesi("satis", "✔ Satışı kaydet", kaydet_satis, tur="SATIS",
                          hazir=(bool(satirlar) and toplam is not None
                                 and not parca_eksik(satirlar)), basari=basari,
                          temizle=satis_temizle, durum_sorgu=sorgu)


def satis_ozeti_sayfasi(cari_id: str, islem_id: str) -> None:
    """Kaydedilen satışın özeti ve PDF fişini WhatsApp'tan paylaşma."""
    try:
        d, i = dokum.islem_ozeti(R, cari_id, islem_id)
    except IsKuraliHatasi as e:
        st.error(str(e))
        genis_dugme("➕ Yeni satış", key="satbtn_yeni", type="primary", on_click=yeni_satis)
        return
    st.success(f"Satış kaydedildi — İşlem no: {islem_id}", icon="✅")
    st.subheader("🧾 Satış özeti")
    st.markdown(f"**{d.cari_ad}** · {gosterim(i.tarih)} · Fiş No: **{i.fis_no}** · "
                "Açık hesap (veresiye)")
    st.dataframe(pd.DataFrame([{
        "Ürün": u.urun, "Adet": u.adet, "Birim": tl(u.birim_fiyat), "Tutar": tl(u.tutar),
    } for u in i.urunler]), hide_index=True)
    st.markdown((f"Ara toplam {tl(i.ara_toplam)} · İndirim {tl(i.indirim)} · "
                 if i.indirim else "") + f"**Toplam {tl(i.toplam)}**")
    st.caption(f"Müşterinin hesabına borç yazıldı: {tl(i.toplam)}")
    if i.aciklama:
        st.caption(f"Açıklama: {i.aciklama}")

    pdf_paylas(fis_pdf.fis_pdf(d, i), fis_pdf.fis_pdf_adi(d, i), "satbtn_pdf",
               telefon=d.telefon)
    st.caption("Fiş bilgi amaçlıdır; fatura yerine geçmez.")
    genis_dugme("➕ Yeni satış", key="satbtn_yeni", type="primary", on_click=yeni_satis)


# ---------------------------------------------------------------------------
# TAHSİLAT
# ---------------------------------------------------------------------------
def tahsilat_ekrani() -> None:
    kayit_sonucu_goster("tahsilat")
    tmmap = {c.cari_id: c for c in musteriler}
    if not tmmap:
        st.info("Kayıtlı müşteri yok.")
        return
    v = surum("tahsilat")
    tcid = st.selectbox("Müşteri *", list(tmmap), index=None, key=f"tah_musteri_{v}",
                        placeholder="Müşteri seçin…", format_func=lambda i: tmmap[i].etiket)
    if not tcid:
        return
    # Taksitler ekranda gösterilmez; servis tutarı en eski vadeden otomatik dağıtır.
    b = cari.bakiye(R, tcid)
    metrik(st, "Cari bakiye", tl(abs(b)),
           "Bize borçlu" if b > 0 else ("Biz borçluyuz" if b < 0 else None))

    t_tutar = tutar_girisi("Tutar *", key=f"tah_tutar_{tcid}_{v}")
    if t_tutar > 0 and t_tutar > max(b, 0):
        fazla = t_tutar - max(b, 0)
        st.info(f"Tutar müşterinin borcundan {tl(fazla)} fazla; fark müşterinin hesabında "
                "kalır (biz müşteriye borçlu oluruz).")
    # Tahsilatta POS seçeneğinin yalnızca adı "QNBpay" (kullanıcı isteği); kayıt yine POS.
    hesap_secenek = {**HESAP_AD, "POS": "QNBpay", schema.CARI_AKTARIM: "🔁 Cariye aktar"}
    t_hesap = st.radio("Ödeme hesabı *", list(hesap_secenek), format_func=hesap_secenek.get,
                       horizontal=True, key=f"tah_hesap_{v}",
                       help="Cariye aktar: para kasaya girmeden başka bir cariye gitti "
                            "(ör. müşterinin ödemesi doğrudan tedarikçiye yapıldı). "
                            "Kasa değişmez; müşterinin borcu ve tedarikçiye borcumuz azalır.")
    hedef_id = None
    t_banka: str | None = ""
    if t_hesap == "BANKA":
        t_banka = banka_sec(f"tah_banka_{v}")
    komisyon_orani, komisyon, oran_hatali, pos_taksit = 0, 0, False, 0
    if t_hesap == "POS":
        # Çekim şekli seçilir; oran Ayarlar > POS komisyon oranları'ndan gelir.
        oranlar = dict(AYAR.pos_secenekleri())
        pos_taksit = st.segmented_control(
            "Çekim şekli *", [*oranlar, 0], key=f"tah_pos_taksit_{v}", default=1,
            format_func=lambda n: ("Komisyonsuz" if n == 0 else
                                   f"{ayarlar.taksit_adi(n)} · {tahsilat.oran_metni(oranlar[n])}"),
            help="Seçilen çekim şeklinin komisyonu 'POS komisyonu' gideri olarak yazılır, "
                 "kalanı POS hesabına gelir olarak geçer. Müşterinin hesabından tutarın "
                 "tamamı düşer. Oranlar Ayarlar > Genel'den değiştirilir.")
        if pos_taksit is None:
            st.warning("Çekim şeklini seçin.")
            oran_hatali = True
            pos_taksit = 0
        komisyon_orani = oranlar.get(pos_taksit, 0)
        komisyon = tahsilat.komisyon_hesapla(t_tutar, komisyon_orani)
        if komisyon > 0:
            if komisyon >= t_tutar:
                st.error("Komisyon tahsilat tutarından küçük olmalı.")
                oran_hatali = True
        # QNBpay parası bankaya geçer (kullanıcı isteği): banka seçimi zorunlu.
        if not banka_srv.bankalar(R, pasifler=False):
            st.warning("QNBpay parası bankaya geçer: önce Banka > Bankalar'dan banka ekleyin.")
            t_banka = None
        else:
            t_banka = banka_sec(f"tah_pos_banka_{v}", etiket="Hangi bankaya geçti? *")
        yer = ""
        if t_banka:
            ad = BANKA_AD.get(t_banka, "")
            yer = f"**{ad}** " + ("hesabına" if "bank" in ad.casefold() else "bankasına")
        if t_banka and not oran_hatali and t_tutar > 0:
            st.info((f"Kesinti ({ayarlar.taksit_adi(pos_taksit)} "
                     f"{tahsilat.oran_metni(komisyon_orani)}) **gider**: {tl(komisyon)}  \n"
                     if komisyon > 0 else "")
                    + f"{yer} geçen **gelir**: {tl(t_tutar - komisyon)}")
    if t_hesap == schema.CARI_AKTARIM:
        # Tedarikçiler önce; müşterinin kendisi hariç.
        hmap = {c.cari_id: c for c in sorted(
            (c for c in cariler if c.cari_id != tcid and not cari.sabit_mi(c.cari_id)),
            key=lambda c: (c.tip != "TEDARIKCI", c.ad.casefold()))}
        if not hmap:
            st.info("Aktarılacak başka cari yok. Önce Cariler ekranından tedarikçi ekleyin.")
        else:
            hedef_id = st.selectbox(
                "Paranın aktarıldığı cari *", list(hmap), index=None, key=f"tah_hedef_{tcid}_{v}",
                placeholder="Tedarikçi veya cari seçin…",
                format_func=lambda i: f"{hmap[i].etiket} — {'Tedarikçi' if hmap[i].tip == 'TEDARIKCI' else 'Müşteri'}")
            if hedef_id:
                hb = cari.bakiye(R, hedef_id)
                if hmap[hedef_id].tip == "TEDARIKCI":
                    borcumuz = max(-hb, 0)
                    st.caption(f"{hmap[hedef_id].ad}: tedarikçiye borcumuz {tl(borcumuz)} → "
                               f"aktarımdan sonra {tl(max(borcumuz - t_tutar, 0))}")
                    if t_tutar > borcumuz:
                        st.info(f"Aktarım borçtan {tl(t_tutar - borcumuz)} fazla; "
                                "fark tedarikçinin bize borcu olarak görünür.")
                else:
                    st.caption(f"{hmap[hedef_id].ad} müşteridir: bu tutar onun hesabına "
                               "borç olarak yazılır.")
    t_aciklama = st.text_input("Açıklama", key=f"tah_aciklama_{v}")
    hedef_ad = cari_etiket.get(hedef_id, "") if hedef_id else ""
    with alt_cubuk("tahsilat"):
        kayit_dugmesi(
            "tahsilat", f"✔ Tahsilatı kaydet ({tl(t_tutar)})",
            lambda kimlik: tahsilat.tahsilat(R, K, cari_id=tcid, tutar=t_tutar, odeme_hesabi=t_hesap,
                                             aciklama=t_aciklama, hedef_cari_id=hedef_id,
                                             komisyon_orani=komisyon_orani,
                                             pos_taksit=pos_taksit,
                                             banka_id=t_banka or "",
                                             islem_id=kimlik),
            tur="TAHSILAT",
            hazir=(t_tutar > 0 and not oran_hatali
                   and (t_hesap != schema.CARI_AKTARIM or bool(hedef_id))
                   and t_banka is not None),
            basari=lambda s: (f"Tahsilat kaydedildi — İşlem no: {s.islem_id} — {tmmap[tcid].ad} "
                              f"{tl(t_tutar)} "
                              + (f"→ {hedef_ad} hesabına aktarıldı" if t_hesap == schema.CARI_AKTARIM
                                 else f"({hesap_secenek[t_hesap]}"
                                      + (f" → {s.banka_ad}" if s.banka_ad else "") + ")")
                              + f", {s.taksit_sayisi} taksite işlendi."
                              + (f" POS komisyonu {tl(s.komisyon)} gider yazıldı."
                                 if s.komisyon > 0 else "")
                              ),
            temizle=lambda: surum_artir("tahsilat"))


# ---------------------------------------------------------------------------
# GİDER
# ---------------------------------------------------------------------------
def gider_ekrani() -> None:
    kayit_sonucu_goster("gider")
    v = surum("gider")
    kategori = st.selectbox("Kategori *", AYAR.gider_kategorileri, key=f"gid_kat_{v}",
                            help="Kategoriler Ayarlar ekranından düzenlenir.")
    tutar_g = tutar_girisi("Tutar *", key=f"gid_tutar_{v}")
    hesap_g, asim_g, karsi_g = cikis_hesabi_sec("Ödeme hesabı *", f"gid_hesap_{v}", tutar_g)
    aciklama_g = st.text_input("Açıklama", key=f"gid_aciklama_{v}")
    with alt_cubuk("gider"):
        kayit_dugmesi(
            "gider", f"✔ Gideri kaydet ({tl(tutar_g)})",
            lambda kimlik: gider.gider(R, K, kategori=kategori, tutar=tutar_g, odeme_hesabi=hesap_g,
                                        banka_id=banka_degeri(f"gid_hesap_{v}_banka", hesap_g),
                                       aciklama=aciklama_g, aktarim_cari_id=karsi_g,
                                       islem_id=kimlik),
            tur="GIDER", hazir=tutar_g > 0 and not asim_g,
            basari=lambda iid: (f"Gider kaydedildi — İşlem no: {iid} — {kategori} {tl(tutar_g)} "
                                f"{yer_metni(hesap_g, karsi_g)}"),
            temizle=lambda: surum_artir("gider"))

    # Yalnızca geçerli (silinmemiş) son 5 gider: silinen gider listeden kalkar.
    son = rapor.gider_listesi(R)[:5]
    if son:
        st.caption("Son giderler")
        silinebilir_tablo(pd.DataFrame([{
            "Tarih": gosterim(g.tarih), "Kategori": g.kategori, "Tutar": tl(g.tutar),
            "Nasıl": g.nasil, "Açıklama": g.aciklama,
        } for g in son]), "son_giderler", [g.islem_id for g in son])
        st.caption("Yanlış girilen gideri silmek için satır başındaki kutucuğu işaretleyin; "
                   "tablonun altında işlem kutusu açılır. Silinen gider listeden kalkar, kasaya "
                   "ve raporlara yansımaz.")


# ---------------------------------------------------------------------------
# ALIŞ
# ---------------------------------------------------------------------------
def alis_ekrani() -> None:
    kayit_sonucu_goster("alis")
    if not tedarikciler:
        st.info("Alış için önce Cariler ekranından bir tedarikçi ekleyin.")
        return
    tmap = {c.cari_id: c for c in tedarikciler}
    v = surum("alis")
    tedarikci_id = st.selectbox("Tedarikçi *", list(tmap), index=None,
                                placeholder="Tedarikçi seçin…", key=f"alis_tedarikci_{v}",
                                format_func=lambda i: tmap[i].etiket)
    if not tedarikci_id:
        st.caption("Alış için önce tedarikçiyi seçin; ardından ürünleri ekleyin.")
        return
    onceki = cari.bakiye(R, tedarikci_id)
    ne, tutar = tedarikci_borc_metni(onceki)
    st.markdown(f":gray[Tedarikçiye {ne}:] **:orange[{tutar}]**")

    satirlar_a = kart_sepeti(ALIS_SEPET, "alis_k_", "alis_fiyat", stok_uyarisi=False)
    if not satirlar_a:
        return
    ara_a = ara_toplam(satirlar_a)
    odeme = st.radio("Ödeme", ["VERESIYE", "PESIN"], horizontal=True, key=f"alis_odeme_{v}",
                     format_func={"VERESIYE": "Veresiye (tedarikçiye borç)",
                                  "PESIN": "Peşin ödendi"}.get)
    hesap_a, asim_a, karsi_a = None, False, None
    if odeme == "PESIN":
        hesap_a, asim_a, karsi_a = cikis_hesabi_sec("Ödeme hesabı *", f"alis_hesap_{v}", ara_a,
                                                    aktarim_key=f"alis_aktar_{v}",
                                                    haric=tedarikci_id)
    if ara_a is not None:
        adet = sum(int(s["adet"]) for s in satirlar_a)
        sonra = onceki - ara_a if odeme == "VERESIYE" else onceki
        ne2, tutar2 = tedarikci_borc_metni(sonra)
        ozet_kutusu([(f"Bu alış ({adet} adet)", tl(ara_a)), (f"Önceki {ne}", tutar)],
                    (f"Alıştan sonra {ne2}", tutar2), "ozet_alis")
    with st.expander("📝 Not ekle (isteğe bağlı)",
                     expanded=bool(st.session_state.get(f"alis_aciklama_{v}"))):
        aciklama_a = st.text_input("Not", placeholder="ör. fatura no", key=f"alis_aciklama_{v}")
    st.caption("Kaydedilince ürünlerin alış fiyatı bu alıştaki birim fiyatla güncellenir.")

    def temizle():
        for s in st.session_state.get(ALIS_SEPET, []):
            _sepetten_cikar(ALIS_SEPET, "alis_k_", s["varyant_id"])
        st.session_state[ALIS_SEPET] = []
        surum_artir("alis")

    with alt_cubuk("alis"):
        c1, c2 = st.columns([1, 1], vertical_alignment="center")
        c1.markdown(f":gray[{sayim_metni(satirlar_a)}]  \n"
                    f"**{tl(ara_a) if ara_a is not None else '—'}**")
        with c2:
            kayit_dugmesi(
                "alis", "✔ Alışı kaydet",
                lambda kimlik: alis.alis(R, K, cari_id=tedarikci_id, satirlar=list(satirlar_a),
                                         pesin=odeme == "PESIN", odeme_hesabi=hesap_a,
                                         banka_id=banka_degeri(f"alis_hesap_{v}_banka", hesap_a)
                                         if odeme == "PESIN" else "",
                                         aciklama=aciklama_a, aktarim_cari_id=karsi_a,
                                         islem_id=kimlik),
                tur="ALIS", hazir=bool(tedarikci_id) and not asim_a and ara_a is not None,
                basari=lambda iid: f"Alış kaydedildi — İşlem no: {iid} — {tl(ara_a)}",
                temizle=temizle)


# ---------------------------------------------------------------------------
# FATURA İADE: satış iade (müşteri malı geri getirdi) / alış iade (tedarikçiye geri)
# ---------------------------------------------------------------------------
def iade_ekrani(satis_iadesi: bool) -> None:
    ad = "siade" if satis_iadesi else "aiade"
    onek, skey = f"{ad}_k_", f"sepet_{ad}"
    kayit_sonucu_goster(ad)
    liste = musteriler if satis_iadesi else tedarikciler
    kim = "müşteri" if satis_iadesi else "tedarikçi"
    if not liste:
        st.info(f"İade için önce Cariler ekranından bir {kim} ekleyin.")
        return
    cmap = {c.cari_id: c for c in liste}
    v = surum(ad)
    cari_id = st.selectbox(f"{kim.capitalize()} *", list(cmap), index=None,
                           placeholder=f"{kim.capitalize()} seçin…", key=f"{ad}_cari_{v}",
                           format_func=lambda i: cmap[i].etiket)
    if not cari_id:
        st.caption(f"İade için önce {kim}yi seçin; ardından geri "
                   + ("gelen" if satis_iadesi else "gönderilen") + " ürünleri ekleyin.")
        return
    borc_metni = musteri_borc_metni if satis_iadesi else tedarikci_borc_metni
    onceki = cari.bakiye(R, cari_id)
    ne, tutar = borc_metni(onceki)
    st.markdown(f":gray[{'Şu anki' if satis_iadesi else 'Tedarikçiye'} {ne}:] "
                f"**:orange[{tutar}]**")

    satirlar = kart_sepeti(skey, onek, "satis_fiyat" if satis_iadesi else "alis_fiyat",
                           stok_uyarisi=not satis_iadesi,
                           parcali="iade" if satis_iadesi else "")
    if not satirlar:
        return
    toplam = ara_toplam(satirlar)
    if toplam is not None:
        adet = sum(int(s["adet"]) for s in satirlar)
        # Satış iadesi müşterinin borcunu, alış iadesi tedarikçiye borcumuzu azaltır
        sonra = onceki - toplam if satis_iadesi else onceki + toplam
        ne2, tutar2 = borc_metni(sonra)
        ozet_kutusu([(f"Bu iade ({adet} adet)", tl(toplam)), (f"Önceki {ne}", tutar)],
                    (f"İadeden sonra {ne2}", tutar2), f"ozet_{ad}")
    with st.expander("📝 Not ekle (isteğe bağlı)",
                     expanded=bool(st.session_state.get(f"{ad}_aciklama_{v}"))):
        aciklama = st.text_input("Not", placeholder="ör. hasarlı geldi",
                                 key=f"{ad}_aciklama_{v}")
    st.caption("Ürünler stoğa geri girer, tutar müşterinin borcundan düşer."
               if satis_iadesi else
               "Ürünler stoktan düşer, tutar tedarikçiye borcumuzdan düşer.")
    stok_asimi = not satis_iadesi and not EKSI_STOK_IZNI and any(
        int(s["adet"]) > next((x.stok for x in aktif_varyantlar
                               if x.varyant_id == s["varyant_id"]), 0) for s in satirlar)

    def temizle():
        for s in st.session_state.get(skey, []):
            _sepetten_cikar(skey, onek, s["varyant_id"])
        st.session_state[skey] = []
        surum_artir(ad)

    def kaydet(kimlik):
        fn = fatura_iade.satis_iade if satis_iadesi else fatura_iade.alis_iade
        kw = {} if satis_iadesi else {"eksi_stok_izni": EKSI_STOK_IZNI}
        return fn(R, K, cari_id=cari_id, satirlar=list(satirlar), aciklama=aciklama,
                  islem_id=kimlik, **kw)

    tip_ad = "Satış iadesi" if satis_iadesi else "Alış iadesi"
    with alt_cubuk(ad):
        c1, c2 = st.columns([1, 1], vertical_alignment="center")
        c1.markdown(f":gray[{sayim_metni(satirlar)}]  \n"
                    f"**{tl(toplam) if toplam is not None else '—'}**")
        with c2:
            kayit_dugmesi(
                ad, "✔ İadeyi kaydet", kaydet,
                tur="SATIS_IADE" if satis_iadesi else "ALIS_IADE",
                hazir=toplam is not None and not stok_asimi and not parca_eksik(satirlar),
                basari=lambda iid: f"{tip_ad} kaydedildi — İşlem no: {iid} — {tl(toplam)}",
                temizle=temizle)


# ---------------------------------------------------------------------------
# ÖDEME
# ---------------------------------------------------------------------------
def odeme_ekrani() -> None:
    kayit_sonucu_goster("odeme")
    omap = {c.cari_id: c for c in tedarikciler}
    if not omap:
        st.info("Kayıtlı tedarikçi yok.")
        return
    v = surum("odeme")
    ocid = st.selectbox("Tedarikçi *", list(omap), index=None, key=f"odm_tedarikci_{v}",
                        placeholder="Tedarikçi seçin…", format_func=lambda i: omap[i].etiket)
    if not ocid:
        return
    borc = -cari.bakiye(R, ocid)
    metrik(st, "Tedarikçiye borcumuz", tl(max(borc, 0)),
           None if borc >= 0 else f"Tedarikçi bize borçlu: {tl(-borc)}")
    o_tutar = tutar_girisi("Tutar *", key=f"odm_tutar_{ocid}_{v}", deger=max(borc, 0))
    o_hesap, asim_o, karsi_o = cikis_hesabi_sec("Ödeme hesabı *", f"odm_hesap_{v}", o_tutar,
                                                aktarim_key=f"odm_aktar_{ocid}_{v}", haric=ocid,
                                                kart=True)
    if o_hesap == AKTAR:
        st.caption("Not: Bu aktarımı Tahsilat ekranından (müşterinin parası → bu tedarikçi) "
                   "zaten girdiyseniz burada tekrar girmeyin.")
    o_aciklama = st.text_input("Açıklama", key=f"odm_aciklama_{v}")
    if o_tutar > max(borc, 0):
        st.info(f"Ödeme borçtan {tl(o_tutar - max(borc, 0))} fazla; fark tedarikçinin bize borcu olarak görünür.")
    with alt_cubuk("odeme"):
        kayit_dugmesi(
            "odeme", f"✔ Ödemeyi kaydet ({tl(o_tutar)})",
            lambda kimlik: odeme_srv.odeme(R, K, cari_id=ocid, tutar=o_tutar, odeme_hesabi=o_hesap,
                                            banka_id=banka_degeri(f"odm_hesap_{v}_banka", o_hesap),
                                           aciklama=o_aciklama, aktarim_cari_id=karsi_o,
                                           islem_id=kimlik),
            tur="ODEME", hazir=o_tutar > 0 and not asim_o,
            basari=lambda iid: (f"Ödeme kaydedildi — İşlem no: {iid} — {omap[ocid].ad} "
                                f"{tl(o_tutar)} {yer_metni(o_hesap, karsi_o)}"),
            temizle=lambda: surum_artir("odeme"))


# ---------------------------------------------------------------------------
# DEVİR (programdan önceki borç / alacak)
# ---------------------------------------------------------------------------
DEVIR_TURLERI = ["Cari", "Stok", "Kasa / Banka", "Yıl sonu"]


def devir_ekrani() -> None:
    """Programdan önceki durum: cari bakiyesi, depodaki stok veya kasa/banka parası."""
    st.session_state.setdefault("devir_tur", DEVIR_TURLERI[0])
    tur = st.segmented_control("Devir türü", DEVIR_TURLERI, key="devir_tur",
                               format_func={"Cari": "👥 Cari", "Stok": "📦 Stok",
                                            "Kasa / Banka": "🏦 Kasa / Banka",
                                            "Yıl sonu": "📅 Yıl sonu"}.get)
    if tur is None:
        tur = st.session_state.get("_son_devir_tur", DEVIR_TURLERI[0])
    st.session_state["_son_devir_tur"] = tur
    {"Cari": cari_devir_ekrani, "Stok": stok_devir_ekrani,
     "Kasa / Banka": kasa_devir_ekrani,
     "Yıl sonu": yil_sonu_ekrani}.get(tur, cari_devir_ekrani)()


def yil_sonu_ekrani() -> None:
    """Yıl sonu devir bakiyesi: bir yıldan ötekine devreden bakiyeler (bilgi amaçlı)."""
    st.subheader("📅 Yıl sonu devir bakiyesi")
    bu_yil = bugun().year
    yillar = list(range(bu_yil, 2024, -1))
    yil = st.selectbox("Yıl", yillar, key="yil_sonu_yil",
                       format_func=lambda y: f"{y}'den {y + 1}'ye devir")
    d = rapor.yil_sonu_devri(R, yil)
    if d.bitti:
        st.info(f"**{d.yil}'den {d.yil + 1}'ye devir bakiyesi** — 31.12.{d.yil} gün sonu "
                f"itibarıyla {d.yil + 1} yılına devreden bakiyeler.")
    else:
        st.info(f"**{d.yil}'den {d.yil + 1}'ye devir bakiyesi** — {d.yil} henüz bitmedi; "
                f"bugün ({gosterim(d.tarih)}) itibarıyla devredecek bakiyeler. Yıl bitince "
                f"31.12.{d.yil} kapanışı görünür.")
    st.caption("Bilgi amaçlıdır, kayıt yazmaz: program bakiyeleri yeni yıla kendiliğinden "
               "devreder, ayrıca devir girmeniz gerekmez.")
    m1, m2 = st.columns(2)
    m1.metric("Kasa + banka", tl(d.kasa_toplam))
    m2.metric("Stok (alış fiyatıyla)", tl(d.stok_degeri))
    st.caption(f"Stokta {d.stok_adet} adet ürün")
    m3, m4 = st.columns(2)
    m3.metric("Bize borçlu", tl(d.bize_borclu))
    m4.metric("Biz borçluyuz", tl(d.biz_borcluyuz))

    st.markdown("**Kasa / Banka**")
    st.dataframe(pd.DataFrame([{"Hesap": ad, "Devreden": tl(b)} for ad, b in d.hesaplar]),
                 hide_index=True, width="stretch")
    st.markdown("**Cariler**")
    if not d.cariler:
        st.caption("Devreden cari bakiyesi yok.")
    else:
        st.dataframe(pd.DataFrame([{
            "Cari": c.ad, "Tip": "Müşteri" if c.tip == "MUSTERI" else "Tedarikçi",
            "Durum": "Bize borçlu" if c.bakiye > 0 else "Biz borçluyuz",
            "Devreden": tl(abs(c.bakiye)),
        } for c in d.cariler]), hide_index=True, width="stretch")


def stok_devir_ekrani() -> None:
    kayit_sonucu_goster("stok_devir")
    st.caption("Programı kullanmaya başlamadan önce depoda olan ürünleri bir kez girin. "
               "Stok artar; kasaya ve cariye dokunmaz, alış/kâr raporuna girmez. Birim fiyat "
               "alış fiyatıdır: girilirse ürünün alış fiyatı da güncellenir.")
    satirlar_s = kart_sepeti("sepet_stok_devir", "sdv_k_", "alis_fiyat", stok_uyarisi=False)
    if not satirlar_s:
        return
    v = surum("stok_devir")
    aciklama_s = st.text_input("Açıklama", placeholder="ör. 2025 sonu sayım",
                               key=f"sdv_aciklama_{v}")
    adet_s = sum(int(x["adet"]) for x in satirlar_s)

    def temizle():
        st.session_state["sepet_stok_devir"] = []
        kalici_temizle("sdv_k_")
        surum_artir("stok_devir")

    with alt_cubuk("stok_devir"):
        kayit_dugmesi(
            "stok_devir", f"✔ Stok devrini kaydet ({adet_s} adet)",
            lambda kimlik: stok.stok_devri(R, K, satirlar=list(satirlar_s),
                                           aciklama=aciklama_s, islem_id=kimlik),
            tur="DEPO_GIRIS", hazir=ara_toplam(satirlar_s) is not None,
            basari=lambda iid: f"Stok devri kaydedildi — İşlem no: {iid} — {adet_s} adet",
            temizle=temizle)


def kasa_devir_ekrani() -> None:
    kayit_sonucu_goster("kasa_devir")
    st.caption("Programı kullanmaya başlamadan önce kasada ve bankada olan "
               "para. Her hesap (her banka) için bir kez girilir; gelir sayılmaz.")
    acilislar = kasa.gecerli_acilislar(R)
    v = surum("kasa_devir")
    hesap = st.radio("Hesap *", ["NAKIT", "BANKA"], format_func=HESAP_AD.get, horizontal=True,
                     index=1, key=f"kdv_hesap_{v}")
    k_banka = banka_sec(f"kdv_banka_{v}") if hesap == "BANKA" else ""
    if k_banka is None:
        return
    ad = kasa.hesap_etiketi(R, hesap, k_banka)
    anahtar = kasa.acilis_anahtari(hesap, k_banka)
    if anahtar in acilislar:
        a = acilislar[anahtar]
        st.info(f"{ad} devri zaten girilmiş: {tl(a['toplam'])} "
                f"({gosterim(a['tarih'])}). Değiştirmek için "
                f"{'Banka' if hesap == 'BANKA' else 'Kasa'} > Açılış tablosunda satırı "
                "işaretleyip silin, sonra yeniden girin.")
        return
    k_tutar = tutar_girisi("Tutar *", key=f"kdv_tutar_{anahtar}_{v}",
                           yardim="Devir tarihindeki hesap bakiyesi.")
    k_tarih = st.date_input("Devir tarihi *", value=bugun(), max_value=bugun(),
                            format="DD.MM.YYYY", key=f"kdv_tarih_{v}")
    k_aciklama = st.text_input("Açıklama", key=f"kdv_aciklama_{v}")
    with alt_cubuk("kasa_devir"):
        kayit_dugmesi(
            "kasa_devir", f"✔ {ad} devrini kaydet ({tl(k_tutar)})",
            lambda kimlik: kasa.acilis_bakiyesi(R, K, hesap=hesap, tutar=k_tutar, tarih=k_tarih,
                                                aciklama=k_aciklama, banka_id=k_banka,
                                                islem_id=kimlik),
            tur="ACILIS", hazir=k_tutar > 0,
            basari=lambda iid: f"{ad} devri kaydedildi — İşlem no: {iid} — {tl(k_tutar)}",
            temizle=lambda: surum_artir("kasa_devir"))


def cari_devir_ekrani() -> None:
    kayit_sonucu_goster("devir")
    st.caption("Programı kullanmaya başlamadan önceki borç ve alacakları bir kez girin. "
               "Kasaya ve stoğa dokunmaz, satış raporuna girmez; yalnızca carinin "
               "bakiyesini (ve istenirse taksitlerini) açar.")
    dmap = {c.cari_id: c for c in cariler if not cari.sabit_mi(c.cari_id)}
    if not dmap:
        st.info("Önce Cariler ekranından müşteri veya tedarikçi ekleyin.")
        return
    v = surum("devir")
    tip_adi = {"MUSTERI": "Müşteri", "TEDARIKCI": "Tedarikçi"}
    dcid = st.selectbox("Cari *", list(dmap), index=None, key=f"dvr_cari_{v}",
                        placeholder="Müşteri veya tedarikçi seçin…",
                        format_func=lambda i: f"{dmap[i].etiket} — {tip_adi.get(dmap[i].tip, '')}")
    if not dcid:
        return
    c = dmap[dcid]
    if onceki := devir.onceki_devirler(R, dcid):
        st.warning(f"Bu cariye daha önce {len(onceki)} devir girilmiş "
                   f"({', '.join(str(i['islem_id']) for i in onceki)}). "
                   "Aynı borcu iki kez girmediğinizden emin olun.")
    yonler = [True, False]
    bize_borclu = st.radio(
        "Durum *", yonler, horizontal=True, key=f"dvr_yon_{dcid}_{v}",
        format_func=lambda b: devir.YON_ADLARI[(c.tip, b)])
    d_tutar = tutar_girisi("Kalan tutar *", key=f"dvr_tutar_{dcid}_{v}",
                           yardim="Bugün itibarıyla kalan (ödenmemiş) tutar.")
    d_tarih = st.date_input("Devir tarihi *", value=bugun(), max_value=bugun(),
                            format="DD.MM.YYYY", key=f"dvr_tarih_{v}")
    taksit_sayisi, ilk_vade = 0, None
    if c.tip == "MUSTERI" and bize_borclu:
        if st.toggle("Kalan tutarı taksitlere böl", key=f"dvr_taksitli_{dcid}_{v}"):
            c1, c2 = st.columns(2)
            taksit_sayisi = c1.number_input("Kalan taksit sayısı *", min_value=1,
                                            max_value=taksit.EN_FAZLA_TAKSIT, value=1, step=1,
                                            key=f"dvr_ts_{dcid}_{v}")
            ilk_vade = c2.date_input("Sıradaki taksitin vadesi *", value=bugun(),
                                     format="DD.MM.YYYY", key=f"dvr_vade_{dcid}_{v}",
                                     help="Geçmiş bir tarih olabilir; o taksit geciken görünür.")
            if d_tutar > 0:
                try:
                    plan = devir.plan_onizleme(d_tutar, taksit_sayisi, ilk_vade)
                    st.dataframe(pd.DataFrame([
                        {"Sıra": p_.sira, "Vade": gosterim(p_.vade), "Tutar": tl(p_.tutar)}
                        for p_ in plan]), hide_index=True)
                except IsKuraliHatasi as e:
                    st.warning(str(e))
    d_aciklama = st.text_input("Açıklama", placeholder="ör. eski defter, 2025 koltuk satışı",
                               key=f"dvr_aciklama_{v}")
    with alt_cubuk("devir"):
        kayit_dugmesi(
            "devir", f"✔ Devri kaydet ({tl(d_tutar)})",
            lambda kimlik: devir.devir(R, K, cari_id=dcid, tutar=d_tutar,
                                       bize_borclu=bize_borclu, tarih=d_tarih,
                                       taksit_sayisi=taksit_sayisi, ilk_vade=ilk_vade,
                                       aciklama=d_aciklama, islem_id=kimlik),
            tur="DEVIR", hazir=d_tutar > 0,
            basari=lambda iid: (f"Devir kaydedildi — İşlem no: {iid} — {c.ad} "
                                f"{devir.YON_ADLARI[(c.tip, bize_borclu)].lower()} {tl(d_tutar)}"
                                + (f", {taksit_sayisi} taksit" if taksit_sayisi else "")),
            temizle=lambda: surum_artir("devir"))


def fatura_ekrani() -> None:
    """Satış, alış ve iadeleri tek 'Fatura' başlığında: önce tür seçilir (yasal fatura
    kesilmez). Düğmeler 2×2: Satış / Alış, altında Satış iade / Alış iade."""
    st.session_state.setdefault("fatura_tur", FATURA_TURLERI[0])
    tur = st.segmented_control("Fatura türü", FATURA_TURLERI, key="fatura_tur",
                               format_func=lambda t: f"{FATURA_SIMGE.get(t, '')} {t}",
                               label_visibility="collapsed", width="stretch")
    if tur is None:  # seçili olana tekrar basınca boşalmasın
        tur = st.session_state.get("_son_fatura_tur", FATURA_TURLERI[0])
    st.session_state["_son_fatura_tur"] = tur
    {"Satış": satis_ekrani, "Alış": alis_ekrani,
     "Satış iade": lambda: iade_ekrani(True),
     "Alış iade": lambda: iade_ekrani(False)}.get(tur, satis_ekrani)()


{
    "📄 Fatura": fatura_ekrani, "💵 Tahsilat": tahsilat_ekrani, "🧾 Gider": gider_ekrani,
    "📤 Ödeme": odeme_ekrani, "📒 Devir": devir_ekrani,
}.get(secim, fatura_ekrani)()
