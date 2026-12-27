"""Stok > Rapor grafiği (sayfa değil): model başına yatay çubuk, dokununca renkleri."""
import html as _html

from services.rapor import STOK_GRUPLARI, ModelStogu

RENK = {"KRITIK": "#C22F2F", "AZALIYOR": "#D98200", "YETERLI": "#1496AD", "SEVIYESIZ": "#77706A"}
LEJANT = (("YETERLI", "Yeterli"), ("AZALIYOR", "Azalıyor"), ("KRITIK", "Kritik / bitti"),
          ("SEVIYESIZ", "Kritik seviyesi girilmemiş"))

STIL = """<style>
.sg-l{display:flex;flex-wrap:wrap;gap:6px 16px;font-size:13px;color:#6b5f52;margin:2px 0 6px}
.sg-l i{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:6px}
.sg{border:1px solid #e6dccf;border-radius:14px;padding:12px 14px 8px;margin:10px 0}
.sg h4{font-size:23px;margin:2px 0 12px;padding:0;font-weight:700;text-align:center}
.sg-p{position:relative;padding-bottom:22px}
.sg-iz{position:absolute;inset:0 46px 0 0;pointer-events:none}
.sg-iz span{position:absolute;top:0;bottom:20px;width:1px;background:#ece5da}
.sg-iz span:first-child{background:#b9ada0}
.sg-iz b{position:absolute;bottom:0;transform:translateX(-50%);font-size:12px;font-weight:500;
color:#7a6a58}
.sg-m{position:relative;padding:12px 0 20px}
.sg summary{list-style:none;cursor:pointer;-webkit-tap-highlight-color:transparent}
.sg summary::-webkit-details-marker{display:none}
.sg-u{display:flex;justify-content:space-between;align-items:baseline;gap:10px;font-size:18px;
padding-left:7px}
.sg-u strong{overflow-wrap:anywhere;font-weight:600;background:#fff}
.sg-u em{font-style:normal;font-size:14px;color:#6b5f52;white-space:nowrap;background:#fff}
.sg-c{display:flex;align-items:center;margin-top:7px;padding-right:46px}
.sg-c i{position:relative;display:block;height:20px;min-width:3px;flex:none;box-sizing:border-box}
.sg-c i+i{border-left:2px solid #fff;min-width:5px}.sg-c i:last-of-type{border-radius:0 10px 10px 0}
.sg-c b{font-size:19px;margin-left:7px;white-space:nowrap;margin-right:-46px;background:#fff}
.sg-ok{display:inline-block;transition:transform .15s;margin-left:5px;font-size:12px}
details[open] .sg-ok{transform:rotate(90deg)}
.sg-r{position:relative;background:#faf6f0;border-radius:10px;margin:8px 0 4px;padding:8px 12px}
.sg-r .sg-u{font-size:16px;padding-left:0}.sg-r .sg-u strong,.sg-r .sg-u em,.sg-r .sg-c b
{background:none}.sg-r .sg-u strong{font-weight:500}
.sg-r .sg-c i{height:13px;border-radius:0 6px 6px 0}.sg-r .sg-c b{font-size:16px}
.sg-r>div{padding:6px 0}
</style>"""


def eksen(en_cok: int) -> tuple[int, int]:
    """(eksen sonu, adım): en çok 5 aralık, yuvarlak ve tam sayı."""
    adim = 1
    while adim * 5 < en_cok:
        adim = adim * 5 // 2 if str(adim)[0] == "2" else adim * 2
    return max(-(-en_cok // adim), 1) * adim, adim


def _cubuk(adet: int, son: int, parcalar: list[tuple[str, int]]) -> str:
    """parcalar: (durum, adet); model çubuğu renklerinin durumuna göre bölünür."""
    dolu = [(d, n) for d, n in parcalar if n > 0] or [(parcalar[0][0], 0)]
    # Eksi stoklu renk varsa parçalar toplamı aşar: çubuk yine toplam kadar uzun kalır
    oran = max(adet, 0) / (sum(n for _, n in dolu) or 1)
    return ("<div class='sg-c'>" + "".join(
        f"<i style='width:{n * oran / son * 100:.2f}%;background:{RENK[d]}'></i>" for d, n in dolu)
        + f"<b>{adet}</b></div>")


def _renk_satiri(r, son: int) -> str:
    im = {"KRITIK": "⚠️ Bitti" if r.stok <= 0 else "⚠️ Kritik", "AZALIYOR": "Azalıyor"}
    alt = " · ".join(x for x in (im.get(r.durum, ""),
                                 f"kritik seviye {r.kritik_seviye}" if r.kritik_seviye else "") if x)
    return (f"<div><div class='sg-u'><strong>{_html.escape(r.ad)}</strong><em>{alt}</em></div>"
            f"{_cubuk(r.stok, son, [(r.durum, r.stok)])}</div>")


def _durum_metni(m: ModelStogu) -> str:
    if m.stok <= 0:
        return "⚠️ Bitti"
    ad = {"KRITIK": "kritik", "AZALIYOR": "azalıyor"}.get(m.durum)
    if not ad:
        return ""
    im = "⚠️ " if m.durum == "KRITIK" else ""
    if len(m.renkler) == 1:
        return im + ad.capitalize()
    n = sum(r.durum == m.durum and r.kritik_seviye > 0 for r in m.renkler)
    return f"{im}{n} renk {ad}"


def _model(m: ModelStogu, son: int) -> str:
    renkli = len(m.renkler) > 1 or m.renkler[0].ad != "Renksiz"
    durum = _durum_metni(m)
    parcalar = [(d, sum(max(r.stok, 0) for r in m.renkler if r.durum == d))
                for d in ("YETERLI", "SEVIYESIZ", "AZALIYOR", "KRITIK")]
    if m.stok <= 0:
        parcalar = [("KRITIK", 0)]
    sag = " · ".join(x for x in ("takım" if m.takim else "", durum, f"{len(m.renkler)} renk" if renkli and not (
        durum and "renk" in durum) else "") if x)
    ic = (f"<div class='sg-u'><strong>{_html.escape(m.ad)}</strong><em>{sag}"
          + ("<span class='sg-ok'>▶</span>" if renkli else "")
          + f"</em></div>{_cubuk(m.stok, son, parcalar)}")
    if not renkli:
        return f"<div class='sg-m'>{ic}</div>"
    r_son = max(max(r.stok for r in m.renkler), 1)
    return (f"<details class='sg-m'><summary>{ic}</summary><div class='sg-r'>"
            + "".join(_renk_satiri(r, r_son) for r in m.renkler) + "</div></details>")


def grafik_html(modeller: list[ModelStogu]) -> str:
    """Her grubun kendi ekseni vardır: yüzlerce ayak yanında birkaç masa görünmez kalmasın."""
    lejant = "".join(f"<span><i style='background:{RENK[k]}'></i>{ad}</span>" for k, ad in LEJANT
                     if any(k in (m.durum, *(r.durum for r in m.renkler)) for m in modeller))
    h = [STIL, f"<div class='sg-l'>{lejant}</div>"]
    for grup in STOK_GRUPLARI:
        g = [m for m in modeller if m.grup == grup]
        if not g:
            continue
        son, adim = eksen(max(m.stok for m in g))
        izler = "".join(f"<span style='left:{n / son * 100:.2f}%'></span>"
                        for n in range(0, son + 1, adim))
        sayilar = "".join(f"<b style='left:{n / son * 100:.2f}%'>{n}</b>"
                          for n in range(0, son + 1, adim))
        h.append(f"<div class='sg'><h4>{grup}</h4><div class='sg-p'>"
                 f"<div class='sg-iz'>{izler}{sayilar}</div>"
                 + "".join(_model(m, son) for m in g) + "</div></div>")
    return "".join(h)
