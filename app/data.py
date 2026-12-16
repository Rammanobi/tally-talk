"""Load the sheet snapshot (data/*.csv) into clean rows. Money is Decimal; blanks and "-" are zero."""
import csv
import pathlib
import re
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache

DATA = pathlib.Path(__file__).resolve().parent.parent / "data"
ZERO = Decimal("0")
DATE_FORMATS = ("%d-%b-%Y", "%d %b %Y", "%d-%m-%Y", "%d/%m/%y")   # purchase invoices mix all four, day first
ALIASES = {"indira nagar": "Indiranagar", "malleswaram": "Malleshwaram", "kormangala": "Koramangala"}


def money(text):
    s = (text or "").replace(",", "").strip()
    if s in ("", "-"):
        return ZERO
    value = -Decimal(s[1:-1]) if s.startswith("(") else Decimal(s)
    return value if value != 0 else ZERO                           # "(0.00)" is zero


def day(text):
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError(f"unknown date: {text!r}")


@lru_cache(maxsize=None)
def table(name):
    """Rows of one tab as dicts. "_row" is the row number in the sheet, used to cite sources."""
    with open(DATA / f"{name}.csv", encoding="utf-8", newline="") as f:
        return tuple({**{k: (v or "") for k, v in r.items()}, "_row": i} for i, r in enumerate(csv.DictReader(f), 2))


def _key(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def outlet(name):
    """Any spelling or code of an outlet -> its name in the outlet list. Other locations are returned unchanged."""
    text = (name or "").strip()
    text = ALIASES.get(text.lower(), text)
    for o in table("outlets"):
        if _key(text) in (_key(o["Outlet"]), _key(o["Outlet code"])):
            return o["Outlet"]
    return text


def outlet_of_restaurant(aggregator, restaurant_id):
    column = f"{aggregator} restaurant ID"
    return next(o["Outlet"] for o in table("outlets") if o[column] == restaurant_id)


AS_OF = date(2026, 11, 30)                                          # last day of the data
