"""Sade fişin PDF hâli (WhatsApp'tan paylaşmak için).

Fiş kuralları `dokum.fis_html` ile aynıdır: yalnızca ne alındı/satıldı, ne zaman ve
bedeli; işlem no, taksit, vade, bakiye ve iletişim bilgisi YAZILMAZ. Türkçe harfler için
DejaVu yazı tipi `assets/fonts/` altından gömülür. Streamlit'ten bağımsızdır.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from services.dokum import (
    _ASCII,
    FIS_NOTU,
    UYARI,
    Dokum,
    DokumIslemi,
    HesapHareketleri,
    guncel_bakiye_metni,
    durum_metni,
    fis_basligi,
    fis_dosya_adi,
    satir_aciklamasi,
)
from utils.para import tl
from utils.tarih import bugun, gosterim

FONT_DIZINI = Path(__file__).resolve().parent.parent / "assets" / "fonts"


def _yeni_pdf(boyut: tuple[float, float]):
    from fpdf import FPDF  # yalnızca PDF istenince yüklenir

    pdf = FPDF(format=boyut, unit="mm")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.set_margins(10, 10, 10)
    pdf.add_font("DejaVu", "", str(FONT_DIZINI / "DejaVuSans.ttf"))
    pdf.add_font("DejaVu", "B", str(FONT_DIZINI / "DejaVuSans-Bold.ttf"))
    return pdf


def fis_pdf(d: Dokum, i: DokumIslemi, *, firma: str = "BK Mobilya") -> bytes:
    """A5 boyutunda sade fiş PDF'i döner."""
    pdf = _yeni_pdf((148, 210))  # A5
    pdf.set_title(f"{fis_basligi(i)} - {d.cari_ad}")
    pdf.set_creator(firma)
    pdf.add_page()
    genislik = pdf.w - pdf.l_margin - pdf.r_margin

    # Başlık: firma + fiş türü solda, cari + tarih sağda
    y0 = pdf.get_y()
    pdf.set_font("DejaVu", "B", 15)
    pdf.cell(genislik / 2, 7, firma)
    pdf.set_font("DejaVu", "B", 10)
    pdf.cell(genislik / 2, 7, d.cari_ad, align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", "", 9)
    pdf.set_text_color(90, 90, 90)
    pdf.cell(genislik / 2, 5, fis_basligi(i))
    pdf.cell(genislik / 2, 5, f"Tarih: {gosterim(i.tarih)}", align="R",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.set_draw_color(200, 200, 200)
    pdf.line(pdf.l_margin, pdf.get_y() + 2, pdf.w - pdf.r_margin, pdf.get_y() + 2)
    pdf.set_y(max(pdf.get_y() + 5, y0 + 17))

    if i.iptal:
        pdf.set_font("DejaVu", "B", 10)
        pdf.set_text_color(200, 0, 0)
        pdf.cell(0, 6, "İPTAL EDİLDİ", new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)

    if i.urunler:
        with pdf.table(col_widths=(46, 12, 25, 25), text_align=("LEFT", "RIGHT", "RIGHT", "RIGHT"),
                       line_height=6, borders_layout="HORIZONTAL_LINES",
                       first_row_as_headings=True) as tablo:
            pdf.set_font("DejaVu", "", 9)
            baslik = tablo.row()
            for b in ("Ürün", "Adet", "Birim fiyat", "Tutar"):
                baslik.cell(b)
            for u in i.urunler:
                r = tablo.row()
                r.cell(u.urun)
                r.cell(str(u.adet))
                r.cell(tl(u.birim_fiyat))
                r.cell(tl(u.tutar))
        pdf.ln(2)
        if i.indirim:
            pdf.set_font("DejaVu", "", 10)
            pdf.cell(genislik * 0.6, 6, "İndirim")
            pdf.cell(genislik * 0.4, 6, f"−{tl(i.indirim)}", align="R",
                     new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", "B", 12)
    pdf.cell(genislik * 0.6, 8, "Toplam" if i.urunler else i.tip_ad)
    pdf.cell(genislik * 0.4, 8, tl(i.toplam), align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(6)
    pdf.set_font("DejaVu", "", 8)
    pdf.set_text_color(110, 110, 110)
    pdf.multi_cell(0, 4, FIS_NOTU, align="C")
    return bytes(pdf.output())


def fis_pdf_adi(d: Dokum, i: DokumIslemi) -> str:
    """ASCII dosya adı (fis-Ad-Soyad-2026-12-13.pdf)."""
    return fis_dosya_adi(d, i).removesuffix(".html") + ".pdf"


_VURGU = (139, 90, 43)       # uygulama temasıyla aynı kahve
_VURGU_ACIK = (244, 236, 226)
_ZEBRA = (250, 247, 243)


def ekstre_pdf(e: HesapHareketleri, baslangic: date | None = None, bitis: date | None = None,
               *, firma: str = "BK Mobilya") -> bytes:
    """Cari hesap ekstresinin PDF'i (A4): başlık, cari/dönem bilgisi, hareket tablosu
    (Tarih, İşlem, Açıklama, Satış / borç, Tahsilat, Kalan, Durum), toplam satırı ve sağ
    altta güncel bakiye. İşlem no ve iletişim bilgisi YAZILMAZ."""
    from fpdf.fonts import FontFace

    pdf = _yeni_pdf((210, 297))  # A4
    pdf.set_title(f"Hesap ekstresi - {e.cari_ad}")
    pdf.set_creator(firma)
    pdf.alias_nb_pages()
    pdf.add_page()
    genislik = pdf.w - pdf.l_margin - pdf.r_margin
    donem = (f"{gosterim(baslangic)} – {gosterim(bitis)}" if baslangic and bitis
             else "Tüm geçmiş")
    musteri = e.cari_tip == "MUSTERI"

    # Başlık
    pdf.set_font("DejaVu", "B", 18)
    pdf.cell(genislik / 2, 9, firma)
    pdf.set_font("DejaVu", "B", 13)
    pdf.set_text_color(*_VURGU)
    pdf.cell(genislik / 2, 9, "HESAP EKSTRESİ", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(*_VURGU)
    pdf.set_line_width(0.6)
    pdf.line(pdf.l_margin, pdf.get_y() + 1, pdf.l_margin + genislik, pdf.get_y() + 1)
    pdf.ln(4)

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
    pdf.multi_cell(0, 4, UYARI, align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 4, f"Sayfa {pdf.page_no()}/{{nb}}", align="C")
    return bytes(pdf.output())


def ekstre_pdf_adi(e: HesapHareketleri) -> str:
    """ASCII dosya adı (ekstre-Ad-Soyad-2026-12-13.pdf)."""
    ad = e.cari_ad.translate(_ASCII)
    guvenli = "-".join("".join(ch if ch.isascii() and ch.isalnum() else " " for ch in ad).split())
    return f"ekstre-{guvenli[:40].strip('-') or 'cari'}-{bugun().isoformat()}.pdf"


def stok_ekstre_pdf(e, baslangic: date | None = None, bitis: date | None = None,
                    *, firma: str = "BK Mobilya") -> bytes:
    """Ürün (stok) ekstresinin PDF'i (A4), cari ekstresiyle aynı düzen: başlık, ürün/dönem,
    tablo (Tarih, İşlem, Açıklama, Giren, Çıkan, Kalan), toplam satırı ve sağ altta
    güncel stok. `e`: stok.UrunEkstresi. İşlem no YAZILMAZ."""
    from fpdf.fonts import FontFace

    pdf = _yeni_pdf((210, 297))
    pdf.set_title(f"Stok ekstresi - {e.urun}")
    pdf.set_creator(firma)
    pdf.alias_nb_pages()
    pdf.add_page()
    genislik = pdf.w - pdf.l_margin - pdf.r_margin
    donem = (f"{gosterim(baslangic)} – {gosterim(bitis)}" if baslangic and bitis
             else "Tüm geçmiş")

    pdf.set_font("DejaVu", "B", 18)
    pdf.cell(genislik / 2, 9, firma)
    pdf.set_font("DejaVu", "B", 13)
    pdf.set_text_color(*_VURGU)
    pdf.cell(genislik / 2, 9, "STOK EKSTRESİ", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_draw_color(*_VURGU)
    pdf.set_line_width(0.6)
    pdf.line(pdf.l_margin, pdf.get_y() + 1, pdf.l_margin + genislik, pdf.get_y() + 1)
    pdf.ln(4)

    pdf.set_text_color(110, 110, 110)
    pdf.set_font("DejaVu", "", 8)
    pdf.cell(genislik / 2, 4.5, "Ürün")
    pdf.cell(genislik / 2, 4.5, "Dönem", align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.set_font("DejaVu", "B", 11)
    pdf.cell(genislik / 2, 6, e.urun)
    pdf.set_font("DejaVu", "", 10)
    pdf.cell(genislik / 2, 6, donem, align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(110, 110, 110)
    pdf.set_font("DejaVu", "", 8)
    pdf.cell(genislik / 2, 4.5, f"Alış fiyatı: {tl(e.alis_fiyat)}")
    pdf.cell(genislik / 2, 4.5, f"Düzenleme tarihi: {gosterim(bugun())}", align="R",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(5)

    if e.satirlar or e.donem_var:
        pdf.set_font("DejaVu", "", 8)
        pdf.set_draw_color(215, 205, 192)
        pdf.set_line_width(0.2)
        baslik_stili = FontFace(emphasis="BOLD", color=_VURGU, fill_color=_VURGU_ACIK)
        with pdf.table(col_widths=(20, 24, 82, 18, 18, 18), line_height=5.2,
                       text_align=("LEFT", "LEFT", "LEFT", "RIGHT", "RIGHT", "RIGHT"),
                       borders_layout="HORIZONTAL_LINES", headings_style=baslik_stili,
                       cell_fill_color=_ZEBRA, cell_fill_mode="ROWS", padding=1.4,
                       first_row_as_headings=True) as tablo:
            r = tablo.row()
            for b in ("Tarih", "İşlem", "Açıklama", "Giren", "Çıkan", "Kalan"):
                r.cell(b)
            if e.donem_var:
                r = tablo.row()
                for x in (gosterim(baslangic) if baslangic else "", "Devreden",
                          "Dönem başındaki stok", "", "", str(e.devir)):
                    r.cell(x)
            for s in e.satirlar:
                r = tablo.row()
                for x in (gosterim(s.tarih), s.islem, s.aciklama,
                          str(s.giren) if s.giren else "", str(s.cikan) if s.cikan else "",
                          str(s.kalan)):
                    r.cell(x)
            r = tablo.row(style=FontFace(emphasis="BOLD", fill_color=_VURGU_ACIK))
            r.cell("Toplam", colspan=3)
            r.cell(str(e.toplam_giren))
            r.cell(str(e.toplam_cikan))
            r.cell("")
    else:
        pdf.set_font("DejaVu", "", 10)
        pdf.cell(0, 6, "Bu dönemde hareket yok.", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(5)
    kutu_g = 88
    pdf.set_x(pdf.l_margin + genislik - kutu_g)
    pdf.set_fill_color(*_VURGU_ACIK)
    pdf.set_draw_color(*_VURGU)
    pdf.set_line_width(0.4)
    pdf.set_font("DejaVu", "", 8)
    pdf.set_text_color(110, 110, 110)
    etiket = "Dönem sonu stok" if e.donem_var else "Güncel stok"
    pdf.cell(kutu_g, 6, f"  {etiket}", border="LTR", fill=True, new_x="LEFT", new_y="NEXT")
    pdf.set_x(pdf.l_margin + genislik - kutu_g)
    pdf.set_font("DejaVu", "B", 13)
    pdf.set_text_color(*_VURGU)
    pdf.cell(kutu_g, 9, f"{e.kalan} adet · {tl(e.deger)}  ", border="LBR", fill=True,
             align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)

    pdf.ln(8)
    pdf.set_font("DejaVu", "", 7.5)
    pdf.set_text_color(120, 120, 120)
    pdf.cell(0, 4, f"Sayfa {pdf.page_no()}/{{nb}}", align="C")
    return bytes(pdf.output())


def stok_ekstre_pdf_adi(e) -> str:
    """ASCII dosya adı (stok-ekstresi-Koltuk-2026-12-13.pdf)."""
    ad = e.urun.translate(_ASCII)
    guvenli = "-".join("".join(ch if ch.isascii() and ch.isalnum() else " " for ch in ad).split())
    return f"stok-ekstresi-{guvenli[:40].strip('-') or 'urun'}-{bugun().isoformat()}.pdf"
