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
    fis_basligi,
    fis_dosya_adi,
    kalan_metni,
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


def ekstre_pdf(e: HesapHareketleri, baslangic: date | None = None, bitis: date | None = None,
               *, firma: str = "BK Mobilya") -> bytes:
    """Günlük dille cari hesap ekstresinin PDF'i (A4).

    Ekrandaki ekstreyle aynı satırlar; işlem no ve iletişim bilgisi YAZILMAZ."""
    pdf = _yeni_pdf((210, 297))  # A4
    pdf.set_title(f"Hesap ekstresi - {e.cari_ad}")
    pdf.set_creator(firma)
    pdf.add_page()
    genislik = pdf.w - pdf.l_margin - pdf.r_margin
    donem = (f"{gosterim(baslangic)} – {gosterim(bitis)}" if baslangic and bitis
             else "Tüm geçmiş")

    pdf.set_font("DejaVu", "B", 15)
    pdf.cell(genislik / 2, 7, firma)
    pdf.set_font("DejaVu", "B", 11)
    pdf.cell(genislik / 2, 7, e.cari_ad, align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("DejaVu", "", 9)
    pdf.set_text_color(90, 90, 90)
    pdf.cell(genislik / 2, 5, "Hesap ekstresi")
    pdf.cell(genislik / 2, 5, donem, align="R", new_x="LMARGIN", new_y="NEXT")
    pdf.set_text_color(0, 0, 0)
    pdf.ln(3)

    # Özet: iki toplam ve kalan
    pdf.set_font("DejaVu", "", 10)
    pdf.cell(genislik / 2, 6, f"{e.sol_baslik}: {tl(e.toplam_sol)}")
    pdf.cell(genislik / 2, 6, f"{e.sag_baslik}: {tl(e.toplam_sag)}", align="R",
             new_x="LMARGIN", new_y="NEXT")
    if e.donem_var:
        pdf.set_text_color(90, 90, 90)
        pdf.cell(0, 6, f"Dönem başında: {kalan_metni(e.devir)}", new_x="LMARGIN", new_y="NEXT")
        pdf.set_text_color(0, 0, 0)
    pdf.set_font("DejaVu", "B", 12)
    pdf.cell(0, 8, f"Kalan: {kalan_metni(e.kalan)}", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    if e.satirlar:
        pdf.set_font("DejaVu", "", 8)
        with pdf.table(col_widths=(22, 22, 50, 24, 24, 30, 18), line_height=5,
                       text_align=("LEFT", "LEFT", "LEFT", "RIGHT", "RIGHT", "RIGHT", "LEFT"),
                       borders_layout="HORIZONTAL_LINES", first_row_as_headings=True) as tablo:
            r = tablo.row()
            for b in ("Tarih", "İşlem", "Ne", e.sol_baslik, e.sag_baslik, "Kalan", "Nasıl"):
                r.cell(b)
            for s in e.satirlar:
                r = tablo.row()
                r.cell(gosterim(s.tarih))
                r.cell(s.islem.replace("❌ ", ""))
                r.cell(s.icerik)
                r.cell(tl(s.sol) if s.sol else "")
                r.cell(tl(s.sag) if s.sag else "")
                r.cell("" if s.iptal else kalan_metni(s.kalan))
                r.cell(s.nasil)
    else:
        pdf.set_font("DejaVu", "", 10)
        pdf.cell(0, 6, "Bu dönemde hareket yok.", new_x="LMARGIN", new_y="NEXT")

    pdf.ln(6)
    pdf.set_font("DejaVu", "", 8)
    pdf.set_text_color(110, 110, 110)
    pdf.multi_cell(0, 4, UYARI, align="C")
    return bytes(pdf.output())


def ekstre_pdf_adi(e: HesapHareketleri) -> str:
    """ASCII dosya adı (ekstre-Ad-Soyad-2026-12-13.pdf)."""
    ad = e.cari_ad.translate(_ASCII)
    guvenli = "-".join("".join(ch if ch.isascii() and ch.isalnum() else " " for ch in ad).split())
    return f"ekstre-{guvenli[:40].strip('-') or 'cari'}-{bugun().isoformat()}.pdf"
