"""The calculations must match the totals the sheet computes itself (Summary and Vendor payables tabs)."""
import csv
import unittest
from decimal import Decimal, ROUND_HALF_UP

from app import tools
from app.data import DATA, ZERO, day, money, outlet, outlet_of_restaurant, table


def rupees(value):
    return value.quantize(Decimal("1"), ROUND_HALF_UP)


def summary_block(title):
    """Rows under a heading of the Summary tab, up to the next blank line, as {first cell: {column: cell}}."""
    with open(DATA / "summary.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.reader(f))
    start = next(i for i, r in enumerate(rows) if r and r[0].startswith(title))
    head, out = rows[start + 1], {}
    for r in rows[start + 2:]:
        if not r:
            break
        out[r[0]] = dict(zip(head[1:], r[1:]))
    return out


class SummaryTab(unittest.TestCase):
    def test_net_sales_by_outlet_and_channel(self):
        for title, key in (("Net sales by outlet", "outlet_name"), ("Net sales by channel", "channel")):
            for label, cells in summary_block(title).items():
                for month in tools.MONTHS:
                    got = tools.sales(month, **({} if label == "Total" else {key: label}))["facts"]["net_sales"]
                    self.assertEqual(rupees(got), money(cells[month]), f"{label} {month}")

    def test_open_balances(self):
        sheet = {k: money(v["Amount"]) for k, v in summary_block("Open balances").items()}
        payouts = table("aggregator_payouts")

        def gap(*statuses):
            rows = [r for r in payouts if r["Status"] in statuses]
            return sum((money(r["Payout expected"]) - money(r["Amount received"]) for r in rows), ZERO)

        self.assertEqual(tools.vendor_payables()["facts"]["outstanding"], sheet["Vendor payables outstanding"])
        self.assertEqual(tools.cash_position()["facts"]["bank_balance"], sheet["Bank closing balance"])
        self.assertEqual(gap("Not received", "Pending - not yet due"), sheet["Aggregator payouts not yet received"])
        self.assertEqual(gap("Short received"), sheet["Aggregator short receipts"])
        self.assertEqual(sum((money(r["Balance"]) for r in table("catering_invoices")), ZERO),
                         sheet["Catering receivable"])


class VendorPayablesTab(unittest.TestCase):
    def test_every_vendor(self):
        mine = {v["vendor_id"]: v for v in tools.vendor_payables()["rows"]}
        with open(DATA / "vendor_payables.csv", encoding="utf-8", newline="") as f:
            rows = [r for r in csv.reader(f) if r and r[0].startswith("V0")]
        self.assertTrue(rows)
        for r in rows:
            got = mine.get(r[0], {"outstanding": ZERO, "overdue": ZERO})
            self.assertEqual(got["outstanding"], money(r[7]), r[0])
            self.assertEqual(got["overdue"], sum(map(money, r[9:13]), ZERO), r[0])


class Payouts(unittest.TestCase):
    def test_each_settlement_matches_its_sales(self):
        columns = (("Orders", "Orders"), ("Net order value", "Net sales"), ("Commission", "Aggregator commission"),
                   ("Penalties", "Penalties"))
        for p in table("aggregator_payouts"):
            name = outlet_of_restaurant(p["Aggregator"], p["Restaurant ID"])
            days = [d for d in table("daily_sales") if d["Channel"] == p["Aggregator"] and d["Outlet"] == name
                    and day(p["Period from"]) <= day(d["Date"]) <= day(p["Period to"])]
            for paid, sold in columns:
                self.assertEqual(money(p[paid]), sum((money(d[sold]) for d in days), ZERO),
                                 f"{p['Settlement ID']} {paid}")

    def test_zomato_october(self):
        f = tools.aggregator("Zomato", "Oct-2026")["facts"]
        self.assertEqual((f["received"], f["expected"], f["month_net_sales"]),
                         (Decimal("2300066.65"), Decimal("2420192.77"), Decimal("2883611.00")))
        self.assertEqual(f["expected_minus_received"], f["not_received"] + f["short_received"])


class Cleaning(unittest.TestCase):
    def test_outlet_spellings(self):
        for text, name in (("Indira Nagar", "Indiranagar"), ("Malleswaram", "Malleshwaram"),
                           ("Kormangala", "Koramangala"), ("BLR01", "Koramangala"), ("hsr layout", "HSR Layout")):
            self.assertEqual(outlet(text), name)

    def test_every_row_reads_and_due_dates_agree_with_credit_days(self):
        credit = {v["Vendor ID"]: int(money(v["Credit days"])) for v in table("vendors")}
        for r in table("purchase_invoices"):
            self.assertEqual((day(r["Due date"]) - day(r["Invoice date"])).days, credit[r["Vendor ID"]], r["_row"])

    def test_bad_input_is_rejected(self):
        for call in (lambda: tools.sales("Dec-2026"), lambda: tools.sales(outlet_name="Mysore"),
                     lambda: tools.aggregator("Uber", "Oct-2026")):
            with self.assertRaises(ValueError):
                call()


if __name__ == "__main__":
    unittest.main()
