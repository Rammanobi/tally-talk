"""Picks which calculation answers a question. The AI model only fills this form; it never writes the answer.
If there is no key, or the model fails, a keyword router does the same job for the common questions."""
import re
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app import tools
from app.data import ALIASES, table

TOOLS = Literal["sales", "outlet_ranking", "aggregator", "aggregator_by_outlet", "aggregator_dues", "vendor_payables",
                "cash_position", "catering_receivables", "petty_cash", "cash_differences", "data_warnings", "none"]


class Choice(BaseModel):
    tool: TOOLS = "none"
    month: Optional[Literal["Sep-2026", "Oct-2026", "Nov-2026"]] = None
    all_months: bool = Field(False, description="The whole Sep-Nov period was asked for")
    outlet_name: Optional[str] = None
    second_outlet: Optional[str] = None
    channel: Optional[Literal["Dine-in", "Takeaway", "Swiggy", "Zomato", "Catering"]] = None
    aggregator: Optional[Literal["Swiggy", "Zomato"]] = None
    both_aggregators: bool = False
    vendor: Optional[str] = Field(None, description="Vendor name as the user wrote it")
    client: Optional[str] = Field(None, description="Leave empty; set by code")
    overdue_only: bool = False
    worst: bool = False
    by_orders: bool = False
    unsupported: Optional[str] = Field(None, description="Why the data cannot answer, if it cannot")
    remember: list[str] = Field(default_factory=list, description="Preferences the user asks to be kept")
    detail: bool = Field(False, description="Leave false; set by code")


SYSTEM = """You route questions about a Bengaluru restaurant chain's accounts to one calculation. Data: 1 Sep to
30 Nov 2026. "Last month" means Nov-2026. Outlets: {outlets}. Never answer the question yourself.
Tools: sales (net sales/orders); outlet_ranking (best or worst outlet, by net sales or orders);
aggregator (what Swiggy or Zomato paid in a month and whether it matches sales); aggregator_by_outlet (compare payouts
per outlet); aggregator_dues (what Swiggy or Zomato have not yet paid us); vendor_payables (unpaid or overdue vendor
bills, by vendor or location); cash_position (company bank balance, effect of paying vendors); catering_receivables
(what catering clients owe); petty_cash; cash_differences (closing mismatches); data_warnings (messy data); none.
Set unsupported when the data cannot answer exactly what was asked: other dates, single days or weeks, GST payable,
salaries, rent, profit, vendor payments by month, or a bank balance for one outlet. Do not drop such a detail.
A short follow-up such as "and for Indiranagar?" keeps the previous question and changes only what is new.
Previous question: {previous}
Saved preferences: {facts}
Earlier talk: {summary}"""

MONTHS = {"september": "Sep-2026", "sept": "Sep-2026", "sep": "Sep-2026", "october": "Oct-2026", "oct": "Oct-2026",
          "november": "Nov-2026", "nov": "Nov-2026", "last month": "Nov-2026"}
CHANNELS = {"dine": "Dine-in", "takeaway": "Takeaway", "take away": "Takeaway", "swiggy": "Swiggy",
            "zomato": "Zomato", "catering": "Catering"}
KEYWORDS = (                                                    # first match wins
    ("data_warnings", r"messy|gstin|data (problem|issue|quality|warning)"),
    ("petty_cash", r"petty"),
    ("cash_differences", r"mismatch|difference|variance|shortage|cash short|short at closing"),
    ("aggregator_dues", r"(swiggy|zomato|aggregator|payout).*(pending|owe|not (yet )?(been )?(received|paid)|outstanding|due\b|missing)"
                        r"|(pending|missing|not received).*(swiggy|zomato|payout)"),
    ("catering_receivables", r"(catering|client).*(owe|due|pending|receiv|unpaid|outstanding)|(owe|owes) us"),
    ("cash_position", r"bank|balance|\bcash\b(?! and carry)"),
    ("aggregator_by_outlet", r"(zomato|swiggy).*(each|every|per|by) outlet|(outlet|branch).*(zomato|swiggy).*gap"
                             r"|(zomato|swiggy).*gap|(biggest|largest) gap"),
    ("outlet_ranking", r"(which|best|top|worst|lowest).*(outlet|branch)|(outlet|branch).*(best|top|worst|lowest)"),
    ("vendor_payables", r"vendor|supplier|owe|unpaid|overdue|payable"),
    ("aggregator", r"(zomato|swiggy).*(pa(y|id)|payout|settle|match|receiv)|(pa(y|id)|payout).*(zomato|swiggy)"),
    ("sales", r"sales|sell|sold|revenue|orders"),
)
OUTSIDE = (                                                     # asked for something the data does not have
    (r"\b(january|february|march|april|june|july|august|december|jan|feb|mar|apr|jun|jul|aug|dec)\b"
     r"|\b20(?!26)\d\d\b", "the data covers September to November 2026 only"),
    (r"\b(yesterday|today|last week|this month|daily)\b|\b\d{1,2}(st|nd|rd|th)?\s+(sep|oct|nov)|"
     r"\b(sep|sept|oct|nov|september|october|november)\s+\d{1,2}\b",
     "I can only total whole months (September, October or November 2026), not single days or weeks"),
    (r"\b(ratings?|reviews?|\d-star|stars?)\b", "there are no ratings or reviews in this data"),
    (r"\b(mumbai|delhi|chennai|hyderabad|pune|mysore|marathahalli)\b", "there is no outlet there"),
    (r"\bgst\b(?!.*commission)(?=.*\b(owe|pay|paid|due|payable|liability)\b)|\b(owe|pay|paid|due)\b.*\bgst\b(?!.*commission)",
     "GST payable is not something I calculate yet"),
    (r"\b(salary|salaries|rent|profit|margin|expenses)\b(?!.*(vendor|happens to cash))", "I don't calculate that yet"),
    (r"(pay|paid).*(vendor|supplier).*\b(in|during)\b|how much did we pay (our )?(vendor|supplier)",
     "the data does not let me total vendor payments by month"),
)
GENERIC_FIRST = {"sri", "shree", "green", "the"}
FOLLOW_UP = r"^\W*(and|now|also|then|what about|how about|same)\b"
ASKS_DETAIL = (r"\b(match\w*|tally|reconcil\w*|details?|break ?(it )?down|breakup|why|deduct\w*|commission|expected|short|"
               r"compare|vs|full|all|list|rank\w*|each|every|sales|outlets|vendors?|pay (them|all)|paying|overdue)\b")
MORE_PLEASE = r"^\W*((show|give|send)( me)? )?(the )?(details?|full (list|ranking)|breakdown|break (it )?down|why)\W*$"


def wants_detail(text, previous):
    """Short answer unless the question asks for more; "and for ...?" keeps the previous level."""
    low = text.lower()
    return bool(re.search(ASKS_DETAIL, low) or (re.search(FOLLOW_UP, low) and previous.get("detail")))


def _words(text):
    text = text.lower().replace("&", " and ").replace("shri ", "sri ").replace("laxmi", "lakshmi")
    return re.findall(r"[a-z0-9]+", text)


def vendor_ids(text):
    """Vendors whose name starts with words found in the text; the longest such match wins."""
    said = " " + " ".join(_words(text)) + " "
    scores = {}
    for v in table("vendors"):
        name = _words(v["Vendor name"])
        n = 0
        while n < len(name) and f" {' '.join(name[:n + 1])} " in said:
            n += 1
        if n >= 2 or (n == 1 and name[0] not in GENERIC_FIRST and len(name[0]) >= 4):
            scores[v["Vendor ID"]] = n
    best = max(scores.values(), default=0)
    return [i for i, n in scores.items() if n == best]


def _vendor_in(text):
    """The vendor the text names, or a capitalised name we don't know after "owe" or "pay"."""
    ids = vendor_ids(text)
    if ids:
        master = {v["Vendor ID"]: v["Vendor name"] for v in table("vendors")}
        return master[ids[0]] if len(ids) == 1 else text
    unknown = re.search(r"\b(?:owe|pay)\s+(?:to\s+)?((?:[A-Z][\w']*\s+){1,}[A-Z][\w']*)", text)
    return unknown.group(1) if unknown and not _outlets(unknown.group(1)) else None


def outside_data(text):
    low = text.lower()
    if re.search(r"bank|balance", low) and _outlets(text):
        return "the bank account is for the whole company, not one outlet"
    return ". Also, ".join(why for pattern, why in OUTSIDE if re.search(pattern, low)) or None


def client_in(text):
    """The catering client the text names, matched on the first word of the client's name."""
    low = text.lower()
    return next((r["Client"] for r in table("catering_invoices")
                 if re.search(rf"\b{re.escape(r['Client'].split()[0].lower())}\b", low)), None)


def _outlets(text):
    """Outlets named in the text, in the order they appear."""
    low = text.lower()
    names = {o["Outlet"].lower(): o["Outlet"] for o in table("outlets")}
    names.update({o["Outlet code"].lower(): o["Outlet"] for o in table("outlets") if o["Outlet code"] != "CK"})
    names.update(ALIASES)
    names.update({"hsr": "HSR Layout", "ecity": "Electronic City", "e-city": "Electronic City",
                  "central kitchen": "Central Kitchen", "canteen": "Staff Canteen"})
    found = [(m.start(), v) for k, v in names.items() for m in [re.search(rf"\b{re.escape(k)}\b", low)] if m]
    return list(dict.fromkeys(v for _, v in sorted(found)))


def keyword_choice(text, previous):
    low = text.lower()
    month = next((v for k, v in MONTHS.items() if re.search(rf"\b{k}\b", low)), None)
    outlets = _outlets(text)
    channel = next((v for k, v in CHANNELS.items() if k in low), None)
    tool = next((t for t, pattern in KEYWORDS if re.search(pattern, low)), None)
    vendor = _vendor_in(text)
    if client_in(text) and tool in (None, "vendor_payables", "cash_position"):      # a catering client is named
        tool = "catering_receivables"
    if vendor and tool in (None, "cash_position", "vendor_payables", "sales"):
        tool = "vendor_payables"
    short = bool(re.search(FOLLOW_UP, low)) or len(low.split()) <= 3
    carry = bool(previous.get("tool")) and (short or (tool is None and bool(month or outlets or channel)))
    base = previous if carry else {}
    name = channel if channel in ("Swiggy", "Zomato") else None
    all_months = bool(re.search(r"\b(overall|so far|quarter|all (three )?months|q3|q4)\b", low))
    return Choice(tool=tool or base.get("tool") or "none",
                  month=month or (None if all_months else base.get("month")), all_months=all_months,
                  outlet_name=outlets[0] if outlets else base.get("outlet_name"),
                  second_outlet=outlets[1] if len(outlets) > 1 else None,
                  channel=channel or base.get("channel"), aggregator=name or base.get("aggregator"),
                  both_aggregators="swiggy" in low and "zomato" in low, vendor=vendor or base.get("vendor"),
                  overdue_only="overdue" in low or bool(base.get("overdue_only")),
                  worst=bool(re.search(r"\b(worst|lowest|weakest)\b", low)), by_orders="orders" in low)


CASH_WHAT_IF = (r"(happens?|effect|impact|left|remain\w*).*\b(cash|bank|balance)\b"
                r"|\b(cash|bank|balance)\b.*\b(if|after)\b.*\bpa(y|id|ying)\b|\bif we pa(y|id)\b.*\b(cash|bank|balance)\b")

CASH_SHORT = r"\bcash\b.*\b(short|shortage|mismatch|difference)\b|\b(short|shortage|mismatch|difference)\b.*\bcash\b"


def choose(text, previous, llm=None, facts="none", summary="none", feedback=""):
    if previous and re.search(MORE_PLEASE, text.lower()):     # same question again, in full
        return Choice(**{**previous, "detail": True})
    why = outside_data(text)                                    # checked in code, whatever the model says
    if why:
        return Choice(unsupported=why)
    if re.search(CASH_WHAT_IF, text.lower()) and not _outlets(text):
        return Choice(tool="cash_position", detail=True)        # "what happens to cash if we pay them?"
    if re.search(CASH_SHORT, text.lower()):                     # closing mismatches, not the bank balance
        return keyword_choice(text, previous)
    if llm is not None:
        try:
            system = SYSTEM.format(outlets=", ".join(tools._outlet_names()), previous=previous or "none",
                                   facts=facts, summary=summary)
            if feedback:
                system += f"\nYour last choice missed this, fix it: {feedback}"
            return llm.with_structured_output(Choice).invoke([("system", system), ("user", text)])
        except Exception as e:
            print("router: model failed, using keywords:", type(e).__name__, flush=True)
    return keyword_choice(text, previous)
