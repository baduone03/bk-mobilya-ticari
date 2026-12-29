"""Sayfa değil: ödeme hesabı seçimi (kasa / banka / kart / cariye aktar) ve form yardımcıları.
İşlem Gir ve Kasa > Giderler ortak kullanır."""
from decimal import Decimal

import streamlit as st

from core import schema
from services import cari, dokum, kasa
from services import banka as banka_srv
from services import kart as kart_srv
from utils.para import tl
from views.ortak import repo

HESAP_AD = {"NAKIT": "Kasa", "BANKA": "Banka", "POS": "POS"}
# Şirket kredi kartları Banka > Kartlar'da tanımlanır; Ödeme ve Gider girişinde
# "💳 Kredi kartı (şirket)" seçeneğiyle kullanılır (kullanıcı isteği).
KART = "__KART__"   # radyo seçeneği; kayıtta seçilen kartın kimliği yazılır
KART_AD = "💳 Kredi kartı (şirket)"
AKTAR = schema.CARI_AKTARIM
AKTAR_AD = "🔁 Cariye aktar"


def _kartlar() -> dict:
    return {k.kart_id: k for k in kart_srv.kartlar(repo(), yalniz_aktif=True)}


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


def aktarim_secimi(key: str, *, giris: bool, tutar=Decimal(0), haric: str | None = None) -> str | None:
    """"Cariye aktar" seçilince karşı cari seçimi ve bakiyeye etkisi. Seçilen cari_id döner.

    giris=True: para bize gelecekti, doğrudan karşı cariye gitti (karşı cariye borç).
    giris=False: ödemeyi karşı cari bizim yerimize yaptı (karşı cariye alacak).
    """
    R = repo()
    hmap = {c.cari_id: c for c in sorted(
        (c for c in cari.cari_listesi(R) if c.cari_id != haric and not cari.sabit_mi(c.cari_id)),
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
        ad = next((c.ad for c in cari.cari_listesi(repo()) if c.cari_id == karsi), "")
        return f"→ {ad} hesabına aktarıldı"
    kart = _kartlar().get(hesap)
    return f"({kart.etiket if kart else HESAP_AD.get(hesap, hesap)})"


def banka_sec(key: str, *, etiket: str = "Hangi banka? *", zorunlu: bool = True,
              tutar=None, cikis: bool = False) -> str | None:
    """Banka > Bankalar'da tanımlı aktif bankalardan dokunarak seçim.

    Seçilen bankanın kimliğini döner; hiç banka tanımlı değilse "" (eski davranış:
    banka seçilmeden kaydedilir), seçim yapılmadıysa None."""
    R = repo()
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
    kartlar = _kartlar()
    if not kartlar:
        st.warning("Henüz kart yok: önce Banka > Kartlar'dan şirket kartını ekleyin.")
        return hesap, True, None
    kid = st.segmented_control(
        "Hangi kart? *", list(kartlar), format_func=lambda i: kartlar[i].ad, key=f"{key}_kart",
        default=next(iter(kartlar)) if len(kartlar) == 1 else None)
    if kid not in kartlar:
        st.warning("Hangi kartla ödendiğini seçin.")
        return hesap, True, None
    hesap = kid
    k = kartlar[hesap]
    tutar = tutar or Decimal(0)
    st.caption(f"💳 **{k.ad}** · Limit {tl(k.limit)} · Borç {tl(k.borc)} · "
               f"Kalan limit **{tl(k.kalan_limit)}**"
               + (f" → bu işlemden sonra **{tl(k.kalan_limit - tutar)}**" if tutar > 0 else ""))
    uyari = kart_srv.limit_uyarisi(repo(), hesap, tutar) if tutar > 0 else None
    if uyari:
        st.warning(uyari)   # engellemez: kalan limit eksiye düşebilir
    return hesap, False, None
