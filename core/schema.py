"""Sekme adları ve kolon listeleri — TEK KAYNAK.

Başka hiçbir dosyada kolon adı listesi tekrar yazılmaz; buradan okunur.
Her sekmenin ilk kolonu (log hariç) kaydın kimliğidir.
"""
from __future__ import annotations

URUNLER = "urunler"
VARYANTLAR = "varyantlar"
CARILER = "cariler"
ISLEMLER = "islemler"
ISLEM_SATIRLARI = "islem_satirlari"
STOK_HAREKETLERI = "stok_hareketleri"
KASA_HAREKETLERI = "kasa_hareketleri"
CARI_HAREKETLERI = "cari_hareketleri"
TAKSITLER = "taksitler"
TESLIMATLAR = "teslimatlar"
TAHSILAT_DAGITIMLARI = "tahsilat_dagitimlari"
AYARLAR = "ayarlar"
KREDI_KARTLARI = "kredi_kartlari"
KART_HAREKETLERI = "kart_hareketleri"
BANKALAR = "bankalar"
SIPARISLER = "siparisler"
SIPARIS_SATIRLARI = "siparis_satirlari"
SIPARIS_TESLIMLERI = "siparis_teslimleri"
URUN_PARCALARI = "urun_parcalari"
LOG = "log"

SEKMELER: dict[str, list[str]] = {
    URUNLER: ["urun_id", "ad", "kategori", "aciklama", "aktif", "olusturma"],
    VARYANTLAR: [
        "varyant_id", "urun_id", "renk", "ebat",
        "alis_fiyat", "satis_fiyat", "kritik_seviye", "aktif",
    ],
    # aktif: boş/1 = aktif, -1 = silindi (kolon sonradan eklendi; eski satırlarda boş)
    CARILER: ["cari_id", "tip", "ad", "telefon", "adres", "notlar", "olusturma", "aktif"],
    ISLEMLER: [
        "islem_id", "tarih", "tip", "cari_id", "ara_toplam", "indirim", "toplam",
        "pesinat", "odeme_hesabi", "gider_kategori", "aciklama", "kullanici",
        "iptal", "iptal_ref",
        "vade_gun",  # fişte yazan ödeme vadesi (gün); sonradan eklendi, eskilerde boş
        "fis_odeme_sekli",  # satışta FIS_ODEME_SEKILLERI, cariye aktarımlı tahsilatta AKTARIM_ODEME_SEKILLERI; bilgi
    ],
    ISLEM_SATIRLARI: [
        "satir_id", "islem_id", "varyant_id", "adet", "birim_fiyat", "birim_maliyet",
    ],
    STOK_HAREKETLERI: ["hareket_id", "tarih", "varyant_id", "miktar", "islem_id", "tip"],
    # banka_id: hesap BANKA ise hangi banka (sonradan eklendi; eski satırlarda boş).
    # QNBpay (POS) tahsilatı bankaya aktarılınca da hesap BANKA + banka_id yazılır.
    KASA_HAREKETLERI: [
        "hareket_id", "tarih", "hesap", "tutar", "islem_id", "aciklama", "banka_id",
    ],
    CARI_HAREKETLERI: [
        "hareket_id", "tarih", "cari_id", "borc", "alacak", "islem_id", "aciklama",
    ],
    TAKSITLER: [
        "taksit_id", "islem_id", "cari_id", "sira", "vade", "tutar", "odenen",
        "durum", "son_odeme_tarihi",
    ],
    TESLIMATLAR: [
        "teslimat_id", "islem_id", "cari_id", "planlanan_tarih", "adres",
        "montaj", "durum", "notlar",
    ],
    # Bir tahsilatın hangi taksite ne kadar uygulandığı (iptalde geri alınır)
    TAHSILAT_DAGITIMLARI: ["dagitim_id", "islem_id", "taksit_id", "tutar"],
    # Uygulama ayarları: anahtar/değer (anahtar kimlik kolonudur)
    AYARLAR: ["anahtar", "deger"],
    # İşletmenin kendi kredi kartları (kart numarası TUTULMAZ; yalnızca ad ve limit)
    KREDI_KARTLARI: [
        "kart_id", "ad", "limit", "kesim_gunu", "son_odeme_gunu", "aktif", "olusturma",
    ],
    # Kart borcu hareketleri: + harcama (borç artar), − kart borcu ödemesi / iptal
    KART_HAREKETLERI: ["hareket_id", "tarih", "kart_id", "tutar", "islem_id", "aciklama"],
    # İşletmenin banka hesapları (IBAN/hesap no TUTULMAZ; yalnızca ad ve not)
    BANKALAR: ["banka_id", "ad", "aciklama", "aktif", "olusturma"],
    # Tedarikçiye verilen siparişler (stok/kasa/cari etkisi YOK; mal gelince alış yazılır)
    SIPARISLER: [
        "siparis_id", "tarih", "tedarikci_id", "musteri_id", "beklenen_tarih", "aciklama",
        "kullanici", "iptal", "iptal_sebebi",
    ],
    SIPARIS_SATIRLARI: ["satir_id", "siparis_id", "varyant_id", "adet", "birim_fiyat",
                        "notlar", "iptal"],
    # Gelen mal: gelen adet = teslim adetleri toplamı (bağlı alış iptal edildiyse sayılmaz)
    SIPARIS_TESLIMLERI: ["teslim_id", "tarih", "siparis_id", "satir_id", "adet", "islem_id"],
    # Birlikte düşen parça (ör. sandalye → 4 bacak): adet = 1 üründe kaç parça; aktif 1/0
    URUN_PARCALARI: ["parca_id", "urun_id", "parca_urun_id", "adet", "aktif"],
    LOG: ["zaman", "kullanici", "eylem", "kayit_id", "detay"],
}

# Kimlik kolonu (güncelleme için). log güncellenmez, kimliği yok.
ID_KOLONU: dict[str, str | None] = {
    ad: (None if ad == LOG else kolonlar[0]) for ad, kolonlar in SEKMELER.items()
}

# Sayı olarak saklanan kolonlar (para, adet, bayraklar)
SAYISAL_KOLONLAR: set[str] = {
    "alis_fiyat", "satis_fiyat", "kritik_seviye", "aktif",
    "ara_toplam", "indirim", "toplam", "pesinat", "iptal",
    "adet", "birim_fiyat", "birim_maliyet", "miktar", "tutar",
    "borc", "alacak", "sira", "odenen", "montaj",
    "limit", "kesim_gunu", "son_odeme_gunu",
}

# Sabit değer kümeleri
CARI_TIPLERI = ("MUSTERI", "TEDARIKCI")
ISLEM_TIPLERI = ("SATIS", "ALIS", "TAHSILAT", "ODEME", "GIDER", "STOK_DUZELTME",
                 "ACILIS", "VIRMAN", "IADE", "DEVIR", "KART_ODEME",
                 "DEPO_CIKIS", "DEPO_GIRIS", "CARI_VIRMAN", "SATIS_IADE", "ALIS_IADE")
# Ekranda gösterilen işlem tipi adları (tek kaynak)
ISLEM_TIP_ADLARI = {
    "SATIS": "Satış", "ALIS": "Alış", "TAHSILAT": "Tahsilat", "ODEME": "Ödeme",
    "GIDER": "Gider", "STOK_DUZELTME": "Stok düzeltme", "ACILIS": "Açılış bakiyesi",
    "VIRMAN": "Virman", "IADE": "Müşteriye iade",
    "DEVIR": "Devir bakiyesi", "KART_ODEME": "Kart borcu ödemesi",
    "DEPO_CIKIS": "Depodan çıkış", "DEPO_GIRIS": "Depoya giriş",
    "CARI_VIRMAN": "Cari virman",
    "SATIS_IADE": "Satış iadesi", "ALIS_IADE": "Alış iadesi",
}
# Birlikte düşen parçanın stok hareketi tipi (fişte/ekstrede kalem olarak görünmez)
STOK_PARCA_TIPI = "PARCA"
KASA_HESAPLARI = ("NAKIT", "BANKA", "POS")
# CARI: tahsilat parası kasaya girmeden başka bir cariye aktarıldı (ör. müşterinin
# parası doğrudan tedarikçiye). Kasa hareketi yazılmaz.
CARI_AKTARIM = "CARI"
ODEME_HESAPLARI = KASA_HESAPLARI + ("YOK", CARI_AKTARIM)
# Kredi kartıyla ödemede odeme_hesabi = kartın kimliği (KRT-...); kasa hareketi yerine
# kart_hareketleri'ne + harcama yazılır.
KART_ONEKI = "KRT-"
TAKSIT_DURUMLARI = ("BEKLIYOR", "KISMI", "ODENDI", "IPTAL")
TESLIMAT_DURUMLARI = ("BEKLIYOR", "TESLIM_EDILDI", "IPTAL")
VARSAYILAN_GIDER_KATEGORILERI = ("Kira", "Elektrik", "Nakliye", "Yakıt", "Araç bakım", "Maaş",
                                 "Diğer")

# WhatsApp hatırlatma şablonu. Alanlar: {ad} {sira} {taksit_sayisi} {vade} {kalan}
VARSAYILAN_WHATSAPP_SABLONU = (
    "Merhaba {ad}, B&K Home'dan hatırlatma: {vade} vadeli {sira}/{taksit_sayisi}. "
    "taksitinizin kalan tutarı {kalan}. İyi günler dileriz."
)

# İşletme adı değişmeden önceki varsayılan; tabloda aynen duruyorsa yenisi kullanılır
ESKI_WHATSAPP_SABLONU = VARSAYILAN_WHATSAPP_SABLONU.replace("B&K Home", "BK Mobilya")

# Ayar anahtarları ve varsayılan değerleri (Sheets'te metin olarak saklanır)
AYAR_EKSI_STOK = "eksi_stok_izni"            # "1" / "0"
AYAR_GIDER_KATEGORILERI = "gider_kategorileri"  # her satırda bir kategori
AYAR_WHATSAPP_SABLONU = "whatsapp_sablonu"
# POS komisyon oranları (%): satır n = n taksit (1. satır tek çekim)
AYAR_POS_ORANLARI = "pos_komisyon_oranlari"
VARSAYILAN_POS_ORANLARI = ("2.99", "5.87", "7.98", "9.85", "11.71", "13.58", "15.45", "17.32",
                           "19.19")
# Fiş numarası sıfırlamaları (işlem tipi → anahtar): her satırda o andaki son işlemin kimliği
AYAR_FIS_NO_SIFIRLAMA = {"SATIS": "fis_no_sifirlama", "ALIS": "fis_no_sifirlama_alis"}
# Satış ekranında seçilen, fişte yazan ödeme şekli. Yalnızca bilgi: kasa/banka/kart
# hareketi yazmaz, satış yine açık hesaptır (para gelince Tahsilat girilir).
FIS_ODEME_SEKILLERI = {"NAKIT": "Nakit", "HAVALE": "Banka havale/EFT",
                       "KK_TAKSITLI": "K.K/Taksitli",
                       "KARMA": "Karma (Nakit + K.K)"}
# "Kredi kartı" ve "Taksitli" seçenekten kaldırıldı (kullanıcı isteği); onlarla kaydedilmiş
# fişte adları kalır
FIS_ODEME_ADLARI = {**FIS_ODEME_SEKILLERI, "KREDI_KARTI": "Kredi kartı", "TAKSITLI": "Taksitli"}
# Tahsilatta "Cariye aktar": müşteri karşı cariye nasıl ödedi. Yalnızca bilgi (ekstrede
# yazar; kasa/banka/kart hareketi ve komisyon yok), `fis_odeme_sekli` kolonunda durur.
AKTARIM_ODEME_SEKILLERI = {"KREDI_KARTI": "Kredi kartı", "HAVALE": "Havale/EFT"}
# Satış fişinde yazan ödeme vadesi (gün); 0 = fişte vade yazmaz
AYAR_SATIS_VADE_GUN = "satis_vade_gun"
AYAR_VARSAYILANLARI: dict[str, str] = {
    AYAR_SATIS_VADE_GUN: "7",
    AYAR_EKSI_STOK: "0",
    AYAR_GIDER_KATEGORILERI: "\n".join(VARSAYILAN_GIDER_KATEGORILERI),
    AYAR_WHATSAPP_SABLONU: VARSAYILAN_WHATSAPP_SABLONU,
    AYAR_POS_ORANLARI: "\n".join(VARSAYILAN_POS_ORANLARI),
}

# Peşin satışta müşteri seçilmezse kullanılan sabit cari
PERAKENDE_CARI_ID = "CAR-PERAKENDE"
PERAKENDE_CARI_AD = "Perakende Müşteri"


def kolonlar(sekme: str) -> list[str]:
    try:
        return SEKMELER[sekme]
    except KeyError as e:
        raise KeyError(f"Bilinmeyen sekme: {sekme!r}") from e
