"""Montaj: reçeteler (hangi üründe hangi malzemeden kaç adet), montaj kaydı, malzeme durumu."""
from decimal import Decimal

import pandas as pd
import streamlit as st

from services import ayarlar, montaj, stok
from utils.para import tl
from utils.tarih import gosterim
from views.ortak import (
    adet_girisi, bekleyen_bildirimi_goster, kaydet, kayit_dugmesi, kayit_sonucu_goster,
    kullanici, repo, tutar_girisi, tutar_hatasi_var,
)

bekleyen_bildirimi_goster()
R, K = repo(), kullanici()

varyantlar = {v.varyant_id: v for v in stok.varyant_listesi(R, sadece_aktif=True)}
RECETELER = montaj.receteler(R)
EKSI_STOK = ayarlar.oku(R).eksi_stok_izni


def ad(vid: str) -> str:
    v = varyantlar.get(vid)
    return montaj.ad(v) if v else "(pasif/bulunamadı)"


def surum(anahtar: str) -> int:
    return st.session_state.get(f"_surum_{anahtar}", 0)


def surum_artir(anahtar: str) -> None:
    st.session_state[f"_surum_{anahtar}"] = surum(anahtar) + 1


st.title("🔧 Montaj")
tab_montaj, tab_recete, tab_malzeme, tab_gecmis = st.tabs(
    ["🔧 Montaj gir", "📋 Reçeteler", "🧩 Malzeme durumu", "📜 Geçmiş"])

# ---------------------------------------------------------------------------
with tab_montaj:
    kayit_sonucu_goster("montaj")
    hazir_receteler = {vid: r for vid, r in RECETELER.items() if vid in varyantlar}
    if not hazir_receteler:
        st.info("Henüz reçete yok. Önce **📋 Reçeteler** sekmesinden bir ürünün hangi "
                "malzemeden kaç adet gerektirdiğini girin (ör. 1 sandalye = 1 iskelet + "
                "2 sünger + 1 kumaş).")
    else:
        v = surum("montaj")
        mid = st.selectbox("Monte edilen ürün *", list(hazir_receteler), index=None,
                           key=f"mnt_urun_{v}", placeholder="Ürün seçin…",
                           format_func=lambda i: f"{hazir_receteler[i].ad} · "
                                                 f"malzeme {hazir_receteler[i].yapilabilir} adete yeter")
        if mid:
            r = hazir_receteler[mid]
            adet = adet_girisi("Kaç adet monte edildi? *", key=f"mnt_adet_{mid}_{v}", deger=1,
                               en_az=1)
            satirlar = montaj.onizleme(r, adet)
            st.markdown("**Kullanılacak malzeme**")
            for s in satirlar:
                if s.yeterli:
                    st.markdown(f"✅ {s.bilesen.ad}: **{s.gerekli}** adet · stokta {s.bilesen.stok}")
                else:
                    st.markdown(f"❌ {s.bilesen.ad}: **{s.gerekli}** adet · stokta "
                                f"{s.bilesen.stok} · :red[**{s.eksik} eksik**]")
            yetmiyor = any(not s.yeterli for s in satirlar)
            if yetmiyor and not EKSI_STOK:
                st.error(f"Malzeme yetmiyor. Eldeki malzemeyle en fazla **{r.yapilabilir}** adet "
                         "monte edilebilir. Stok sayımı yanlışsa Stok > Sayım düzeltme'den düzeltin.")
            elif yetmiyor:
                st.warning("Malzeme stoğu eksiye düşecek (Ayarlar'da eksi stok izni açık).")
            birim = r.malzeme_maliyeti
            st.caption(f"Malzeme maliyeti: adet başı **{tl(birim)}** · toplam **{tl(birim * adet)}**"
                       + (f" · işçilik dahil tahmini adet başı {tl(r.tam_maliyet)}"
                          if r.iscilik else ""))
            if r.fiyatsiz:
                st.caption("ℹ️ Alış fiyatı girilmemiş malzeme var (maliyet eksik hesaplanır): "
                           + ", ".join(b.ad for b in r.fiyatsiz))
            aciklama = st.text_input("Açıklama", key=f"mnt_acik_{mid}_{v}",
                                     placeholder="ör. Ahmet usta, 2. parti")
            kayit_dugmesi(
                "montaj", f"✔ Montajı kaydet ({adet} adet)",
                lambda kimlik: montaj.montaj(R, K, varyant_id=mid, adet=adet, aciklama=aciklama,
                                             islem_id=kimlik),
                tur="MONTAJ", hazir=EKSI_STOK or not yetmiyor,
                temizle=lambda: surum_artir("montaj"),
                basari=lambda iid: (f"Montaj kaydedildi — {r.ad}: {adet} adet stoğa girdi, "
                                    f"malzemeler stoktan düştü — İşlem no: {iid}"))
        st.caption("Montaj kasa ve cari hesapları etkilemez; yalnızca stok değişir. "
                   "İşçi ücretlerini İşlem Gir > Gider'e “Maaş” olarak girin.")

# ---------------------------------------------------------------------------
with tab_recete:
    if len(varyantlar) < 2:
        st.info("Reçete için Stok ekranında hem ürünü (ör. Sandalye – Lila) hem de "
                "malzemeleri (ör. Demir İskelet, Sünger – Lila) tanımlayın.")
    else:
        sirali = sorted(varyantlar, key=lambda i: (i not in RECETELER, ad(i).casefold()))
        mid = st.selectbox("Hangi ürünün reçetesi?", sirali, index=None, key="rct_urun",
                           placeholder="Monte edilen ürünü seçin…",
                           format_func=lambda i: ("📋 " if i in RECETELER else "") + ad(i))
        if mid:
            anahtar = f"rct_kalem_{mid}"
            if anahtar not in st.session_state:
                mevcut = RECETELER.get(mid)
                st.session_state[anahtar] = (
                    [{"varyant_id": b.varyant_id, "miktar": b.miktar} for b in mevcut.bilesenler]
                    if mevcut else [])
            kalemler: list[dict] = st.session_state[anahtar]
            mevcut = RECETELER.get(mid)
            st.caption("1 adet ürün için gereken malzemeleri girin."
                       + (" Kayıtlı reçete yüklendi; değiştirip yeniden kaydedebilirsiniz."
                          if mevcut else ""))

            digerleri = {k: r for k, r in RECETELER.items() if k != mid}
            if digerleri and not kalemler:
                c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
                kaynak = c1.selectbox("Başka ürünün reçetesinden kopyala (isteğe bağlı)",
                                      list(digerleri), index=None, key=f"rct_kopya_{mid}",
                                      format_func=lambda i: digerleri[i].ad,
                                      placeholder="ör. aynı modelin başka rengi")
                if c2.button("Kopyala", disabled=not kaynak, key=f"rct_kopyala_{mid}"):
                    st.session_state[anahtar] = [{"varyant_id": b.varyant_id, "miktar": b.miktar}
                                                 for b in digerleri[kaynak].bilesenler]
                    st.rerun()

            secenek = [i for i in sorted(varyantlar, key=lambda i: ad(i).casefold()) if i != mid]
            ev = surum(f"rct_{mid}")
            with st.form(f"rct_ekle_{mid}_{ev}", border=False):
                bid = st.selectbox("Malzeme ekle", secenek, index=None, key=f"rct_bilesen_{mid}_{ev}",
                                   format_func=lambda i: varyantlar[i].etiket,
                                   placeholder="ör. Sünger – Lila")
                miktar = adet_girisi("1 adet ürün için kaç adet?", key=f"rct_miktar_{mid}_{ev}",
                                     deger=1, en_az=1)
                try:
                    ekle = st.form_submit_button("➕ Malzemeyi ekle", width="stretch")
                except TypeError:
                    ekle = st.form_submit_button("➕ Malzemeyi ekle", use_container_width=True)
                if ekle and bid:
                    for k in kalemler:
                        if k["varyant_id"] == bid:
                            k["miktar"] += miktar
                            break
                    else:
                        kalemler.append({"varyant_id": bid, "miktar": miktar})
                    surum_artir(f"rct_{mid}")
                    st.rerun()

            if not kalemler:
                st.caption("Henüz malzeme yok.")
            maliyet = Decimal(0)
            for i, k in enumerate(kalemler):
                v = varyantlar.get(k["varyant_id"])
                fiyat = v.alis_fiyat if v else Decimal(0)
                maliyet += fiyat * k["miktar"]
                c1, c2 = st.columns([5, 1], vertical_alignment="center")
                c1.markdown(f"• **{ad(k['varyant_id'])}** × {k['miktar']}"
                            + (f" · {tl(fiyat * k['miktar'])}" if fiyat else " · :gray[fiyat yok]"))
                if c2.button("🗑", key=f"rct_sil_{mid}_{i}", help="Malzemeyi çıkar"):
                    kalemler.pop(i)
                    st.rerun()
            iscilik = tutar_girisi(
                "İşçilik (adet başı, isteğe bağlı)", key=f"rct_iscilik_{mid}",
                deger=mevcut.iscilik if mevcut else 0,
                yardim="Yalnızca tahmini maliyeti görmek için. Stok maliyetine eklenmez; "
                       "işçi ücreti Gider'e “Maaş” olarak girilir.")
            if kalemler:
                st.markdown(f"Malzeme maliyeti: **{tl(maliyet)}**"
                            + (f" · işçilik dahil tahmini **{tl(maliyet + iscilik)}**"
                               if iscilik else ""))
            notlar = st.text_input("Not", value=mevcut.notlar if mevcut else "",
                                   key=f"rct_not_{mid}")
            c1, c2 = st.columns(2)
            if c1.button("✔ Reçeteyi kaydet", type="primary", disabled=not kalemler,
                         key=f"rct_kaydet_{mid}"):
                if not tutar_hatasi_var():
                    kaydet("recete", lambda: (montaj.recete_kaydet(
                        R, K, varyant_id=mid, bilesenler=list(kalemler), iscilik=iscilik,
                        notlar=notlar), st.session_state.pop(anahtar, None)),
                        basari=f"Reçete kaydedildi: {ad(mid)}")
            if mevcut and c2.button("Reçeteyi kaldır", key=f"rct_kaldir_{mid}"):
                kaydet("recete", lambda: (montaj.recete_kaydet(R, K, varyant_id=mid, bilesenler=[]),
                                          st.session_state.pop(anahtar, None)),
                       basari=f"Reçete kaldırıldı: {ad(mid)}")

# ---------------------------------------------------------------------------
with tab_malzeme:
    if not RECETELER:
        st.info("Reçete girilince burada hangi üründen kaç adet daha yapılabileceği ve "
                "malzeme stokları görünür.")
    else:
        st.markdown("**Eldeki malzemeyle yapılabilecek**")
        for r in sorted(RECETELER.values(), key=lambda r: r.ad.casefold()):
            darbogaz = min(r.bilesenler, key=lambda b: b.stok // b.miktar)
            st.markdown(f"• **{r.ad}**: {r.yapilabilir} adet"
                        + (f" :gray[(en az olan: {darbogaz.ad}, stokta {darbogaz.stok})]"
                           if r.bilesenler else ""))
        kullanim: dict[str, list[str]] = {}
        for r in RECETELER.values():
            for b in r.bilesenler:
                kullanim.setdefault(b.varyant_id, []).append(r.ad)
        tum = {v.varyant_id: v for v in stok.varyant_listesi(R)}
        st.markdown("**Malzeme stoğu**")
        st.dataframe(pd.DataFrame([{
            "Malzeme": montaj.ad(tum[vid]), "Stok": tum[vid].stok,
            "Alış fiyatı": tl(tum[vid].alis_fiyat) if tum[vid].alis_fiyat else "",
            "Kullanıldığı ürünler": ", ".join(urunler),
        } for vid, urunler in sorted(kullanim.items(), key=lambda x: montaj.ad(tum[x[0]]).casefold())
            if vid in tum]), hide_index=True)
        st.caption("Malzeme sayımı: Stok > Sayım düzeltme. Yeni malzeme: Stok'ta ürün ekleyin "
                   "(kategori “Malzeme”). Kayseri'den gelen malzeme Alış ya da Siparişler > "
                   "Teslim al ile stoğa girer.")

# ---------------------------------------------------------------------------
with tab_gecmis:
    kayitlar = montaj.montajlar(R)
    if not kayitlar:
        st.info("Henüz montaj kaydı yok.")
    else:
        st.dataframe(pd.DataFrame([{
            "Tarih": gosterim(m.tarih), "Ürün": m.urun, "Adet": m.adet,
            "Adet başı maliyet": tl(m.birim_maliyet), "Toplam": tl(m.toplam),
            "Durum": "İptal edildi" if m.iptal else "", "Açıklama": m.aciklama,
            "İşlem no": m.islem_id,
        } for m in kayitlar]), hide_index=True)
        st.caption("Yanlış girilen montaj Ayarlar > İşlem iptali'nden iptal edilir; "
                   "malzemeler stoğa geri döner.")
