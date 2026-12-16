"""Turns a calculation result into the reply text. Only code writes numbers; the AI model never does."""
from decimal import Decimal


def rs(value):
    """Indian grouping: 2300066.65 -> Rs 23,00,066.65"""
    sign, (whole, paise) = "-" if value < 0 else "", f"{abs(value):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    while len(head) > 2:
        head, tail = head[:-2], f"{head[-2:]},{tail}"
    grouped = f"{head},{tail}" if head else tail
    return f"{sign}Rs {grouped}" + ("" if paise == "00" else f".{paise}")


def _period(a):
    return a.get("month") or "Sep to Nov 2026"


def _sales(r, a):
    what = " ".join(x for x in (a.get("outlet_name"), a.get("channel")) if x) or "All outlets"
    f = r["facts"]
    return [f"{what}, {a.get('month') or 'Sep to Nov 2026'}: net sales {rs(f['net_sales'])}",
            f"Orders: {int(f['orders']):,}. Gross sales: {rs(f['gross_sales'])}."]


def _ranking(r, a):
    orders, worst = a.get("metric") == "orders", a.get("worst")
    show = (lambda v: f"{int(v):,} orders") if orders else rs
    what = f" on {a['channel']}" if a.get("channel") else ""
    head = (f"{'Lowest' if worst else 'Best'} outlet{what} in {_period(a)} by {'orders' if orders else 'net sales'}: "
            f"{r['facts']['first_outlet']}, {show(r['facts']['first_value'])}")
    key = "orders" if orders else "net_sales"
    return [head] + [f"{i}. {x['outlet']}: {show(x[key])}" for i, x in enumerate(r["rows"], 1)]


def _aggregator(r, a):
    f, name = r["facts"], a["name"]
    where = f" ({a['outlet_name']})" if a.get("outlet_name") else ""
    gap = f["expected_minus_received"]
    match = "Received matches what was expected." if gap == 0 else f"Short by {rs(gap)} against what was expected."
    return [f"{name} paid {rs(f['received'])} in {a['month']}{where}.", match,
            f"Expected {rs(f['expected'])}: order value {rs(f['order_value_in_payouts'])} less commission "
            f"{rs(f['commission'])}, GST on commission {rs(f['gst_on_commission'])}, penalties {rs(f['penalties'])}, "
            f"ads {rs(f['ads'])}, TDS {rs(f['tds'])}.",
            f"Not received: {rs(f['not_received'])}. Paid short: {rs(f['short_received'])}.",
            f"Your own {name} net sales for {a['month']}: {rs(f['month_net_sales'])}."]


def _by_outlet(r, a):
    f = r["facts"]
    return [f"Biggest {a['name']} gap in {a['month']}: {f['biggest_gap_outlet']}, {rs(f['biggest_gap'])}."] + \
        [f"{x['outlet']}: gap {rs(x['gap'])} (received {rs(x['received'])}, month sales {rs(x['month_net_sales'])})"
         for x in r["rows"]]


def _payables(r, a):
    f, late = r["facts"], a.get("overdue_only")
    where = f" billed to {a['bill_to']}" if a.get("bill_to") else ""
    if not r["rows"]:
        return [f"Nothing {'overdue' if late else 'unpaid'}{where} for this."]
    head = f"{'Overdue' if late else 'Unpaid'}{where}: {rs(f['outstanding'])} to {f['vendors']} vendors on {f['bills']} bills."
    lines = [head] + ([] if late else [f"Of this, {rs(f['overdue'])} is overdue."])
    return lines + [f"{x['vendor']}: {rs(x['outstanding'])}" + (f" (overdue {rs(x['overdue'])})" if x["overdue"] and not late else "")
                    for x in r["rows"]]


def _dues(r, a):
    f = r["facts"]
    return [f"Not yet received from {a.get('name') or 'Swiggy and Zomato'}: {rs(f['not_yet_received'])} "
            f"({f['settlements']} settlements).",
            f"Missed (past payout date): {rs(f['missed'])} ({f['missed_settlements']}). Not yet due: {rs(f['not_yet_due'])}."] + \
        [f"{x['aggregator']} {x['outlet']}, {x['period']}: {rs(x['amount'])}, "
         f"{'MISSED' if x['missed'] else 'due'} {x['payout_date']}" for x in r["rows"]]


def _cash(r, a):
    f = r["facts"]
    return [f"Bank balance: {rs(f['bank_balance'])}.",
            f"Pay all overdue vendor bills ({rs(f['overdue'])}): {rs(f['after_paying_overdue'])} left.",
            f"Pay every unpaid bill ({rs(f['outstanding'])}): {rs(f['after_paying_all'])} left.", "", "Overdue vendors:"] + \
        [f"{x['vendor']}: {rs(x['overdue'])}" for x in r["rows"]]


def _catering(r, a):
    f = r["facts"]
    return [f"{a.get('client') or 'Catering clients'}: outstanding {rs(f['outstanding'])} on {f['invoices']} invoices; "
            f"{rs(f['overdue'])} is past due."] + \
        [f"{x['client']} ({x['invoice']}): {rs(x['balance'])}, due {x['due']}" for x in r["rows"]]


def _petty(r, a):
    f = r["facts"]
    return [f"Petty cash {a.get('outlet_name') or 'all outlets'}, {a.get('month') or 'Sep to Nov 2026'}: {rs(f['spent'])} "
            f"in {f['entries']} entries.", f"Without a bill: {rs(f['without_bill'])} ({f['entries_without_bill']} entries)."]


def _differences(r, a):
    f = r["facts"]
    lines = [f"Closing differences {a.get('outlet_name') or 'all outlets'}, {a.get('month') or 'Sep to Nov 2026'} "
             f"({f['days_listed']} outlet-days listed):",
             f"Cash {rs(f['cash_difference'])}, UPI {rs(f['upi_difference'])}, net {rs(f['net_difference'])}."]
    if len(r["rows"]) > 1:
        lines = [f"Largest cash shortage: {f['worst_outlet']}, {rs(abs(f['worst_cash']))} short."] + lines + \
            [f"{x['outlet']}: cash {rs(x['cash'])}, net {rs(x['net'])}" for x in r["rows"]]
    return lines


def _warnings(r, a):
    f = r["facts"]
    return ["Problems found in the data:",
            f"{f['odd_outlet_names']} rows spell an outlet differently or use its code.",
            f"{f['vendors_with_other_names_on_bills']} vendors have a different name on some bills.",
            f"{f['bills_without_gstin']} purchase bills have no GSTIN.",
            f"{f['payouts_not_received']} aggregator payouts never arrived: {rs(f['amount_not_received'])}."]


TEMPLATES = {"sales": _sales, "outlet_ranking": _ranking, "aggregator": _aggregator, "aggregator_by_outlet": _by_outlet,
             "vendor_payables": _payables, "cash_position": _cash, "catering_receivables": _catering,
             "petty_cash": _petty, "cash_differences": _differences, "data_warnings": _warnings, "aggregator_dues": _dues}


MORE = 'Send "details" for the {what}.'


def _short_aggregator(r, a):
    f = r["facts"]
    where = f" ({a['outlet_name']})" if a.get("outlet_name") else ""
    lines = [f"{a['name']} paid {rs(f['received'])} in {a['month']}{where}."]
    if f["expected_minus_received"]:
        lines.append(f"That is {rs(f['expected_minus_received'])} less than expected.")
    return lines + [MORE.format(what="breakdown and match with sales"), "Source: Aggregator payouts"]


def _short_ranking(r, a):
    return _ranking(r, a)[:1] + [MORE.format(what="full ranking"), "Source: Daily sales"]


def _short_cash(r, a):
    return [f"Bank balance on 30 Nov 2026: {rs(r['facts']['bank_balance'])}.",
            MORE.format(what="effect of paying vendors"), "Source: Bank statement"]


SHORT = {"aggregator": _short_aggregator, "outlet_ranking": _short_ranking, "cash_position": _short_cash}


def render(tool, args, result, detail=True):
    if not detail and tool in SHORT:
        return "\n".join(SHORT[tool](result, args))
    lines = TEMPLATES[tool](result, args)
    lines += [""] + result["notes"] + ["Source: " + "; ".join(result["sources"])]
    return "\n".join(lines)
