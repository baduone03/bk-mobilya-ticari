"""Cari hesap dökümü: tüm işlemler, ürün satırları, ödemeler, taksitler, bakiye, dışa aktarma."""
import io
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from services import alis, cari, devir, dokum, iptal, odeme, satis, tahsilat
from services.ortak import IsKuraliHatasi
from tests.yardimci import K, katalog, musteri, tedarikci
from utils.tarih import TZ, bugun

D = Decimal


def _z(gun_once: int, saat=10):
    g = bugun() - timedelta(days=gun_once)
    return datetime(g.year, g.month, g.day, saat, 0, tzinfo=TZ)


@pytest.fixture
def cem(repo):
    _, a, b = katalog(repo, stoklar=(10, 10))
    m = musteri(repo, ad="Cem Demir", tel="05321112233", adres="Atakum")
    # 1) peşin satış (cariye borç yazmaz ama dökümde görünmeli)
    pesin = satis.pesin_satis(repo, K, cari_id=m, odeme_hesabi="BANKA",
                              satirlar=[{"varyant_id": b, "adet": 2, "birim_fiyat": 650}],
                              zaman=_z(40))
    # 2) taksitli satış, peşinat nakit
    taks = satis.taksitli_satis(repo, K, cari_id=m, taksit_sayisi=3,
                                ilk_vade=bugun() + timedelta(days=5), pesinat=300,
                                pesinat_hesabi="NAKIT", indirim=100,
                                satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 1500}],
                                zaman=_z(30))
    # 3) POS ile tahsilat
    ths = tahsilat.tahsilat(repo, K, cari_id=m, tutar=500, odeme_hesabi="POS", zaman=_z(20))
    # 4) iptal edilen peşin satış
    ipt = satis.pesin_satis(repo, K, cari_id=m, odeme_hesabi="NAKIT",
                            satirlar=[{"varyant_id": b, "adet": 1, "birim_fiyat": 650}],
                            zaman=_z(10))
    iptal.iptal_et(repo, K, ipt, "Yanlış müşteri")
    return {"m": m, "pesin": pesin, "taks": taks, "ths": ths.islem_id, "ipt": ipt, "a": a, "b": b}


def test_tum_islemler_urunler_ve_odemeler(repo, cem):
    d = dokum.cari_dokumu(repo, cem["m"])
    assert [i.islem_id for i in d.islemler] == [cem["pesin"], cem["taks"], cem["ths"], cem["ipt"]]
    p, t, h, x = d.islemler
    # Peşin satış: cari bakiyesine etkisi yok ama ürün ve banka ödemesi görünür
    assert p.odeme_sekli == "Peşin — Banka" and p.odemeler == {"BANKA": D("1300")}
    assert [(u.urun, u.adet, u.birim_fiyat, u.tutar) for u in p.urunler] == [
        ("Koltuk Takımı – Krem – 3+2", 2, D("650"), D("1300"))]
    assert (p.borc, p.alacak, p.bakiye) == (0, 0, 0)
    # Taksitli: indirim, peşinat, plan
    assert t.odeme_sekli == "Taksitli (3 taksit)"
    assert (t.ara_toplam, t.indirim, t.toplam) == (D("1500"), D("100"), D("1400"))
    assert t.odemeler == {"NAKIT": D("300")} and len(t.taksitler) == 3
    assert (t.borc, t.alacak, t.bakiye) == (D("1400"), D("300"), D("1100"))
    # Tahsilat: hangi taksitlere gittiği
    assert h.odemeler == {"POS": D("500")} and h.dagitim and "1/3. taksit" in h.dagitim[0]
    assert h.bakiye == D("600")
    # İptal edilen satış: işaretli, toplamlara girmez
    assert x.iptal and x.iptal_ref.startswith("IPT-")
    assert d.alisveris_toplami == D("2700")
    assert d.odeme_toplamlari == {"BANKA": D("1300"), "NAKIT": D("300"), "POS": D("500")}
    assert d.son_bakiye == cari.bakiye(repo, cem["m"]) == D("600")
    assert sum(t.kalan for t in d.acik_taksitler) == D("600")


def test_tarih_araligi_devir_ve_iptal_gizleme(repo, cem):
    d = dokum.cari_dokumu(repo, cem["m"], bugun() - timedelta(days=25), bugun(),
                          iptalleri_goster=False)
    assert [i.islem_id for i in d.islemler] == [cem["ths"]]
    assert d.devir == D("1100") and d.son_bakiye == D("600")
    assert d.alisveris_toplami == 0   # dönem içinde (iptal hariç) satış yok


def test_tedarikci_dokumu(repo):
    _, a, _ = katalog(repo)
    t = tedarikci(repo)
    alis.alis(repo, K, cari_id=t, pesin=False,
              satirlar=[{"varyant_id": a, "adet": 3, "birim_fiyat": 900}])
    odeme.odeme(repo, K, cari_id=t, tutar=1000, odeme_hesabi="BANKA")
    devir.devir(repo, K, cari_id=t, tutar=200, bize_borclu=False)
    d = dokum.cari_dokumu(repo, t)
    sekil = {i.tip: i.odeme_sekli for i in d.islemler}
    assert sekil == {"ALIS": "Veresiye (cariye borç)", "ODEME": "Banka", "DEVIR": "Devir"}
    assert d.alisveris_toplami == D("2700")
    assert d.son_bakiye == D("-1900") and "Tedarikçiye borcumuz: 1.900,00" in d.bakiye_metni


def test_html_kacislar_ve_iletisim_istege_bagli(repo, cem):
    cari.cari_guncelle(repo, K, cem["m"], ad="Cem <script>alert(1)</script>",
                       telefon="05321112233", adres="Atakum", notlar="")
    d = dokum.cari_dokumu(repo, cem["m"])
    h = dokum.dokum_html(d)
    assert "<script>alert" not in h and "&lt;script&gt;" in h
    assert "0532" not in h and "Atakum" not in h          # varsayılan: iletişim yok
    assert "fatura yerine geçmez" in h and "İPTAL EDİLDİ" in h
    assert "Koltuk Takımı – Gri – 3+3+1" in h
    h2 = dokum.dokum_html(d, iletisim=True)
    assert "05321112233" in h2 and "Atakum" in h2


def test_excel_metin_formul_olmaz_tutarlar_sayi(repo, cem):
    cari.cari_guncelle(repo, K, cem["m"], ad="=HYPERLINK(\"x\")", telefon="", adres="", notlar="")
    d = dokum.cari_dokumu(repo, cem["m"])
    wb = load_workbook(io.BytesIO(dokum.dokum_excel(d)))
    ws = wb.active
    assert ws["B1"].value == '=HYPERLINK("x")' and ws["B1"].data_type == "s"
    satirlar = list(ws.iter_rows(min_row=7, values_only=True))
    assert len(satirlar) == 4                             # her ürün satırı + tahsilat
    assert satirlar[0][5] == 2 and satirlar[0][7] == 1300.0   # adet, satır tutarı sayı
    assert dokum.dosya_adi(d, "xlsx").endswith(".xlsx") and "=" not in dokum.dosya_adi(d, "xlsx")


def test_dosya_adi_ascii(repo):
    m = musteri(repo, ad="Şükrü Öğüt & Çağ")
    assert dokum.dosya_adi(dokum.cari_dokumu(repo, m), "html") == \
        f"hesap-dokumu-Sukru-Ogut-Cag-{bugun().isoformat()}.html"


def test_hatalar(repo):
    with pytest.raises(IsKuraliHatasi, match="bulunamadı"):
        dokum.cari_dokumu(repo, "CAR-YOK")
    m = musteri(repo)
    with pytest.raises(IsKuraliHatasi, match="Başlangıç"):
        dokum.cari_dokumu(repo, m, date(2026, 12, 2), date(2026, 12, 1))
    bos = dokum.cari_dokumu(repo, m)
    assert bos.islemler == [] and bos.son_bakiye == 0 and "Hesap kapalı" in bos.bakiye_metni


# ---------------------------------------------------------------------------
# Ekstrede ürün bilgisi ve tek işlemin özeti
# ---------------------------------------------------------------------------
def test_ekstre_satirlarinda_tur_ve_urunler_gorunur(repo, cem):
    e = cari.ekstre(repo, cem["m"])
    tak = [s for s in e.satirlar if s.islem_id == cem["taks"]]
    assert tak and all(s.tur == "Satış" for s in tak)
    assert all(s.icerik == "Koltuk Takımı – Gri – 3+3+1 (1 adet)" for s in tak)
    ths = [s for s in e.satirlar if s.islem_id == cem["ths"]]
    assert ths[0].tur == "Tahsilat" and ths[0].icerik == ""
    # Peşin satışın cari hareketi olabilir; iptal ters kaydı "İptal" türüyle görünür
    ipt = [s for s in e.satirlar if s.islem_id == cem["ipt"]]
    if ipt:
        assert ipt[-1].tur == "İptal" and "(1 adet)" in ipt[-1].icerik


def test_islem_ozeti_tek_islemi_gosterir(repo, cem):
    d, i = dokum.islem_ozeti(repo, cem["m"], cem["taks"])
    assert i.islem_id == cem["taks"] and i.toplam == D("1400") and len(i.taksitler) == 3
    sayfa = dokum.islem_ozet_html(d, i)
    assert cem["taks"] in sayfa and "Satış özeti" in sayfa and dokum.UYARI in sayfa
    # Başka işlemler özetin içinde yer almaz
    assert cem["ths"] not in sayfa and cem["pesin"] not in sayfa
    # Telefon/adres yalnızca istenirse
    assert "05321112233" not in sayfa
    assert "05321112233" in dokum.islem_ozet_html(d, i, iletisim=True)
    assert dokum.islem_dosya_adi(i).isascii()


def test_islem_ozeti_baska_carinin_islemi_bulunamaz(repo, cem):
    baska = musteri(repo, ad="Başka Müşteri")
    with pytest.raises(IsKuraliHatasi):
        dokum.islem_ozeti(repo, baska, cem["taks"])


def test_islem_ozeti_kacislar(repo):
    _, a, _ = katalog(repo, stoklar=(5, 5))
    m = musteri(repo, ad="<b>Ali</b>")
    sid = satis.pesin_satis(repo, K, cari_id=m, odeme_hesabi="NAKIT", aciklama="<script>x</script>",
                            satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 100}])
    d, i = dokum.islem_ozeti(repo, m, sid)
    sayfa = dokum.islem_ozet_html(d, i)
    assert "<script>x" not in sayfa and "&lt;b&gt;Ali" in sayfa


def test_alisverisler_yalniz_satis_ve_alis_en_yeni_once(repo, cem):
    d, liste = dokum.alisverisler(repo, cem["m"])
    idler = [i.islem_id for i in liste]
    assert cem["ths"] not in idler            # tahsilat alışveriş değildir
    assert all(not i.iptal and i.tip == "SATIS" and i.urunler for i in liste)
    assert [str(i.tarih) for i in liste] == sorted((str(i.tarih) for i in liste), reverse=True)
    _, son = dokum.son_alisveris(repo, cem["m"])
    assert son is not None and son.islem_id == idler[0]
    assert "(1 adet)" in dokum.urun_ozeti(son) or "adet)" in dokum.urun_ozeti(son)


def test_fis_sade(repo, cem):
    d, i = dokum.islem_ozeti(repo, cem["m"], cem["taks"])
    fis = dokum.fis_html(d, i)
    # Ne, ne zaman, ne kadar var; işlem no, taksit/vade, telefon yok
    assert "Satış fişi" in fis and "1.400,00" in fis and "yerine geçmez" not in fis
    assert cem["taks"] not in fis and "Taksit" not in fis and "Vade" not in fis
    assert "05321112233" not in fis
    assert dokum.fis_dosya_adi(d, i).isascii()


def test_bakiye_metninde_avans_yok():
    from decimal import Decimal as Dc
    for tip in ("MUSTERI", "TEDARIKCI"):
        for b in (Dc("5"), Dc("-5")):
            assert "avans" not in dokum.bakiye_metni(b, tip).casefold()


def test_hesap_hareketleri_gunluk_dil(repo):
    """Tedarikçi: peşin alış mal+para aynı satırda, veresiye alış borç, ödeme; kalan doğru."""
    from services import alis, iptal, odeme
    from tests.yardimci import tedarikci
    _, a, _ = katalog(repo, stoklar=(0, 0))
    t = tedarikci(repo, ad="Kayseri Sünger")
    alis.alis(repo, K, cari_id=t, pesin=False,
              satirlar=[{"varyant_id": a, "adet": 4, "birim_fiyat": 850}])     # 3.400 veresiye
    odeme.odeme(repo, K, cari_id=t, tutar=2000, odeme_hesabi="NAKIT")
    alis.alis(repo, K, cari_id=t, pesin=True, odeme_hesabi="NAKIT",
              satirlar=[{"varyant_id": a, "adet": 1, "birim_fiyat": 500}])     # peşin
    yanlis = odeme.odeme(repo, K, cari_id=t, tutar=999, odeme_hesabi="NAKIT")
    iptal.iptal_et(repo, K, yanlis, "yanlış tutar")
    h = dokum.hesap_hareketleri(repo, t)
    assert (h.sol_baslik, h.sag_baslik) == ("Alış / borç", "Ödeme")
    # aynı saniyedeki kayıtlar işlem no sırasıyla gelir; içerik sıradan bağımsız kontrol edilir
    assert sorted((s.islem, s.sol, s.sag) for s in h.satirlar) == sorted([
        ("Alış", D("3400"), 0), ("Ödeme", 0, D("2000")), ("Alış", D("500"), D("500"))])
    assert any("(4 adet)" in s.icerik for s in h.satirlar)
    assert (h.toplam_sol, h.toplam_sag, h.kalan) == (D("3900"), D("2500"), D("-1400"))
    assert dokum.kalan_metni(h.kalan) == "Biz borçluyuz 1.400,00 ₺"
    # iptal edilen yalnızca istenirse görünür ve toplama girmez
    h2 = dokum.hesap_hareketleri(repo, t, iptaller=True)
    assert any(s.iptal and s.islem.startswith("❌") for s in h2.satirlar)
    assert (h2.toplam_sol, h2.toplam_sag) == (D("3900"), D("2500"))


def test_hesap_hareketleri_musteri(repo, cem):
    h = dokum.hesap_hareketleri(repo, cem["m"])
    assert (h.sol_baslik, h.sag_baslik) == ("Satış / borç", "Tahsilat")
    assert h.kalan == cari.bakiye(repo, cem["m"])
    assert any(s.islem == "Tahsilat" for s in h.satirlar)
    assert all(s.islem != "Satış" or s.icerik for s in h.satirlar)


def test_fis_numaralari_sirali_iptalde_degismez_ve_ekstrede_yazar(repo):
    from datetime import date, datetime

    from services import cari, dokum, iptal, satis, stok, tahsilat
    vid = stok.urun_ekle_tam(repo, "t", ad="Masa", alis_fiyat=50, satis_fiyat=100, acilis_stogu=9)
    a = cari.cari_ekle(repo, "t", tip="MUSTERI", ad="A")
    b = cari.cari_ekle(repo, "t", tip="MUSTERI", ad="B")

    def sat(c, saat):
        return satis.acik_hesap_satis(
            repo, "t", cari_id=c, vade=date(2026, 12, 30), zaman=datetime(2026, 12, 1, saat),
            satirlar=[{"varyant_id": vid, "adet": 1, "birim_fiyat": 100}])
    s1, s2, s3 = sat(a, 9), sat(b, 10), sat(a, 11)
    tahsilat.tahsilat(repo, "t", cari_id=a, tutar=10, odeme_hesabi="NAKIT")
    e = dokum.hesap_hareketleri(repo, a)
    assert [dokum.satir_aciklamasi(x) for x in e.satirlar] == [
        "0001 nolu satış", "0003 nolu satış", "Kasa"]
    iptal.iptal_et(repo, "t", s2, "")
    s4 = sat(b, 12)
    nolar = dokum.fis_numaralari(repo)
    assert [nolar[x] for x in (s1, s2, s3, s4)] == ["0001", "0002", "0003", "0004"]
    d, i = dokum.son_alisveris(repo, b)
    assert "Fiş no: 0004" in dokum.fis_html(d, i)


def test_satis_fis_no_sifirlama_eskileri_ayirir_kayit_degistirmez(repo):
    from datetime import date

    import pytest

    from core import schema
    from services import alis, ayarlar, cari, dokum, iptal, satis, stok
    from services.ortak import IsKuraliHatasi
    vid = stok.urun_ekle_tam(repo, "t", ad="Masa", alis_fiyat=50, satis_fiyat=100, acilis_stogu=20)
    a = cari.cari_ekle(repo, "t", tip="MUSTERI", ad="A")
    t = cari.cari_ekle(repo, "t", tip="TEDARIKCI", ad="T")
    satir = [{"varyant_id": vid, "adet": 1, "birim_fiyat": 100}]

    def sat():
        beklenen = dokum.siradaki_fis_no(repo)
        s = satis.acik_hesap_satis(repo, "t", cari_id=a, vade=date(2027, 1, 30), satirlar=satir)
        assert dokum.fis_numaralari(repo)[s] == beklenen     # önizlemedeki numara = kayıttaki
        return s
    with pytest.raises(IsKuraliHatasi):                      # hiç satış yokken gerek yok
        ayarlar.fis_no_sifirla(repo, "t")
    s1, s2 = sat(), sat()
    al = alis.alis(repo, "t", cari_id=t, satirlar=satir, pesin=False)
    once = repo.read(schema.ISLEMLER)
    ayarlar.fis_no_sifirla(repo, "t")
    assert repo.read(schema.ISLEMLER) == once and dokum.siradaki_fis_no(repo) == "0001"
    with pytest.raises(IsKuraliHatasi, match="zaten"):
        ayarlar.fis_no_sifirla(repo, "t")
    s3 = sat()
    iptal.iptal_et(repo, "t", s2, "")                        # eski satışın silinmesi etkilemez
    s4 = sat()
    n = dokum.fis_numaralari(repo)
    assert [n[x] for x in (s1, s2, s3, s4, al)] == ["Eski-0001", "Eski-0002", "0001", "0002", "0001"]
    ayarlar.fis_no_sifirla(repo, "t")
    n = dokum.fis_numaralari(repo)
    assert [n[x] for x in (s1, s3)] == ["Eski-0001", "Eski2-0001"]
    s5 = sat()
    assert dokum.fis_numaralari(repo)[s5] == "0001"
    # Alış dizisi ayrı sıfırlanır; satış numaralarına dokunmaz
    assert dokum.siradaki_fis_no(repo, "ALIS") == "0002"
    ayarlar.fis_no_sifirla(repo, "t", "ALIS")
    n = dokum.fis_numaralari(repo)
    assert (n[al], n[s5], dokum.siradaki_fis_no(repo, "ALIS")) == ("Eski-0001", "0001", "0001")


def test_ayni_saniyedeki_islemler_kayit_sirasiyla(repo):
    """Kimliğin rastgele ekine göre değil, kayıt sırasına göre: bakiye doğru yürür."""
    from datetime import datetime

    from services import cari, dokum, tahsilat

    m = cari.cari_ekle(repo, "t", tip="MUSTERI", ad="Ali")
    an = datetime(2026, 12, 28, 10, 0, 0)
    for kimlik, tutar in (("THS-20261228-ZZZZ", 400), ("THS-20261228-AAAA", 900)):
        tahsilat.tahsilat(repo, "t", cari_id=m, tutar=tutar, odeme_hesabi="NAKIT", zaman=an,
                          islem_id=kimlik)
    assert [(i.islem_id[-4:], i.bakiye) for i in dokum.cari_dokumu(repo, m).islemler] == [
        ("ZZZZ", -400), ("AAAA", -1300)]
