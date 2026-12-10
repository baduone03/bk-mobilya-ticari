"""Kayıt güvenilirliği: atomik yazım, yanıt kaybında güvenli yeniden deneme,
eşzamanlı işlemler ve yarım kalmış iptalin tamamlanması."""
import threading
import time
from collections import Counter
from datetime import date
from decimal import Decimal

import pytest

from core import schema
from core.ids import yeni_id
from core.repo import BelirsizKayitHatasi, MemoryRepo, RepoHatasi, SheetsRepo, semayi_hazirla
from services import cari, iptal, rapor, satis, stok, tahsilat, taksit
from services.ortak import IsKuraliHatasi, islem_durumu
from tests.fakes import FakeSpreadsheet
from tests.yardimci import K, kasa, musteri

D = Decimal


# ---------------------------------------------------------------------------
# Yardımcılar
# ---------------------------------------------------------------------------
class YavasRepo(MemoryRepo):
    """Okumaları yavaşlatarak 'oku → doğrula → yaz' yarışını kışkırtır."""
    gecikme = 0.03

    def read(self, sekme):
        sonuc = super().read(sekme)
        time.sleep(self.gecikme)
        return sonuc


def _sheets_repo():
    ss = FakeSpreadsheet()
    r = SheetsRepo(ss, bekle=lambda s: None)
    semayi_hazirla(r)
    return r, ss


def _urun(repo, stok_adedi=5, fiyat=1000):
    u = stok.urun_ekle(repo, K, ad=f"Koltuk {yeni_id('x')}")
    return stok.varyant_ekle(repo, K, urun_id=u, alis_fiyat=600, satis_fiyat=fiyat,
                             acilis_stogu=stok_adedi)


def _sat(repo, v, **kw):
    return satis.pesin_satis(repo, K, odeme_hesabi="NAKIT",
                             satirlar=[{"varyant_id": v, "adet": 1, "birim_fiyat": 1000}], **kw)


def _eszamanli(*isler):
    """İşleri aynı anda başlatır; (sonuçlar, hatalar) döner."""
    engel = threading.Barrier(len(isler))
    sonuclar, hatalar = [], []

    def calis(f):
        engel.wait()
        try:
            sonuclar.append(f())
        except Exception as e:  # noqa: BLE001
            hatalar.append(e)

    th = [threading.Thread(target=calis, args=(f,)) for f in isler]
    for t in th:
        t.start()
    for t in th:
        t.join()
    return sonuclar, hatalar


def _sifirsiz(d):
    return {k: v for k, v in d.items() if v}


def _durum(repo):
    return (_sifirsiz(stok.stok_adetleri(repo)), _sifirsiz(rapor.kasa_bakiyeleri(repo)),
            _sifirsiz(cari.bakiyeler(repo)))


def _satir_sayisi(repo, sekme, islem_id):
    return sum(1 for k in repo.read(sekme) if str(k.get("islem_id")) == islem_id)


# ---------------------------------------------------------------------------
# Atomik yazım
# ---------------------------------------------------------------------------
def test_memoryrepo_uygula_ya_hepsi_ya_hicbiri():
    r = MemoryRepo(); semayi_hazirla(r)
    once = {s: len(r.read(s)) for s in schema.SEKMELER}
    with pytest.raises(RepoHatasi, match="bulunamadı"):
        r.uygula({schema.LOG: [{"zaman": "x", "eylem": "y"}]},
                 [(schema.TAKSITLER, "TKS-YOK", {"odenen": 1})])
    assert {s: len(r.read(s)) for s in schema.SEKMELER} == once


def test_sheets_tum_islem_tek_batchupdate_ve_metin_formul_olmaz():
    r, ss = _sheets_repo()
    v = _urun(r)
    m = cari.cari_ekle(r, K, tip="MUSTERI", ad="=HYPERLINK(\"x\")", telefon="05321234567")
    ss.batch_cagri = 0
    iid = satis.taksitli_satis(r, K, cari_id=m, taksit_sayisi=3, ilk_vade=date(2027, 1, 31),
                               pesinat=100, pesinat_hesabi="NAKIT", aciklama="=1+1",
                               satirlar=[{"varyant_id": v, "adet": 1, "birim_fiyat": 1000}])
    assert ss.batch_cagri == 1   # başlık, satır, stok, kasa, cari, taksit, log: tek istek
    assert r.find(schema.ISLEMLER, iid)["aciklama"] == "=1+1"   # metin olarak saklandı
    assert r.find(schema.CARILER, m)["telefon"] == "05321234567"
    assert len(taksit.taksitler(r, cari_id=m)) == 3


def test_sheets_4xx_red_hicbir_sey_yazmaz_ve_tekrar_denenmez():
    r, ss = _sheets_repo()
    v = _urun(r)

    class Red(Exception):
        response = type("R", (), {"status_code": 400})()

    def reddet(govde):
        ss.batch_cagri += 1
        raise Red("bad request")
    ss.batch_update = reddet
    ss.batch_cagri = 0
    with pytest.raises(RepoHatasi, match="reddetti"):
        _sat(r, v)
    assert ss.batch_cagri == 1
    assert [i["tip"] for i in r.read(schema.ISLEMLER)] == ["STOK_DUZELTME"]


# ---------------------------------------------------------------------------
# Kesinti ve yanıt kaybı
# ---------------------------------------------------------------------------
def test_yanit_kaybi_dogrulanir_ikinci_kayit_yok():
    r, ss = _sheets_repo()
    v = _urun(r)
    ss.arizalar = ["sonra"]          # yazıldı ama yanıt kayboldu
    ss.batch_cagri = 0
    iid = _sat(r, v)
    assert ss.batch_cagri == 1       # kontrol 'yazılmış' dedi, tekrar gönderilmedi
    assert _satir_sayisi(r, schema.ISLEMLER, iid) == 1
    assert _satir_sayisi(r, schema.KASA_HAREKETLERI, iid) == 1
    assert stok.stok_adedi(r, v) == 4


def test_istek_ulasmadiysa_bir_kez_daha_gonderilir():
    r, ss = _sheets_repo()
    v = _urun(r)
    ss.arizalar = ["once"]
    ss.batch_cagri = 0
    iid = _sat(r, v)
    assert ss.batch_cagri == 2
    assert _satir_sayisi(r, schema.ISLEMLER, iid) == 1
    assert stok.stok_adedi(r, v) == 4


def test_iki_kez_kesinti_belirsiz_hata_ayni_kimlikle_tekrar_tek_kayit():
    r, ss = _sheets_repo()
    v = _urun(r)
    kimlik = yeni_id("SATIS")
    ss.arizalar = ["once", "once"]
    with pytest.raises(BelirsizKayitHatasi) as e:
        _sat(r, v, islem_id=kimlik)
    assert e.value.kimlik == kimlik
    assert islem_durumu(r, kimlik) is None           # "durumu kontrol et": kaydedilmemiş
    assert _sat(r, v, islem_id=kimlik) == kimlik      # aynı kimlikle yeniden dene
    assert _sat(r, v, islem_id=kimlik) == kimlik      # bir daha: yine tek kayıt
    assert _satir_sayisi(r, schema.ISLEMLER, kimlik) == 1
    assert stok.stok_adedi(r, v) == 4


def test_yanit_kaybi_dogrulanamazsa_ayni_kimlikle_tekrar_cift_kayit_uretmez(monkeypatch):
    r, ss = _sheets_repo()
    v = _urun(r)
    m = musteri(r)
    satis.acik_hesap_satis(r, K, cari_id=m, vade=date(2026, 12, 1),
                           satirlar=[{"varyant_id": v, "adet": 1, "birim_fiyat": 1000}])
    kimlik = yeni_id("TAHSILAT")
    ss.arizalar = ["sonra"]
    monkeypatch.setattr(r, "_kontrol_et", lambda k: None)   # kontrol okuması da koptu
    with pytest.raises(BelirsizKayitHatasi):
        tahsilat.tahsilat(r, K, cari_id=m, tutar=400, odeme_hesabi="NAKIT", islem_id=kimlik)
    monkeypatch.undo()
    assert islem_durumu(r, kimlik) is not None        # aslında yazılmış
    s = tahsilat.tahsilat(r, K, cari_id=m, tutar=400, odeme_hesabi="NAKIT", islem_id=kimlik)
    assert s.zaten_kayitli and s.taksit_sayisi == 1
    assert _satir_sayisi(r, schema.ISLEMLER, kimlik) == 1
    assert _satir_sayisi(r, schema.TAHSILAT_DAGITIMLARI, kimlik) == 1
    assert kasa(r) == {"NAKIT": D(400)}
    assert cari.bakiye(r, m) == D(600)
    assert taksit.taksitler(r, cari_id=m)[0].odenen == D(400)


def test_kimlik_onek_uyusmazligi_reddedilir(repo):
    with pytest.raises(IsKuraliHatasi, match="türüne ait değil"):
        satis.pesin_satis(repo, K, odeme_hesabi="NAKIT", islem_id=yeni_id("GIDER"),
                          satirlar=[{"varyant_id": "x", "adet": 1, "birim_fiyat": 1}])


# ---------------------------------------------------------------------------
# Eşzamanlı işlemler
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("repo_turu", ["memory", "sheets"])
def test_tek_stoklu_urune_eszamanli_iki_satis_yalnizca_biri_tamamlanir(repo_turu):
    if repo_turu == "memory":
        r = YavasRepo(); semayi_hazirla(r)
    else:
        r, _ = _sheets_repo()
    v = _urun(r, stok_adedi=1)
    sonuclar, hatalar = _eszamanli(lambda: _sat(r, v), lambda: _sat(r, v))
    assert len(sonuclar) == 1 and len(hatalar) == 1
    assert isinstance(hatalar[0], IsKuraliHatasi) and "Yetersiz stok" in str(hatalar[0])
    assert stok.stok_adedi(r, v) == 0
    assert kasa(r) == {"NAKIT": D(1000)}


def test_kilit_olmadan_yaris_olusur(monkeypatch):
    """Testin anlamlı olduğunu gösterir: kilit devre dışıyken iki satış da geçer."""
    from contextlib import nullcontext
    r = YavasRepo(); semayi_hazirla(r)
    v = _urun(r, stok_adedi=1)
    monkeypatch.setattr(YavasRepo, "kilit", lambda self: nullcontext(self))
    sonuclar, _ = _eszamanli(lambda: _sat(r, v), lambda: _sat(r, v))
    assert len(sonuclar) == 2 and stok.stok_adedi(r, v) == -1


@pytest.mark.parametrize("repo_turu", ["memory", "sheets"])
def test_ayni_taksite_eszamanli_iki_odeme_ikisi_de_dogru_yansir(repo_turu):
    if repo_turu == "memory":
        r = YavasRepo(); semayi_hazirla(r)
    else:
        r, _ = _sheets_repo()
    v = _urun(r)
    m = musteri(r)
    satis.taksitli_satis(r, K, cari_id=m, taksit_sayisi=1, ilk_vade=date(2026, 12, 1),
                         satirlar=[{"varyant_id": v, "adet": 1, "birim_fiyat": 1000}])
    tid = taksit.taksitler(r, cari_id=m)[0].taksit_id
    sonuclar, hatalar = _eszamanli(
        lambda: tahsilat.tahsilat(r, K, cari_id=m, tutar=300, odeme_hesabi="NAKIT", taksit_id=tid),
        lambda: tahsilat.tahsilat(r, K, cari_id=m, tutar=400, odeme_hesabi="POS", taksit_id=tid))
    assert hatalar == [] and len(sonuclar) == 2
    t = taksit.taksitler(r, cari_id=m)[0]
    assert (t.odenen, t.durum) == (D(700), "KISMI")
    assert kasa(r) == {"NAKIT": D(300), "POS": D(400)}
    assert cari.bakiye(r, m) == D(300)
    assert sorted(D(str(d["tutar"])) for d in r.read(schema.TAHSILAT_DAGITIMLARI)) == [D(300), D(400)]


def test_ayni_kimlikle_eszamanli_iki_gonderim_tek_kayit():
    """Çift tıklama / iki sekmeden aynı formun gönderilmesi."""
    r = YavasRepo(); semayi_hazirla(r)
    v = _urun(r)
    kimlik = yeni_id("SATIS")
    sonuclar, hatalar = _eszamanli(lambda: _sat(r, v, islem_id=kimlik),
                                   lambda: _sat(r, v, islem_id=kimlik))
    assert hatalar == [] and sonuclar == [kimlik, kimlik]
    assert _satir_sayisi(r, schema.ISLEMLER, kimlik) == 1
    assert stok.stok_adedi(r, v) == 4


# ---------------------------------------------------------------------------
# Yarım kalmış iptal (eski sürümden kalan veri) tamamlanır
# ---------------------------------------------------------------------------
def _ters_sayilari(repo, iid):
    return Counter(
        (sekme, "ters" if (k.get("tip") == "IPTAL" or str(k.get("aciklama", "")).startswith("İptal")
                           or (sekme == schema.TAHSILAT_DAGITIMLARI and float(k["tutar"]) < 0))
         else "asil")
        for sekme in (schema.STOK_HAREKETLERI, schema.KASA_HAREKETLERI,
                      schema.CARI_HAREKETLERI, schema.TAHSILAT_DAGITIMLARI)
        for k in repo.read(sekme) if str(k["islem_id"]) == iid)


def test_yarim_satis_iptali_tamamlanir_tersler_tam_ve_tekil(repo):
    v1, v2 = _urun(repo), _urun(repo)
    m = musteri(repo)
    once = _durum(repo)
    iid = satis.taksitli_satis(
        repo, K, cari_id=m, taksit_sayisi=2, ilk_vade=date(2027, 1, 1), pesinat=200,
        pesinat_hesabi="NAKIT", teslimat=satis.TeslimatGirdisi(planlanan_tarih=date(2027, 1, 5)),
        satirlar=[{"varyant_id": v1, "adet": 1, "birim_fiyat": 1000},
                  {"varyant_id": v2, "adet": 2, "birim_fiyat": 500}])
    # Eski sürüm: iptal stok tersinin yalnız birini ve kasa tersini yazıp kopmuş
    ref = "IPT-20261201-DEADBEEF"
    sh = [h for h in repo.read(schema.STOK_HAREKETLERI) if h["islem_id"] == iid]
    kh = [h for h in repo.read(schema.KASA_HAREKETLERI) if h["islem_id"] == iid]
    repo.append_rows(schema.STOK_HAREKETLERI, [{
        "hareket_id": yeni_id("stok_hareket"), "tarih": "2026-12-01 10:00:00",
        "varyant_id": sh[0]["varyant_id"], "miktar": -sh[0]["miktar"], "islem_id": iid, "tip": "IPTAL"}])
    repo.append_rows(schema.KASA_HAREKETLERI, [{
        "hareket_id": yeni_id("kasa_hareket"), "tarih": "2026-12-01 10:00:00", "hesap": kh[0]["hesap"],
        "tutar": -kh[0]["tutar"], "islem_id": iid, "aciklama": f"İptal ({ref}): Satış peşinatı"}])
    o = iptal.onizleme(repo, iid)
    assert o.engel is None
    assert iptal.iptal_et(repo, K, iid, "yeniden deneme") == ref   # önceki kimlik korunur
    n = _ters_sayilari(repo, iid)
    for sekme in (schema.STOK_HAREKETLERI, schema.KASA_HAREKETLERI, schema.CARI_HAREKETLERI):
        assert n[(sekme, "ters")] == n[(sekme, "asil")] > 0, sekme
    assert _durum(repo) == once
    assert {t["durum"] for t in repo.read(schema.TAKSITLER)} == {"IPTAL"}
    assert repo.read(schema.TESLIMATLAR)[0]["durum"] == "IPTAL"
    assert repo.find(schema.ISLEMLER, iid)["iptal_ref"] == ref
    with pytest.raises(IsKuraliHatasi, match="zaten iptal"):
        iptal.iptal_et(repo, K, iid, "bir daha")


def test_yarim_tahsilat_iptali_taksit_ve_dagilim_tutarli(repo):
    v = _urun(repo)
    m = musteri(repo)
    satis.taksitli_satis(repo, K, cari_id=m, taksit_sayisi=2, ilk_vade=date(2026, 11, 1),
                         satirlar=[{"varyant_id": v, "adet": 1, "birim_fiyat": 1000}])
    once = _durum(repo)
    s = tahsilat.tahsilat(repo, K, cari_id=m, tutar=700, odeme_hesabi="NAKIT")
    dag = tahsilat.dagitimlar(repo, s.islem_id)
    assert len(dag) == 2
    # Eski sürüm: dağılımın yalnız ilk satırının tersi ve cari tersi yazılmış, taksitler güncellenmemiş
    ref = "IPT-20261201-0BADF00D"
    ch = [h for h in repo.read(schema.CARI_HAREKETLERI) if h["islem_id"] == s.islem_id][0]
    repo.append_rows(schema.TAHSILAT_DAGITIMLARI, [{
        "dagitim_id": yeni_id("dagitim"), "islem_id": s.islem_id,
        "taksit_id": dag[0]["taksit_id"], "tutar": -dag[0]["tutar"]}])
    repo.append_rows(schema.CARI_HAREKETLERI, [{
        "hareket_id": yeni_id("cari_hareket"), "tarih": "2026-12-01", "cari_id": m,
        "borc": ch["alacak"], "alacak": 0, "islem_id": s.islem_id,
        "aciklama": f"İptal ({ref}): Tahsilat"}])
    assert iptal.iptal_et(repo, K, s.islem_id, "yeniden") == ref
    n = _ters_sayilari(repo, s.islem_id)
    for sekme in (schema.KASA_HAREKETLERI, schema.CARI_HAREKETLERI, schema.TAHSILAT_DAGITIMLARI):
        assert n[(sekme, "ters")] == n[(sekme, "asil")] > 0, sekme
    assert _durum(repo) == once
    assert [(t.odenen, t.durum) for t in taksit.taksitler(repo, cari_id=m)] == [
        (0, "BEKLIYOR"), (0, "BEKLIYOR")]


def test_iptal_yaniti_kaybolursa_tekrar_gonderilmez():
    r, ss = _sheets_repo()
    v = _urun(r)
    iid = _sat(r, v)
    ss.arizalar = ["sonra"]
    ss.batch_cagri = 0
    ref = iptal.iptal_et(r, K, iid, "x")
    assert ss.batch_cagri == 1
    assert r.find(schema.ISLEMLER, iid)["iptal_ref"] == ref
    n = _ters_sayilari(r, iid)
    assert n[(schema.STOK_HAREKETLERI, "ters")] == 1 and n[(schema.KASA_HAREKETLERI, "ters")] == 1
    assert stok.stok_adedi(r, v) == 5
