"""End to end without any key or network: a fake Telegram, keyword routing and a fake model."""
import re
import unittest
from unittest import mock

from app import agent, bot, memory, router, verify

ZOMATO = "How much did Zomato pay us in October, and does it match our sales?"
VENDORS = "Which vendors haven't we paid, and how much do we owe them?"
BEST = "Which outlet did best last month?"


class Chat:
    def __init__(self):
        self.db, self.sent = memory.connect(":memory:"), []
        bot.recent.clear()

    def api(self, method, files=None, **params):
        self.sent.append((method, params, files))

    def say(self, text=None, chat=1, llm=None, **extra):
        self.sent = []
        message = {"chat": {"id": chat}, **({"text": text} if text else {}), **extra}
        bot.handle({"message": message}, self.db, self.api, lambda _: b"audio", llm=llm,
                   transcribe=lambda _: BEST)
        return "\n".join(p.get("text", "") for _, p, _ in self.sent)


class Questions(unittest.TestCase):
    def setUp(self):
        self.chat = Chat()

    def test_the_three_sample_questions(self):
        self.assertIn("Zomato paid Rs 23,00,066.65 in Oct-2026", self.chat.say(ZOMATO))
        self.assertIn("Unpaid: Rs 42,11,215.50 to 41 vendors on 68 bills", self.chat.say(VENDORS))
        self.assertIn("Best outlet in Nov-2026 by net sales: Koramangala, Rs 24,01,319", self.chat.say(BEST))

    def test_every_answer_names_its_source(self):
        for q in (ZOMATO, VENDORS, BEST, "Compare Zomato payouts to sales for each outlet in October",
                  "Which vendors are overdue?", "What happens to cash if we pay them all this week?",
                  "What do catering clients owe us?", "petty cash in Whitefield in November",
                  "cash mismatch in October", "any messy data?", "net sales for HSR in September"):
            self.assertIn("Source:", self.chat.say(q), q)

    def test_follow_ups_keep_the_topic(self):
        self.chat.say(ZOMATO)
        self.assertIn("in Oct-2026 (Indiranagar)", self.chat.say("and for Indiranagar?"))
        self.assertIn("in Nov-2026 (Indiranagar)", self.chat.say("what about November?"))

    def test_chats_do_not_share_memory(self):
        self.chat.say(ZOMATO, chat=1)
        self.assertIn("can't answer", self.chat.say("and for Indiranagar?", chat=2))

    def test_unknown_question_is_not_guessed(self):
        reply = self.chat.say("what is the weather today")
        self.assertIn("can't answer", reply)

    def test_voice_note_shows_what_was_heard(self):
        reply = self.chat.say(voice={"file_id": "x", "duration": 4})
        self.assertIn(f"Heard: {BEST}", reply)
        self.assertIn("Koramangala", reply)

    def test_pdf(self):
        self.assertIn("Ask a question first", self.chat.say("pdf"))
        self.chat.say(VENDORS)
        self.chat.say("send me that as a pdf")
        (method, _, files), = self.chat.sent
        self.assertEqual(method, "sendDocument")
        self.assertTrue(files["document"][1].startswith(b"%PDF"))

    def test_several_questions_in_one_message(self):
        reply = self.chat.say(f"{ZOMATO}\nand for Indiranagar?\n{VENDORS}\n{BEST}\nsend me that as pdf")
        for part in ("Rs 23,00,066.65", "(Indiranagar)", "Unpaid: Rs 42,11,215.50", "Best outlet in Nov-2026"):
            self.assertIn(part, reply)
        self.assertEqual(self.chat.sent[-1][0], "sendDocument")

    def test_short_answer_unless_more_is_asked(self):
        short = self.chat.say("How much did Zomato pay us in October month?")
        self.assertIn("Rs 23,00,066.65", short)
        self.assertNotIn("commission", short)
        self.assertLess(len(short.splitlines()), 6)
        full = self.chat.say("details")
        self.assertIn("commission", full)
        self.assertNotIn("2. Indiranagar", self.chat.say(BEST))
        self.assertIn("2. Indiranagar", self.chat.say("show me the full ranking"))
        self.assertNotIn("overdue", self.chat.say("what is our bank balance?").lower())

    def test_rate_limit(self):
        for _ in range(bot.PER_MINUTE):
            self.chat.say("/help")
        self.assertIn("wait a minute", self.chat.say("/help"))


class Model(unittest.TestCase):
    def test_model_only_picks_the_calculation(self):
        llm = mock.Mock()
        llm.with_structured_output.return_value.invoke.return_value = router.Choice(
            tool="outlet_ranking", month="Oct-2026", remember=["Show lakhs"])
        chat = Chat()
        self.assertIn("Best outlet in Oct-2026 by net sales: Koramangala", chat.say("kaun sa best tha", llm=llm))
        self.assertEqual([t for _, t in memory.facts(chat.db, 1)], ["Show lakhs"])

    def test_keywords_take_over_when_the_model_fails(self):
        llm = mock.Mock()
        llm.with_structured_output.side_effect = RuntimeError("down")
        self.assertIn("Koramangala", Chat().say(BEST, llm=llm))

    def test_summary_drops_amounts(self):
        llm = mock.Mock()
        llm.with_structured_output.return_value.invoke.return_value = router.Choice(tool="cash_position")
        llm.invoke.return_value = mock.Mock(content="Asked about cash, balance Rs 1,91,65,031.95.")
        chat = Chat()
        for _ in range(12):
            chat.say("bank balance", llm=llm)
        self.assertEqual(memory.summary(chat.db, 1), "Asked about cash, balance [amount]")


class Numbers(unittest.TestCase):
    def test_every_amount_in_a_reply_comes_from_the_calculation(self):
        """Indian grouping is checked, and no amount appears that the calculation did not return."""
        from decimal import Decimal
        from app import reply, tools
        self.assertEqual([reply.rs(v) for v in map(Decimal, ("0", "999", "-1234.5", "19165031.95"))],
                         ["Rs 0", "Rs 999", "-Rs 1,234.50", "Rs 1,91,65,031.95"])
        for name, args in (("cash_position", {}), ("vendor_payables", {"overdue_only": True}),
                           ("aggregator", {"name": "Swiggy", "month": "Sep-2026"})):
            result = getattr(tools, name)(**args)
            known = {reply.rs(v) for row in [result["facts"], *result["rows"]] for v in row.values()
                     if type(v).__name__ == "Decimal"}
            body = reply.TEMPLATES[name](result, args)
            for amount in re.findall(r"-?Rs [\d,]*\d(?:\.\d\d)?", "\n".join(body)):
                self.assertIn(amount, known, name)


class EdgeCases(unittest.TestCase):
    def test_named_catering_client_only(self):
        reply = Chat().say("Infynet ne kitna dena hai catering ka?")
        self.assertIn("Infynet Systems India: outstanding Rs 5,46,296.10 on 5 invoices; Rs 1,10,250 is past due", reply)
        self.assertNotIn("Indus Valley", reply)

    def test_worst_cash_shortage_names_the_outlet(self):
        reply = Chat().say("Which outlet had the worst cash shortage last month?")
        self.assertIn("Largest cash shortage: Electronic City, Rs 10,067 short.", reply)

    def test_every_missing_thing_is_named(self):
        reply = Chat().say("What were sales in December? Also how many 5-star ratings did we get?")
        self.assertIn("September to November", reply)
        self.assertIn("no ratings", reply)

    def test_cash_what_if_gives_the_balance_even_if_the_model_picks_vendors(self):
        llm = mock.Mock()
        llm.with_structured_output.return_value.invoke.return_value = router.Choice(tool="vendor_payables")
        reply = Chat().say("Which vendors are overdue, and what happens to cash if we pay them all this week?", llm=llm)
        for part in ("Rs 1,91,65,031.95", "Rs 1,73,04,949.25", "Amma Meat Suppliers"):
            self.assertIn(part, reply)

    def test_cash_shortage_does_not_depend_on_the_model(self):
        llm = mock.Mock()
        llm.with_structured_output.return_value.invoke.return_value = router.Choice(unsupported="no such data")
        reply = Chat().say("Which outlet had the worst cash shortage last month?", llm=llm)
        self.assertIn("Electronic City, Rs 10,067 short", reply)

    def test_verifier_reroutes_and_never_blocks(self):
        llm = mock.Mock()
        first, second = router.Choice(tool="sales"), router.Choice(tool="outlet_ranking", month="Nov-2026")
        llm.with_structured_output.return_value.invoke.side_effect = [
            first, verify.Check(covered=False, missed="best outlet"), second, verify.Check()]
        reply = Chat().say(BEST, llm=llm)
        self.assertIn("Koramangala", reply)
        self.assertNotIn("Please check", reply)


class ReviewFindings(unittest.TestCase):
    """A detail in the question is either applied or the bot says it can't; it is never silently dropped."""
    def ask(self, *questions):
        chat = Chat()
        return [chat.say(q) for q in questions][-1]

    def has(self, reply, *parts):
        for part in parts:
            self.assertIn(part, reply)

    def test_vendor_and_location(self):
        self.has(self.ask("Is Malnad Oil Mills overdue?"), "to 1 vendors", "Vendors matched: Malnad")
        self.has(self.ask("how much do we owe Om Sai Engineering?"), "Vendors matched: Om Sai Engineering")
        self.has(self.ask("Overdue vendors for Indiranagar"), "Overdue billed to Indiranagar")
        self.has(self.ask("How much do we owe Metro Cash and Carry?"), "can't find a vendor")

    def test_follow_up_keeps_outlet_and_month(self):
        self.has(self.ask("Koramangala Zomato payout in October", "now Swiggy payout"),
                 "Swiggy paid", "in Oct-2026 (Koramangala)")
        self.has(self.ask("Indiranagar sales in October", "Zomato payout?"), "in Oct-2026 (Indiranagar)")

    def test_outside_the_data_is_refused(self):
        for q in ("What did Zomato pay us in December?", "Sales in Mumbai outlet", "sales yesterday",
                  "sales on 15 Oct", "orders in 2025", "How much GST do we owe?",
                  "What is Koramangala's bank balance?", "How much did we pay vendors in October?"):
            reply = self.ask(q)
            self.assertIn("can't", reply, q)
            self.assertNotIn("Rs ", reply, q)

    def test_payouts_not_yet_received(self):
        for q in ("How much is pending from Swiggy and Zomato?", "Which payouts were not received?",
                  "How much do Swiggy and Zomato owe us?"):
            self.has(self.ask(q), "Rs 11,18,173.11")

    def test_ranking_options(self):
        self.has(self.ask("Which outlet did worst in October?"), "Lowest outlet", "Electronic City")
        self.has(self.ask("best outlet last month by orders"), "by orders")
        self.has(self.ask("best outlet on Zomato last month"), "on Zomato")
        self.has(self.ask("best outlet overall"), "Sep to Nov 2026")
        self.has(self.ask("Which outlet has the biggest Zomato gap?"), "Biggest Zomato gap")

    def test_two_of_something(self):
        self.has(self.ask("Zomato vs Swiggy payouts in October"), "Zomato paid", "Swiggy paid")
        self.has(self.ask("Sales in Koramangala and Indiranagar"), "Koramangala,", "Indiranagar,")

    def test_catering_and_gstin(self):
        self.has(self.ask("Catering sales in October"), "Catering, Oct-2026: net sales Rs 11,66,422")
        self.has(self.ask("What's the catering outstanding?"), "Catering clients: outstanding")
        self.has(self.ask("Bills without GSTIN"), "no GSTIN")


if __name__ == "__main__":
    unittest.main()
