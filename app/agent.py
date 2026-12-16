"""One question as a LangGraph: route -> verify -> calculate and word -> remember."""
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app import memory, reply, router, tools, verify

HELP = """Ask about sales, the best outlet, Swiggy or Zomato payouts, unpaid vendors, bank balance, catering dues,
petty cash, closing differences or messy data. Data: 1 Sep to 30 Nov 2026. Send "pdf" for the last answer as a file."""
FOLD_AT = 8


class State(TypedDict, total=False):
    db: object
    llm: object
    chat_id: str
    text: str
    choice: object
    doubt: bool
    reply: str


def route(s):
    db, chat = s["db"], s["chat_id"]
    facts = "; ".join(t for _, t in memory.facts(db, chat)) or "none"
    previous = memory.slots(db, chat)
    choice = router.choose(s["text"], previous, s.get("llm"), facts, memory.summary(db, chat) or "none")
    if not (choice.detail and previous):
        choice.detail = router.wants_detail(s["text"], previous)
    choice.client = router.client_in(s["text"])
    return {"choice": choice}


def check_coverage(s):
    """Ask the verifier; if something was missed, route once more, and say so if it still is."""
    c, llm = s["choice"], s.get("llm")
    decided_in_code = c.tool == "cash_position" and c.detail          # that answer already covers both halves
    if llm is None or c.unsupported or c.tool == "none" or decided_in_code:
        return {"doubt": False}
    previous = memory.slots(s["db"], s["chat_id"])
    missed = verify.check(llm, s["text"], previous, c)
    if not missed:
        return {"doubt": False}
    second = router.choose(s["text"], previous, llm, feedback=missed)
    second.detail, second.client = c.detail, c.client
    return {"choice": second, "doubt": bool(second.tool != "none" and verify.check(llm, s["text"], previous, second))}


def arguments(c):
    """Only the arguments the chosen calculation takes. A missing month means the latest one where one is needed."""
    month = c.month or "Nov-2026"
    ids = router.vendor_ids(c.vendor) if c.vendor else None
    return {"sales": {"month": c.month, "outlet_name": c.outlet_name, "channel": c.channel},
            "outlet_ranking": {"month": None if c.all_months else month, "channel": c.channel,
                               "metric": "orders" if c.by_orders else "net_sales", "worst": c.worst},
            "aggregator": {"name": c.aggregator or "Zomato", "month": month, "outlet_name": c.outlet_name},
            "aggregator_by_outlet": {"name": c.aggregator or "Zomato", "month": month},
            "aggregator_dues": {"name": None if c.both_aggregators else c.aggregator},
            "vendor_payables": {"overdue_only": c.overdue_only, "vendor_ids": ids, "bill_to": c.outlet_name},
            "petty_cash": {"month": c.month, "outlet_name": c.outlet_name},
            "cash_differences": {"month": c.month, "outlet_name": c.outlet_name},
            "catering_receivables": {"client": c.client}}.get(c.tool, {})


def answer(c, detail=True):
    """The reply for one filled form. Two aggregators or two outlets give two blocks."""
    if c.unsupported:
        return (f"I can't answer that: {c.unsupported.rstrip('.')}.\n"
                "If part of your question is within the data, send that part on its own.")
    if c.tool == "none":
        return "I can't answer that from this data.\n\n" + HELP
    if c.tool == "aggregator_by_outlet" and c.outlet_name:     # one outlet asked for: show that outlet
        c = c.model_copy(update={"tool": "aggregator"})
    variants = [c]
    if c.both_aggregators and c.tool in ("aggregator", "aggregator_by_outlet"):
        variants = [c.model_copy(update={"aggregator": n}) for n in ("Zomato", "Swiggy")]
    elif c.second_outlet and c.tool in ("sales", "aggregator", "petty_cash", "cash_differences", "vendor_payables"):
        variants = [c.model_copy(update={"outlet_name": n}) for n in (c.outlet_name, c.second_outlet)]
    try:
        blocks = []
        for v in variants:
            if v.vendor and v.tool == "vendor_payables" and not router.vendor_ids(v.vendor):
                return f"I can't find a vendor called '{v.vendor}' in the vendor list."
            args = arguments(v)
            blocks.append(reply.render(v.tool, args, getattr(tools, v.tool)(**args), detail))
        return "\n\n".join(blocks)
    except ValueError as e:
        return f"I can't calculate that ({e})."


def calculate(s):
    text = answer(s["choice"], s["choice"].detail)
    if s.get("doubt"):
        text += "\n\nPlease check this covers everything you asked; if not, ask one thing at a time."
    return {"reply": text}


def remember(s):
    db, chat, c = s["db"], s["chat_id"], s["choice"]
    memory.add_message(db, chat, "user", s["text"][:1000])
    memory.add_message(db, chat, "assistant", s["reply"][:1000])
    if c.tool != "none" and not c.unsupported:
        memory.save_slots(db, chat, c.model_dump(exclude={"remember"}))
    for fact in c.remember[:3]:
        memory.remember(db, chat, fact)
    old = memory.overflow(db, chat)
    if s.get("llm") is not None and len(old) >= FOLD_AT:
        talk = "\n".join(f"{r}: {t[:300]}" for _, r, t in old)
        try:
            new = s["llm"].invoke([("system", "Update the running summary. Under 100 words. Keep topics, outlets, months "
                                              "and preferences. Write no amounts or counts."),
                                   ("user", f"Summary:\n{memory.summary(db, chat) or 'none'}\n\nNew lines:\n{talk}")])
            memory.save_summary(db, chat, re.sub(r"(Rs|₹)\s?[\d,.]+", "[amount]", str(new.content)), old[-1][0])
        except Exception as e:
            print("summary failed:", type(e).__name__, flush=True)          # tried again on a later turn
    return {}


graph = StateGraph(State)
for node in (route, check_coverage, calculate, remember):
    graph.add_node(node.__name__, node)
graph.add_edge(START, "route")
graph.add_edge("route", "check_coverage")
graph.add_edge("check_coverage", "calculate")
graph.add_edge("calculate", "remember")
graph.add_edge("remember", END)
graph = graph.compile()


def respond(db, chat_id, text, llm=None):
    return graph.invoke({"db": db, "llm": llm, "chat_id": str(chat_id), "text": text})["reply"]
