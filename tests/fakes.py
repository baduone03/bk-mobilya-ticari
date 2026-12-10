"""gspread yerine geçen sahte Spreadsheet/Worksheet (ağ erişimi yok)."""
import re


class KotaHatasi(Exception):
    def __init__(self):
        super().__init__("429")
        self.response = type("R", (), {"status_code": 429})()


def _a1(hucre):
    m = re.fullmatch(r"([A-Z]+)(\d+)", hucre)
    kol = 0
    for ch in m.group(1):
        kol = kol * 26 + ord(ch) - 64
    return int(m.group(2)), kol


class BaglantiHatasi(ConnectionError):
    """requests.ConnectionError benzeri: durum kodu yok."""


_sayac = iter(range(1000, 100000))


class FakeWorksheet:
    def __init__(self, title, satirlar=None):
        self.title = title
        self.id = next(_sayac)
        self.satirlar = [list(s) for s in (satirlar or [])]
        self.cagri = {"get_values": 0, "append_rows": 0}
        self.kota_hatasi = 0  # sonraki N çağrıda 429 fırlat

    def _kota(self):
        if self.kota_hatasi:
            self.kota_hatasi -= 1
            raise KotaHatasi()

    def get_values(self, aralik=None, value_render_option=None):
        self._kota()
        self.cagri["get_values"] += 1
        if aralik == "A2:A2":
            return [[self.satirlar[1][0]]] if len(self.satirlar) > 1 else []
        return [list(s) for s in self.satirlar]

    def row_values(self, n):
        return list(self.satirlar[n - 1]) if len(self.satirlar) >= n else []

    def col_values(self, n, value_render_option=None):
        return [s[n - 1] if len(s) >= n else "" for s in self.satirlar]

    def append_rows(self, satirlar, value_input_option=None, table_range=None):
        self._kota()
        assert value_input_option == "RAW"
        self.cagri["append_rows"] += 1
        self.satirlar.extend(list(s) for s in satirlar)

    def update(self, degerler, aralik, value_input_option=None):
        assert aralik == "A1"
        if self.satirlar:
            self.satirlar[0] = list(degerler[0])
        else:
            self.satirlar.append(list(degerler[0]))

    def batch_update(self, guncellemeler, value_input_option=None):
        for g in guncellemeler:
            r, c = _a1(g["range"])
            satir = self.satirlar[r - 1]
            satir.extend([""] * (c - len(satir)))
            satir[c - 1] = g["values"][0][0]


def _hucre_degeri(h):
    d = h.get("userEnteredValue", {})
    if "numberValue" in d:
        return d["numberValue"]
    if "stringValue" in d:
        return d["stringValue"]
    assert not d, d
    return ""


class FakeSpreadsheet:
    id = "sahte-tablo"

    def __init__(self, sayfalar=None):
        self.sayfalar = {ws.title: ws for ws in (sayfalar or [])}
        # batch_update arıza enjeksiyonu: "once" = yazmadan bağlantı hatası,
        # "sonra" = yazıp yanıtı kaybet. Liste sırayla tüketilir.
        self.arizalar: list[str] = []
        self.batch_cagri = 0
        self.cagri = {"worksheets": 0, "values_batch_get": 0}

    def batch_update(self, govde):
        self.batch_cagri += 1
        ariza = self.arizalar.pop(0) if self.arizalar else None
        if ariza == "once":
            raise BaglantiHatasi("bağlantı koptu (istek ulaşmadı)")
        idden = {ws.id: ws for ws in self.sayfalar.values()}
        # atomik: önce kopyada uygula, sonra hepsini birden yerine koy
        kopya = {i: [list(r) for r in ws.satirlar] for i, ws in idden.items()}
        for istek in govde["requests"]:
            if "appendCells" in istek:
                a = istek["appendCells"]
                assert a["fields"] == "userEnteredValue"
                for row in a["rows"]:
                    kopya[a["sheetId"]].append([_hucre_degeri(h) for h in row["values"]])
            elif "updateCells" in istek:
                u = istek["updateCells"]
                st = u["start"]
                satir = kopya[st["sheetId"]][st["rowIndex"]]
                c = st["columnIndex"]
                satir.extend([""] * (c + 1 - len(satir)))
                satir[c] = _hucre_degeri(u["rows"][0]["values"][0])
            else:
                raise AssertionError(istek)
        for i, ws in idden.items():
            ws.satirlar = kopya[i]
        if ariza == "sonra":
            raise BaglantiHatasi("yanıt kayboldu (yazım yapıldı)")
        return {}

    def worksheets(self):
        self.cagri["worksheets"] += 1
        return list(self.sayfalar.values())

    def values_batch_get(self, araliklar, params=None):
        """gspread Spreadsheet.values_batch_get benzeri: "'sekme'" veya "'sekme'!1:1"."""
        self.cagri["values_batch_get"] += 1
        yanit = []
        for a in araliklar:
            m = re.fullmatch(r"'([^']+)'(?:!1:1)?", a)
            ws = self.sayfalar[m.group(1)]   # olmayan sekme: gerçek API gibi istek hata verir
            ws._kota()
            satirlar = ws.satirlar[:1] if a.endswith("!1:1") else ws.satirlar
            ar = {"range": a}
            if satirlar:
                ar["values"] = [list(x) for x in satirlar]
            yanit.append(ar)
        return {"valueRanges": yanit}

    def add_worksheet(self, title, rows, cols):
        ws = FakeWorksheet(title)
        self.sayfalar[title] = ws
        return ws
