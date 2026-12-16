"""The calculations. Each returns {"facts", "rows", "sources", "notes"}; all money is exact Decimal."""
from app.data import AS_OF, ZERO, day, money, outlet, outlet_of_restaurant, table

MONTHS = ("Sep-2026", "Oct-2026", "Nov-2026")
CHANNELS = ("Dine-in", "Takeaway", "Swiggy", "Zomato", "Catering")


def _result(facts, rows=(), sources=(), notes=()):
    return {"facts": facts, "rows": list(rows), "sources": list(sources), "notes": list(notes)}


def _total(rows, column):
    return sum((money(r[column]) for r in rows), ZERO)


def _check(value, allowed, what):
    if value is not None and value not in allowed:
        raise ValueError(f"unknown {what}: {value!r}; expected one of {', '.join(allowed)}")


def _outlet_names():
    return tuple(o["Outlet"] for o in table("outlets") if o["Swiggy restaurant ID"].isdigit())


def sales(month=None, outlet_name=None, channel=None):
    name = outlet(outlet_name) if outlet_name else None
    _check(month, MONTHS, "month")
    _check(channel, CHANNELS, "channel")
    _check(name, _outlet_names(), "outlet")
    rows = [r for r in table("daily_sales")
            if month in (None, r["Month"]) and channel in (None, r["Channel"]) and name in (None, r["Outlet"])]
    return _result({"net_sales": _total(rows, "Net sales"), "orders": _total(rows, "Orders"),
                    "gross_sales": _total(rows, "Gross sales")},
                   sources=[_source("Daily sales", rows)])


def outlet_ranking(month=None, channel=None, metric="net_sales", worst=False):
    _check(month, MONTHS, "month")
    _check(channel, CHANNELS, "channel")
    _check(metric, ("net_sales", "orders"), "measure")
    rows = []
    for n in _outlet_names():
        f = sales(month, n, channel)["facts"]
        rows.append({"outlet": n, "net_sales": f["net_sales"], "orders": f["orders"]})
    rows.sort(key=lambda r: r[metric], reverse=not worst)
    return _result({"first_outlet": rows[0]["outlet"], "first_value": rows[0][metric]}, rows, ["Daily sales"],
                   ["Net sales exclude GST."])


def aggregator(name, month, outlet_name=None):
    """Money paid in the month (by payout date) and, separately, what the month's own sales were."""
    _check(name, ("Swiggy", "Zomato"), "aggregator")
    _check(month, MONTHS, "month")
    wanted = outlet(outlet_name) if outlet_name else None
    _check(wanted, _outlet_names(), "outlet")
    paid = [r for r in table("aggregator_payouts")
            if r["Aggregator"] == name and day(r["Payout date"]).strftime("%b-%Y") == month
            and wanted in (None, outlet_of_restaurant(name, r["Restaurant ID"]))]
    sold = [r for r in table("daily_sales")
            if r["Channel"] == name and r["Month"] == month and wanted in (None, r["Outlet"])]
    short = [r for r in paid if r["Status"] == "Short received"]
    missing = [r for r in paid if r["Status"] == "Not received"]
    expected, received = _total(paid, "Payout expected"), _total(paid, "Amount received")
    facts = {
        "received": received,
        "expected": expected,
        "expected_minus_received": expected - received,
        "not_received": _total(missing, "Payout expected"),
        "short_received": _total(short, "Payout expected") - _total(short, "Amount received"),
        "order_value_in_payouts": _total(paid, "Net order value"),
        "commission": _total(paid, "Commission"),
        "gst_on_commission": _total(paid, "GST on commission (18%)"),
        "penalties": _total(paid, "Penalties"),
        "ads": _total(paid, "Ads / promotions"),
        "tds": _total(paid, "TDS 194-O"),
        "month_net_sales": _total(sold, "Net sales"),
    }
    notes = ["Received is counted by payout date. Those payouts cover sales weeks that do not line up exactly "
             "with the calendar month."]
    notes += [f"Not received: {outlet_of_restaurant(name, r['Restaurant ID'])}, {r['Period from']} to "
              f"{r['Period to']}, Rs {money(r['Payout expected']):,}" for r in missing]
    return _result(facts, sources=[_source("Aggregator payouts", paid), _source("Daily sales", sold)],
                   notes=notes)


BILL_TO = {"Central Kitchen": "Central Kitchen - Bommasandra", "Staff Canteen": "Staff Canteen (CK)"}


def vendor_payables(as_of=AS_OF, overdue_only=False, vendor_ids=None, bill_to=None):
    """Unpaid purchase bills, grouped by vendor ID. A bill due on the as-of date is not yet overdue."""
    master = {v["Vendor ID"]: v["Vendor name"] for v in table("vendors")}
    place = BILL_TO.get(bill_to, outlet(bill_to) if bill_to else None)
    _check(place, _outlet_names() + tuple(BILL_TO.values()), "location")
    vendors, bills = {}, 0
    for r in table("purchase_invoices"):
        due = money(r["Balance due"])
        if due <= 0 or (vendor_ids and r["Vendor ID"] not in vendor_ids) or place not in (None, r["Bill to"]):
            continue
        late = (as_of - day(r["Due date"])).days > 0
        if overdue_only and not late:
            continue
        bills += 1
        v = vendors.setdefault(r["Vendor ID"], {"vendor_id": r["Vendor ID"], "vendor": master[r["Vendor ID"]],
                                                "outstanding": ZERO, "overdue": ZERO})
        v["outstanding"] += due
        v["overdue"] += due if late else ZERO
    rows = sorted(vendors.values(), key=lambda v: v["outstanding"], reverse=True)
    notes = [f"As of {as_of:%d %b %Y}."]
    if vendor_ids:
        notes.append("Vendors matched: " + ", ".join(master[i] for i in vendor_ids) + ".")
    return _result({"outstanding": sum((v["outstanding"] for v in rows), ZERO),
                    "overdue": sum((v["overdue"] for v in rows), ZERO), "vendors": len(rows), "bills": bills},
                   rows, ["Purchase invoices", "Vendors"], notes)


def aggregator_dues(name=None):
    """Settlements with no money received: missed ones, and ones not yet due at the end of the data."""
    _check(name, ("Swiggy", "Zomato"), "aggregator")
    open_rows = [r for r in table("aggregator_payouts")
                 if r["Status"] in ("Not received", "Pending - not yet due") and name in (None, r["Aggregator"])]
    missed = [r for r in open_rows if r["Status"] == "Not received"]
    rows = [{"aggregator": r["Aggregator"], "outlet": outlet_of_restaurant(r["Aggregator"], r["Restaurant ID"]),
             "period": f"{r['Period from']} to {r['Period to']}", "amount": money(r["Payout expected"]),
             "payout_date": r["Payout date"], "missed": r["Status"] == "Not received"} for r in open_rows]
    total, overdue = _total(open_rows, "Payout expected"), _total(missed, "Payout expected")
    return _result({"not_yet_received": total, "missed": overdue, "not_yet_due": total - overdue,
                    "settlements": len(rows), "missed_settlements": len(missed)}, rows,
                   [_source("Aggregator payouts", open_rows)], [f"As of {AS_OF:%d %b %Y}."])


def cash_position():
    """Bank balance, and what would be left after paying vendors. Ignores other future receipts and costs."""
    balance = money(table("bank_statement")[-1]["Balance"])
    due = vendor_payables()["facts"]
    late = vendor_payables(overdue_only=True)["rows"]
    return _result({"bank_balance": balance, "overdue": due["overdue"], "outstanding": due["outstanding"],
                    "after_paying_overdue": balance - due["overdue"],
                    "after_paying_all": balance - due["outstanding"]},
                   late,
                   sources=["Bank statement", "Purchase invoices"],
                   notes=[f"As of {AS_OF:%d %b %Y}. Ignores salaries, rent, GST and money still to come in."])


def _source(tab, rows):
    if not rows:
        return f"{tab} (no matching rows)"
    return f"{tab} ({len(rows)} rows, between sheet rows {min(r['_row'] for r in rows)} and {max(r['_row'] for r in rows)})"


def aggregator_by_outlet(name, month):
    """Per outlet: what the month's payouts covered against what arrived, largest gap first."""
    rows = []
    for n in _outlet_names():
        f = aggregator(name, month, n)["facts"]
        rows.append({"outlet": n, "month_net_sales": f["month_net_sales"], "order_value": f["order_value_in_payouts"],
                     "received": f["received"], "gap": f["order_value_in_payouts"] - f["received"]})
    rows.sort(key=lambda r: r["gap"], reverse=True)
    return _result({"biggest_gap_outlet": rows[0]["outlet"], "biggest_gap": rows[0]["gap"]}, rows,
                   ["Aggregator payouts", "Daily sales"],
                   ["Gap = order value covered by payouts dated in the month, minus money received for them."])


def catering_receivables(client=None):
    rows = [{"invoice": r["Invoice no"], "client": r["Client"], "due": r["Due date"], "balance": money(r["Balance"]),
             "_row": r["_row"]} for r in table("catering_invoices") if money(r["Balance"]) > 0 and client in (None, r["Client"])]
    late = [r for r in rows if day(r["due"]) < AS_OF]
    rows.sort(key=lambda r: r["balance"], reverse=True)
    return _result({"outstanding": sum((r["balance"] for r in rows), ZERO),
                    "overdue": sum((r["balance"] for r in late), ZERO), "invoices": len(rows)},
                   rows, [_source("Catering invoices", rows)],
                   [f"As of {AS_OF:%d %b %Y}, using every invoice in the sheet (one is dated 01 Dec 2026)."])


def _dated(tab, month, outlet_name):
    name = outlet(outlet_name) if outlet_name else None
    _check(month, MONTHS, "month")
    _check(name, _outlet_names(), "outlet")
    return [r for r in table(tab) if (month is None or day(r["Date"]).strftime("%b-%Y") == month)
            and (name is None or outlet(r["Outlet"]) == name)]


def petty_cash(month=None, outlet_name=None):
    rows = _dated("petty_cash", month, outlet_name)
    no_bill = [r for r in rows if r["Bill available"].strip().lower() != "yes"]
    return _result({"spent": _total(rows, "Amount"), "entries": len(rows), "without_bill": _total(no_bill, "Amount"),
                    "entries_without_bill": len(no_bill)}, sources=[_source("Petty cash", rows)])


def cash_differences(month=None, outlet_name=None):
    found = _dated("cash_upi_variance", month, outlet_name)
    columns = (("cash", "Cash difference"), ("upi", "UPI difference"), ("net", "Net difference"))
    rows = []
    for name in _outlet_names():
        mine = [r for r in found if outlet(r["Outlet"]) == name]           # misspelled names merge here
        if mine:
            rows.append({"outlet": name, **{k: _total(mine, c) for k, c in columns}})
    rows.sort(key=lambda r: r["cash"])
    notes = ["A negative figure means money was short."]
    if any(r["Outlet"] not in _outlet_names() for r in found):
        notes.append("Some rows spell an outlet differently or use its code; they are counted under the right outlet.")
    return _result({"cash_difference": _total(found, "Cash difference"), "upi_difference": _total(found, "UPI difference"),
                    "net_difference": _total(found, "Net difference"), "days_listed": len(found),
                    "worst_outlet": rows[0]["outlet"] if rows else "none",
                    "worst_cash": rows[0]["cash"] if rows else ZERO}, rows,
                   [_source("Cash-UPI variance", found)], notes)


def data_warnings():
    outlets = set(_outlet_names())
    spelled = [r for tab in ("cash_upi_variance", "petty_cash") for r in table(tab) if r["Outlet"] not in outlets]
    master = {v["Vendor ID"]: v["Vendor name"] for v in table("vendors")}
    bills = table("purchase_invoices")
    missing = [r for r in table("aggregator_payouts") if r["Status"] == "Not received"]
    return _result({"odd_outlet_names": len(spelled),
                    "vendors_with_other_names_on_bills": len({r["Vendor ID"] for r in bills
                                                              if r["Vendor name (as on bill)"] != master[r["Vendor ID"]]}),
                    "bills_without_gstin": sum(not r["Vendor GSTIN"].strip() for r in bills),
                    "payouts_not_received": len(missing),
                    "amount_not_received": _total(missing, "Payout expected")},
                   sources=["Cash-UPI variance", "Petty cash", "Purchase invoices", "Vendors", "Aggregator payouts"])
