"""Sade fişin PDF hâli (WhatsApp'tan paylaşmak için).

Fiş: ne alındı/satıldı, ne zaman, bedeli ve (kullanıcı isteğiyle) işlemden önceki/sonraki
cari bakiye, satışta ödeme vadesi; işlem no, taksit ve iletişim bilgisi YAZILMAZ. Türkçe harfler için
DejaVu yazı tipi `assets/fonts/` altından gömülür. Streamlit'ten bağımsızdır.
"""
from __future__ import annotations

import functools
import hashlib
import threading
from collections import OrderedDict
from datetime import date, timedelta
from decimal import Decimal
from html import escape
from pathlib import Path

from core import schema
from services.dokum import (
    _ASCII,
    FIS_BASLIKLARI,
    Dokum,
    DokumIslemi,
    HesapHareketleri,
    guncel_bakiye_metni,
    durum_metni,
    IADE_TIPLERI,
    UrunSatiri,
    fis_basligi,
    fis_dosya_adi,
    satir_aciklamasi,
)
from utils.marka import FIRMA, FIRMA_RENKLI, MADALYON, marka_html
from utils.para import tl
from utils.tarih import bugun, gosterim, tarih_coz

FONT_DIZINI = Path(__file__).resolve().parent.parent / "assets" / "fonts"


_HAZIR: OrderedDict[str, bytes] = OrderedDict()
_HAZIR_KILIDI = threading.Lock()


def _hazirsa_ver(uret):
    """Aynı içerik için PDF yeniden üretilmez (üretimi yavaştır, ekran her dokunuşta yeniden
    çizilir). Anahtar içeriğin tamamı ve gündür: bir rakam değişse yeni PDF üretilir.
    Yalnızca bellekte, en son 32 PDF tutulur."""
    @functools.wraps(uret)
    def sarmal(*args, **kw) -> bytes:
        icerik = repr((uret.__name__, bugun(), args, sorted(kw.items())))
        anahtar = hashlib.sha256(icerik.encode("utf-8")).hexdigest()
        with _HAZIR_KILIDI:
            if anahtar in _HAZIR:
                _HAZIR.move_to_end(anahtar)
                return _HAZIR[anahtar]
        pdf = uret(*args, **kw)
        with _HAZIR_KILIDI:
            _HAZIR[anahtar] = pdf
            while len(_HAZIR) > 32:
                _HAZIR.popitem(last=False)
        return pdf
    return sarmal


def _yeni_pdf(boyut: tuple[float, float]):
    from fpdf import FPDF  # yalnızca PDF istenince yüklenir

    pdf = FPDF(format=boyut, unit="mm")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.set_margins(10, 10, 10)
    pdf.add_font("DejaVu", "", str(FONT_DIZINI / "DejaVuSans.ttf"))
    pdf.add_font("DejaVu", "B", str(FONT_DIZINI / "DejaVuSans-Bold.ttf"))
    return pdf


def _belge_basligi(pdf, baslik: str, *, logo: float, punto: float, baslik_punto: float) -> None:
    """Solda madalyon ve renkli işletme adı (B&K bakır, Home yeşil), sağda belge türü,
    altında kalın çizgi."""
    x, y = pdf.l_margin, pdf.get_y() - 2
    pdf.image(str(MADALYON), x=x, y=y, w=logo, h=logo)
    pdf.set_xy(x + logo + 3, y)
    pdf.set_font("DejaVu", "B", punto)
    pdf.c_margin, eski = 0, pdf.c_margin
    for parca, renk in FIRMA_RENKLI:
        pdf.set_text_color(*renk)
        pdf.cell(pdf.get_string_width(parca), logo, parca)
    pdf.c_margin = eski
    pdf.set_font("DejaVu", "B", baslik_punto)
    pdf.set_text_color(*_VURGU)
    pdf.cell(0, logo, baslik, align="R")
    pdf.set_draw_color(*_VURGU)
    pdf.set_line_width(0.6)
    alt = y + logo + 2
    pdf.line(x, alt, pdf.w - pdf.r_margin, alt)
    pdf.set_xy(x, alt + 3)


def _buyuk(metin: str) -> str:
    """Türkçe büyük harf (i → İ, ı → I)."""
    return metin.replace("i", "İ").replace("ı", "I").upper()


def _ayrilma(kelime: str) -> str:
    """Ayrılma eki: Satış → Satıştan, Tahsilat → Tahsilattan, Ödeme → Ödemeden."""
    son_unlu = next((h for h in reversed(kelime.lower()) if h in "aeıioöuü"), "a")
    unlu = "a" if son_unlu in "aıou" else "e"
    sert = kelime[-1].lower() in "fstkçşhp"
    return f"{kelime}{'t' if sert else 'd'}{unlu}n"


def _bakiye_etiketi(bakiye, musteri: bool) -> tuple[str, str]:
    """Bakiyeyi günlük dille: müşteride borcu/alacağı, tedarikçide borcumuz/alacağımız."""
    if musteri:
        return ("alacağı", tl(-bakiye)) if bakiye < 0 else ("borcu", tl(bakiye))
    return ("alacağımız", tl(bakiye)) if bakiye > 0 else ("borcumuz", tl(-bakiye))


DIKKAT = "Lütfen dikkatle okuyunuz."   # ödeme kutusunun üstünde kırmızı
_KIRMIZI = (200, 0, 0)


ODEME_METNI = ("Ödeme koşulları yukarıda belirtildiği gibidir. Ürünleri teslim aldığınızda bu "
               "koşulları kabul etmiş sayılırsınız. Anlayışınız için teşekkür eder, hayırlı "
               "işler dileriz.")


def odeme_kutusu(tarih, vade_gun: int, odeme_sekli: str) -> tuple[str, str, str, str]:
    """Satış fişindeki ödeme kutusu: (başlık, değer, son ödeme tarihi, açıklama).

    ("Ödeme vadesi / Ödeme şekli", "7 gün / Nakit", "03.01.2027", …); vade ya da şekil
    yoksa yalnızca olan yazar."""
    basliklar, degerler, son = [], [], ""
    if vade_gun:
        basliklar.append("Ödeme vadesi")
        degerler.append(f"{vade_gun} gün")
        son = gosterim(tarih_coz(tarih) + timedelta(days=vade_gun))
    if odeme_sekli:
        basliklar.append("Ödeme şekli")
        degerler.append(odeme_sekli)
    return " / ".join(basliklar), " / ".join(degerler), son, ODEME_METNI


@_hazirsa_ver
def fis_pdf(d: Dokum, i: DokumIslemi) -> bytes:
    """A5 fiş PDF'i: başlık (firma / fiş türü), cari ve tarih, kahve başlıklı ürün tablosu,
    toplam ve "Önceki borcu → Bu satış → Satıştan sonra borcu" hesap durumu kutusu.
    Vadesi kayıtlı satışta altta ödeme vadesi ve son ödeme tarihi yazar.
    İşlem no, taksit ve iletişim bilgisi YAZILMAZ."""
    from fpdf.fonts import FontFace

    pdf = _yeni_pdf((148, 210))  # A5
    pdf.set_title(f"{fis_basligi(i)} - {d.cari_ad}")
    pdf.set_creator(FIRMA)
    pdf.add_page()
    genislik = pdf.w - pdf.l_margin - pdf.r_margin
    musteri = d.cari_tip != "TEDARIKCI"

    # Başlık: solda logo + işletme adı, sağda kahve renkte fiş türü, altında kalın çizgi
    _belge_basligi(pdf, _buyuk(fis_basligi(i)), logo=15, punto=16, baslik_punto=11)

    # Cari ve tarih (başlıksız: "Müşteri" / "Tarih" yazıları kullanıcı isteğiyle yok)
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("DejaVu", "B", 11)
    pdf.cell(genislik * 0.65, 6, d.cari_ad)
    pdf.set_font("DejaVu", "", 10)
    pdf.cell(genislik * 0.35, 6, gosterim(i.tarih), align="R", new_x="LMARGIN", new_y="NEXT")
    if i.fis_no:
        pdf.set_font("DejaVu", "B", 9)
        pdf.set_text_color(*_VURGU)
        pdf.cell(genislik, 5, f"Fiş No: {i.fis_no}", align="R", new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)
    pdf.ln(4)

    if i.iptal:
        pdf.set_font("DejaVu", "B", 10)
        pdf.set_text_color(200, 0, 0)
        pdf.cell(0, 6, "İPTAL EDİLDİ", new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)

    if i.urunler:
        pdf.set_font("DejaVu", "", 8.5)
        pdf.set_draw_color(215, 205, 192)
        pdf.set_line_width(0.2)
        baslik_stili = FontFace(emphasis="BOLD", color=_VURGU, fill_color=_VURGU_ACIK)
        with pdf.table(col_widths=(52, 12, 24, 24),
                       text_align=("LEFT", "RIGHT", "RIGHT", "RIGHT"), line_height=5.4,
                       borders_layout="HORIZONTAL_LINES", headings_style=baslik_stili,
                       cell_fill_color=_ZEBRA, cell_fill_mode="ROWS", padding=1.5,
                       first_row_as_headings=True) as tablo:
            r = tablo.row()
            for b in ("Ürün", "Adet", "Birim fiyat", "Tutar"):
                r.cell(b)
            for u in i.urunler:
                r = tablo.row()
                r.cell(u.urun)
                r.cell(str(u.adet))
                r.cell(tl(u.birim_fiyat))
                r.cell(tl(u.tutar))
        pdf.ln(2)
        if i.indirim:
            pdf.set_font("DejaVu", "", 9.5)
            pdf.cell(genislik * 0.6, 6, "Ara toplam")
            pdf.cell(genislik * 0.4, 6, tl(i.ara_toplam), align="R", new_x="LMARGIN", new_y="NEXT")
            pdf.cell(genislik * 0.6, 6, "İndirim")
            pdf.cell(genislik * 0.4, 6, f"−{tl(i.indirim)}", align="R",
                     new_x="LMARGIN", new_y="NEXT")
    # Toplam: kahve zeminli şerit
    pdf.set_fill_color(*_VURGU_ACIK)
    pdf.set_font("DejaVu", "B", 12)
    pdf.set_text_color(*_VURGU)
    pdf.cell(genislik * 0.6, 9, "  Toplam" if i.urunler else f"  {i.fis_adi or i.tip_ad}", fill=True)
    pdf.cell(genislik * 0.4, 9, f"{tl(i.toplam)}  ", align="R", fill=True,
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)

    if i.aktarim:   # cariye aktarılan tahsilat: Kime / virman, Ödeme şekli
        pdf.ln(1)
        pdf.set_draw_color(215, 205, 192)
        pdf.set_line_width(0.2)
        for etiket, deger in i.aktarim:
            pdf.set_font("DejaVu", "", 10)
            pdf.cell(genislik * 0.3, 7, f"  {etiket}")
            pdf.set_font("DejaVu", "B", 10)
            pdf.multi_cell(genislik * 0.7 - 2, 7, deger, align="R", new_x="LMARGIN", new_y="NEXT")
            pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + genislik, pdf.get_y())

    # Hesap durumu: bu işlemden önce → bu işlem → sonra (iptal edilmişse yazılmaz)
    if not i.iptal and (i.borc or i.alacak):
        sonra = i.bakiye
        once = sonra - (i.borc - i.alacak)
        ne1, t1 = _bakiye_etiketi(once, musteri)
        ne2, t2 = _bakiye_etiketi(sonra, musteri)
        islem_ad = i.tip_ad.lower()
        pdf.ln(4)
        pdf.set_font("DejaVu", "", 10)
        pdf.set_draw_color(215, 205, 192)
        pdf.set_line_width(0.2)
        for etiket, deger in ((f"Bu {islem_ad}", tl(i.toplam)), (f"Önceki {ne1}", t1)):
            pdf.cell(genislik * 0.6, 7, f"  {etiket}", border="B")
            pdf.cell(genislik * 0.4, 7, f"{deger}  ", align="R", border="B",
                     new_x="LMARGIN", new_y="NEXT")
        # İşlemden sonraki bakiye: Toplam gibi belirgin, koyu zemin üzerinde beyaz yazı
        pdf.ln(2)
        pdf.set_fill_color(*_KOYU)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("DejaVu", "B", 12)
        pdf.cell(genislik * 0.6, 9, f"  {'İadeden' if i.tip in IADE_TIPLERI else _ayrilma(i.tip_ad)} sonra {ne2}", fill=True)
        pdf.cell(genislik * 0.4, 9, f"{t2}  ", align="R", fill=True,
                 new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)

        if (i.vade_gun or i.fis_odeme_sekli) and sonra > 0:
            # Ödeme kutusu: ince çerçeveli; solda vade / ödeme şekli, sağda son ödeme tarihi,
            # altında açıklama. Kutu sayfaya sığmazsa tümü yeni sayfaya geçer.
            pdf.ln(4)
            if pdf.will_page_break(38):
                pdf.add_page()
            pdf.set_font("DejaVu", "B", 9.5)
            pdf.set_text_color(*_KIRMIZI)
            pdf.cell(genislik, 6, f"  {DIKKAT}", new_x="LMARGIN", new_y="NEXT")
            ust = pdf.get_y()
            k_baslik, k_deger, k_son, k_metin = odeme_kutusu(i.tarih, i.vade_gun,
                                                             i.fis_odeme_sekli)
            pdf.ln(1.5)
            for punto, kalin, renk, sol, sag in (
                    (8, "", _VURGU, k_baslik, "Son ödeme tarihi" if k_son else ""),
                    (9.5, "B", (0, 0, 0), k_deger, k_son)):
                pdf.set_font("DejaVu", kalin, punto)
                pdf.set_text_color(*renk)
                pdf.cell(genislik * 0.65, 5, f"  {sol}")
                pdf.cell(genislik * 0.35, 5, f"{sag}  ", align="R", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1.5)
            pdf.set_font("DejaVu", "", 8)
            pdf.set_text_color(70, 70, 70)
            pdf.set_x(pdf.l_margin + 2)
            pdf.multi_cell(genislik - 4, 4.4, k_metin, align="L",
                           new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1.5)
            pdf.set_draw_color(*_VURGU)
            pdf.rect(pdf.l_margin, ust, genislik, pdf.get_y() - ust)
    return bytes(pdf.output())


def onizleme_html(cari_ad: str, urunler: list[UrunSatiri], onceki, tarih, *,
                  tip: str = "SATIS", pesin: bool = False, fis_no: str = "",
                  vade_gun: int = 0, odeme_sekli: str = "", tutar=None,
                  aktarim: list[tuple[str, str]] = (), serit_adi: str = "") -> str:
    """Kaydedilmemiş satış / alış / iade / tahsilatın fiş önizlemesi: PDF fişiyle aynı düzen ve aynı
    bilgiler. Hiçbir kayıt yazmaz; `onceki` carinin şu anki bakiyesidir. Peşin alışta
    hesap değişmediği için PDF'teki gibi hesap durumu yazılmaz. Tahsilatta ürün yoktur,
    `tutar` verilir; cariye aktarılıyorsa `aktarim` (dokum.aktarim_bilgisi) de yazar.
    `serit_adi`: tutar şeridindeki ad ("Tahsilat / QNBpay", dokum.tahsilat_adi)."""
    musteri = tip in ("SATIS", "SATIS_IADE", "TAHSILAT")
    borc_yazar = tip in ("SATIS", "ALIS_IADE")   # cari borç; diğerleri cari alacak
    ad = schema.ISLEM_TIP_ADLARI[tip]
    toplam = sum((u.tutar for u in urunler), Decimal(0)) if tutar is None else Decimal(tutar)
    ne1, t1 = _bakiye_etiketi(onceki, musteri)
    sonra = onceki + (toplam if borc_yazar else -toplam)
    ne2, t2 = _bakiye_etiketi(sonra, musteri)
    k_baslik, k_deger, k_son, k_metin = odeme_kutusu(tarih, vade_gun, odeme_sekli)
    vurgu, acik, zebra, koyu = ("rgb(%d,%d,%d)" % r
                                for r in (_VURGU, _VURGU_ACIK, _ZEBRA, _KOYU))
    sag = "text-align:right;white-space:nowrap;"
    hucre = "padding:.45rem .3rem;border:0;border-bottom:1px solid #d7cdc0;"

    def serit(etiket: str, deger: str, stil: str) -> str:
        return (f"<div style='display:flex;justify-content:space-between;gap:.5rem;"
                f"padding:.5rem .6rem;{stil}'><span>{escape(etiket)}</span>"
                f"<span style='white-space:nowrap'>{deger}</span></div>")

    satirlar = "".join(
        f"<tr style='background:{zebra if n % 2 else '#fff'}'>"
        f"<td style='{hucre}overflow-wrap:anywhere'>{escape(u.urun)}</td>"
        f"<td style='{hucre}{sag}'>{u.adet}</td>"
        f"<td style='{hucre}{sag}'>{tl(u.birim_fiyat)}</td>"
        f"<td style='{hucre}{sag}'>{tl(u.tutar)}</td></tr>" for n, u in enumerate(urunler))
    basliklar = "".join(
        f"<th style='{hucre}color:{vurgu};{'text-align:left' if n == 0 else sag}'>{b}</th>"
        for n, b in enumerate(("Ürün", "Adet", "Birim fiyat", "Tutar")))
    alt = "border-bottom:1px solid #d7cdc0;"
    return (
        "<div style='background:#fff;color:#000;font-size:.85rem;line-height:1.35;"
        "max-width:560px;margin:0 auto'>"
        f"<div style='display:flex;justify-content:space-between;align-items:center;"
        f"border-bottom:2px solid {vurgu};padding-bottom:.4rem'>"
        + marka_html() +
        f"<b style='color:{vurgu}'>{_buyuk(FIS_BASLIKLARI.get(tip, ad))}</b></div>"
        "<div style='display:flex;justify-content:space-between;gap:.5rem;margin:.6rem 0'>"
        f"<div><b style='overflow-wrap:anywhere'>{escape(cari_ad)}</b></div>"
        f"<div style='text-align:right;white-space:nowrap'>{gosterim(tarih)}"
        + (f"<div style='color:{vurgu};font-weight:700;font-size:.8rem'>Fiş No: {escape(fis_no)}"
           "</div>" if fis_no else "") + "</div></div>"
        + ("<table style='width:100%;border-collapse:collapse;font-size:.8rem;"
           f"margin:0 0 .5rem 0'><tr style='background:{acik}'>{basliklar}</tr>{satirlar}</table>"
           if urunler else "")
        + serit("Toplam" if urunler else serit_adi or ad, tl(toplam),
                f"background:{acik};color:{vurgu};font-weight:700;font-size:1rem;"
                "margin-bottom:.5rem;")
        + "".join(f"<div style='display:flex;justify-content:space-between;gap:.8rem;"
                  f"padding:.5rem .6rem;{alt}'><span style='white-space:nowrap'>{escape(k)}</span>"
                  f"<b style='text-align:right;overflow-wrap:anywhere'>{escape(d)}</b></div>"
                  for k, d in aktarim)
        + ("" if pesin else
           serit(f"Bu {ad.lower()}", tl(toplam), alt)
           + serit(f"Önceki {ne1}", t1, alt)
           + serit(f"{'İadeden' if tip in IADE_TIPLERI else _ayrilma(ad)} sonra {ne2}", t2,
                   f"background:{koyu};color:#fff;font-weight:700;font-size:1rem;"
                   "margin-top:.5rem;"))
        + ("<div style='color:rgb(%d,%d,%d);font-weight:700;" % _KIRMIZI
           + f"margin:.7rem 0 .3rem;padding:0 .6rem'>{DIKKAT}</div>"
           f"<div style='border:1px solid {vurgu};border-radius:4px;"
           "padding:.45rem .6rem'>"
           "<div style='display:flex;justify-content:space-between;gap:.6rem'>"
           f"<div><div style='color:{vurgu};font-size:.75rem'>{k_baslik}</div>"
           f"<b>{escape(k_deger)}</b></div>"
           + (f"<div style='text-align:right;white-space:nowrap'><div style='color:{vurgu};"
              f"font-size:.75rem'>Son ödeme tarihi</div><b>{k_son}</b></div>" if k_son else "")
           + "</div>"
           f"<div style='color:#464646;font-size:.75rem;margin-top:.4rem'>"
           f"{escape(k_metin)}</div></div>"
           if (vade_gun or odeme_sekli) and tip == "SATIS" and sonra > 0 else "")
        + "</div>")


def fis_pdf_adi(d: Dokum, i: DokumIslemi) -> str:
    """ASCII dosya adı (satis-fis-Ad-Soyad-2026-12-13.pdf)."""
    return fis_dosya_adi(d, i).removesuffix(".html") + ".pdf"


_VURGU = (139, 90, 43)       # uygulama temasıyla aynı kahve
_VURGU_ACIK = (244, 236, 226)
_ZEBRA = (250, 247, 243)
_KOYU = (92, 58, 28)          # koyu kahve: işlemden sonraki bakiye şeridi


@_hazirsa_ver
def ekstre_pdf(e: HesapHareketleri, baslangic: date | None = None, bitis: date | None = None) -> bytes:
    """Cari hesap ekstresinin PDF'i (A4): başlık, cari/dönem bilgisi, hareket tablosu
    (Tarih, İşlem, Açıklama, Satış / borç, Tahsilat, Kalan, Durum), toplam satırı ve sağ
    altta güncel bakiye. İşlem no ve iletişim bilgisi YAZILMAZ."""
    from fpdf.fonts import FontFace

    pdf = _yeni_pdf((210, 297))  # A4
    pdf.set_title(f"Hesap ekstresi - {e.cari_ad}")
    pdf.set_creator(FIRMA)
    pdf.alias_nb_pages()
    pdf.add_page()
    genislik = pdf.w - pdf.l_margin - pdf.r_margin
    donem = (f"{gosterim(baslangic)} – {gosterim(bitis)}" if baslangic and bitis
             else "Tüm geçmiş")
    musteri = e.cari_tip == "MUSTERI"

    # Başlık
    _belge_basligi(pdf, "HESAP EKSTRESİ", logo=18, punto=19, baslik_punto=13)

    # Cari ve dönem bilgisi
    pdf.set_text_color(110, 110, 110)
    pdf.set_font("DejaVu", "", 8)
    pdf.cell(genislik / 2, 4.5, "Cari")
    pdf.cell(genislik / 2, 4.5, "Dönem", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("DejaVu", "B", 11)
    pdf.cell(genislik / 2, 6, e.cari_ad)
    pdf.set_font("DejaVu", "", 10)
    pdf.cell(genislik / 2, 6, donem, align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(110, 110, 110)
    pdf.set_font("DejaVu", "", 8)
    pdf.cell(genislik / 2, 4.5, "Müşteri" if musteri else "Tedarikçi")
    pdf.cell(genislik / 2, 4.5, f"Düzenleme tarihi: {gosterim(bugun())}", align="R",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(5)

    if e.satirlar or e.donem_var:
        pdf.set_font("DejaVu", "", 8)
        pdf.set_draw_color(215, 205, 192)
        pdf.set_line_width(0.2)
        baslik_stili = FontFace(emphasis="BOLD", color=_VURGU, fill_color=_VURGU_ACIK)
        with pdf.table(col_widths=(19, 19, 55, 25, 25, 25, 22), line_height=5.2,
                       text_align=("LEFT", "LEFT", "LEFT", "RIGHT", "RIGHT", "RIGHT", "LEFT"),
                       borders_layout="HORIZONTAL_LINES", headings_style=baslik_stili,
                       cell_fill_color=_ZEBRA, cell_fill_mode="ROWS", padding=1.4,
                       first_row_as_headings=True) as tablo:
            r = tablo.row()
            for b in ("Tarih", "İşlem", "Açıklama", e.sol_baslik, e.sag_baslik, "Kalan",
                      "Durum"):
                r.cell(b)
            if e.donem_var:
                r = tablo.row()
                r.cell(gosterim(baslangic) if baslangic else "")
                r.cell("Devreden")
                r.cell("Dönem başı bakiyesi")
                r.cell("")
                r.cell("")
                r.cell(tl(abs(e.devir)))
                r.cell(durum_metni(e.devir))
            for s in e.satirlar:
                gri = FontFace(color=(150, 150, 150)) if s.iptal else None
                r = tablo.row(style=gri)
                r.cell(gosterim(s.tarih))
                r.cell(s.islem.replace("❌ İptal edildi · ", ""))
                r.cell(satir_aciklamasi(s).replace("❌ ", ""))
                r.cell(tl(s.sol) if s.sol else "")
                r.cell(tl(s.sag) if s.sag else "")
                r.cell("" if s.iptal else tl(abs(s.kalan)))
                r.cell("İptal edildi" if s.iptal else durum_metni(s.kalan))
            r = tablo.row(style=FontFace(emphasis="BOLD", fill_color=_VURGU_ACIK))
            r.cell("Toplam", colspan=3)
            r.cell(tl(e.toplam_sol))
            r.cell(tl(e.toplam_sag))
            r.cell("")
            r.cell("")
    else:
        pdf.set_font("DejaVu", "", 10)
        pdf.cell(0, 6, "Bu dönemde hareket yok.", new_x="LMARGIN", new_y="NEXT")

    # Sağ altta güncel bakiye
    pdf.ln(5)
    kutu_g = 88
    pdf.set_x(pdf.l_margin + genislik - kutu_g)
    pdf.set_fill_color(*_VURGU_ACIK)
    pdf.set_draw_color(*_VURGU)
    pdf.set_line_width(0.4)
    pdf.set_font("DejaVu", "", 8)
    pdf.set_text_color(110, 110, 110)
    etiket = "Dönem sonu bakiyesi" if e.donem_var else "Güncel bakiye"
    pdf.cell(kutu_g, 6, f"  {etiket}", border="LTR", fill=True, new_x="LEFT", new_y="NEXT")
    pdf.set_x(pdf.l_margin + genislik - kutu_g)
    pdf.set_font("DejaVu", "B", 13)
    pdf.set_text_color(*_VURGU)
    pdf.cell(kutu_g, 9, f"{guncel_bakiye_metni(e.kalan)}  ", border="LBR", fill=True, align="R",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)

    pdf.ln(8)
    pdf.set_font("DejaVu", "", 7.5)
    pdf.set_text_color(120, 120, 120)
    pdf.cell(0, 4, f"Sayfa {pdf.page_no()}/{{nb}}", align="C")
    return bytes(pdf.output())


def ekstre_pdf_adi(e: HesapHareketleri) -> str:
    """ASCII dosya adı (ekstre-Ad-Soyad-2026-12-13.pdf)."""
    ad = e.cari_ad.translate(_ASCII)
    guvenli = "-".join("".join(ch if ch.isascii() and ch.isalnum() else " " for ch in ad).split())
    return f"ekstre-{guvenli[:40].strip('-') or 'cari'}-{bugun().isoformat()}.pdf"

