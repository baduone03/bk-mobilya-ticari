"""Google Sheets tablosunu hazırlar (idempotent).

- Eksik sekmeleri oluşturur ve başlık satırını yazar.
- Eski tablolarda kalan "Perakende Müşteri" carisini bir kez "silindi" işaretler (oluşturmaz).
- Mevcut veriye DOKUNMAZ. Başlığı şemadan farklı bir sekme varsa durur ve bildirir.

Kullanım (repo kökünden):
    python scripts/init_sheets.py                       # .streamlit/secrets.toml okunur
    python scripts/init_sheets.py --secrets yol/secrets.toml
"""
from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

KOK = Path(__file__).resolve().parent.parent
if str(KOK) not in sys.path:
    sys.path.insert(0, str(KOK))

from core.repo import RepoHatasi, SheetsRepo, semayi_hazirla  # noqa: E402

ACIKLAMA = {
    "olusturuldu": "oluşturuldu",
    "baslik_yazildi": "başlık yazıldı",
    "mevcut": "zaten var",
    "eklendi": "eklendi",
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--secrets", default=str(KOK / ".streamlit" / "secrets.toml"))
    args = ap.parse_args(argv)

    yol = Path(args.secrets)
    if not yol.exists():
        print(f"secrets dosyası bulunamadı: {yol}", file=sys.stderr)
        return 1
    with yol.open("rb") as f:
        secrets = tomllib.load(f)

    try:
        repo = SheetsRepo.secretsten(secrets)
        rapor = semayi_hazirla(repo)
    except (RepoHatasi, KeyError) as e:
        print(f"HATA: {e}", file=sys.stderr)
        return 2

    for ad, durum in rapor.items():
        print(f"  {ad:<20} {ACIKLAMA.get(durum, durum)}")
    print("Tamam.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
