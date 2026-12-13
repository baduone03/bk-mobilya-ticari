"""Sade fişin PDF hâli (WhatsApp'tan paylaşmak için).

Fiş kuralları `dokum.fis_html` ile aynıdır: yalnızca ne alındı/satıldı, ne zaman ve
bedeli; işlem no, taksit, vade, bakiye ve iletişim bilgisi YAZILMAZ. Türkçe harfler için
DejaVu yazı tipi `assets/fonts/` altından gömülür. Streamlit'ten bağımsızdır.
"""
from __future__ import annotations

from pathlib import Path

from services.dokum import FIS_NOTU, Dokum, DokumIslemi, fis_basligi, fis_dosya_adi
from utils.para import tl
from utils.tarih import gosterim

FONT_DIZINI = Path(__file__).resolve().parent.parent / "assets" / "fonts"


def fis_pdf(d: Dokum, i: DokumIslemi, *, firma: str = "BK Mobilya") -> bytes:
    """A5 boyutunda sade fiş PDF'i döner."""
    from fpdf import FPDF  # yalnızca PDF istenince yüklenir

    pdf = FPDF(format=(148, 210), unit="mm")  # A5
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.set_margins(10, 10, 10)
    pdf.add_font("DejaVu", "", str(FONT_DIZINI / "DejaVuSans.ttf"))
    pdf.add_font("DejaVu", "B", str(FONT_DIZINI / "DejaVuSans-Bold.ttf"))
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
