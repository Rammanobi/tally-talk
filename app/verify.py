"""Verifier: a second model call asks whether the chosen calculation covers everything in the question.
It never sees or changes a number."""
from pydantic import BaseModel

SYSTEM = """You check a router for a restaurant finance bot. Given the user's message, the previous question and the
chosen calculation with its filters, say whether anything the user asked for is ignored (an outlet, month, vendor,
client, aggregator, "worst", or a second question). What each calculation returns: sales (totals for the filters);
outlet_ranking (all outlets ranked); aggregator (paid, expected, deductions, month sales); aggregator_by_outlet (all
outlets compared); aggregator_dues (unpaid settlements); vendor_payables (vendors with amounts, total, overdue);
cash_position (bank balance, after paying vendors, overdue vendors); catering_receivables (client dues);
petty_cash; cash_differences (per outlet, worst shortage); data_warnings. Short replies and default months are fine.
Say covered=false only for a clear miss."""


class Check(BaseModel):
    covered: bool = True
    missed: str = ""


def check(llm, question, previous, choice):
    """What was missed, or "" if nothing (or if the check itself fails: it must never block an answer)."""
    chosen = {k: v for k, v in choice.model_dump(exclude={"remember", "detail"}).items() if v}
    try:
        out = llm.with_structured_output(Check).invoke(
            [("system", SYSTEM), ("user", f"Message: {question}\nPrevious: {previous or 'none'}\nChosen: {chosen}")])
        return "" if out.covered else (out.missed or "part of the question")[:200]
    except Exception as e:
        print("verifier failed:", type(e).__name__, flush=True)
        return ""
