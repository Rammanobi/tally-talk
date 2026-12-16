# tally-talk: ask your restaurant's books a question

Restaurant owners and finance heads should not have to dig through a dashboard. They ask in Telegram, by text or
voice note, and get the answer built at that moment, with its source.

**Live bot:** [t.me/tally_talk_rmn_bot](https://t.me/tally_talk_rmn_bot) (open it, press Start, ask)

The data in `data/` is a snapshot of the dummy data set supplied with the assignment
(Namma Oota Kitchens, 1 Sep to 30 Nov 2026).

## Check it in two minutes

| Ask the bot | Expected answer | Where to verify |
|---|---|---|
| How much did Zomato pay us in October, and does it match our sales? | Rs 23,00,066.65 received against Rs 24,20,192.77 expected; October net sales Rs 28,83,611 | Aggregator payouts, Summary |
| Which vendors haven't we paid, and how much do we owe them? | Rs 42,11,215.50 to 41 vendors | Vendor payables, Summary |
| Which outlet did best last month? | Koramangala, Rs 24,01,319 | Summary |
| Compare Zomato payouts to sales for each outlet in October. Which gap is biggest? | Whitefield, Rs 1,78,222.27 | Aggregator payouts |
| Which vendors are overdue, and what happens to cash if we pay them all this week? | Rs 18,60,082.70 overdue; bank goes from Rs 1,91,65,031.95 to Rs 1,73,04,949.25 | Purchase invoices, Bank statement |

Then try a follow-up (`and for Indiranagar?`), a voice note, `send me that as pdf`, and something the data cannot
answer (`What did Zomato pay us in December?`).

## 1. It works, and every number matches the sheet

- **The AI never writes a number.** It only chooses which calculation to run. Python computes every figure with exact
  decimal arithmetic, and fixed templates write the reply.
- **Every answer names the tabs it came from**, with sheet row ranges for sales totals and payouts.
- **It refuses rather than guesses.** Dates outside the data, single days, unknown places and figures it does not
  calculate get a plain "I can't answer that".
- **Automated tests** (`python -m unittest`, no keys needed) check that:
  - net sales by outlet and by channel match the Summary tab, to the rupee;
  - open balances match the Summary tab;
  - every vendor's outstanding and overdue amounts match the Vendor payables tab;
  - every aggregator settlement matches daily sales on orders, order value, commission and penalties;
  - amounts in replies are ones the calculation returned.

## 2. What we added on top

- **A verifier step** checks that nothing in the question was ignored; it never touches a number.
- **Answers only what was asked**; send `details` for the breakdown behind it.
- **Voice notes**, transcribed with Whisper; the bot shows what it heard before answering.
- **Follow-up questions** that keep the topic, month and outlet.
- **Several questions in one message**, one per line.
- **PDF** of an answer on request.
- **Harder questions:** payouts not yet received, outlet by outlet gaps, cash after paying vendors, worst outlet,
  ranking by orders, petty cash, cash and UPI mismatches, catering dues.
- **Messy data handled and reported:** outlet names spelled several ways, vendor names that differ between bills, four
  date formats, dashes and bracketed negatives. Ask `any messy data?`.
- **Keeps answering if the AI model fails:** common questions fall back to keyword routing.
- **Safe for a public link:** each chat has its own memory, with limits on message rate and voice note length.

## Architecture

```mermaid
flowchart TB
    U([Owner or finance head]) -->|text or voice| T["Telegram bot"]
    T -->|voice only| S["Speech to text: Whisper on Groq"]
    T --> R["Router: DeepSeek picks the calculation"]
    S --> R
    M[("Memory per chat, SQLite")] <--> R
    R --> C["Python calculations"]
    D[("Sheet snapshot")] --> C
    C --> W["Templates write the reply with sources"]
    W --> O["Telegram reply or PDF"]
    O --> U
```

The flow for each question is a LangGraph graph: **route, verify, calculate, remember**.

### Memory design

| Layer | What it holds |
|---|---|
| Question context | Topic, month and outlet of the last question, never figures, so follow-ups are recalculated |
| Sliding window | The latest 12 messages; older ones move into the summary |
| Rolling summary | A short note on earlier talk, with amounts stripped out |
| Saved preferences | What the user asks it to keep; `/memory` lists them, `/forget` removes them |
| Isolation | Everything is stored per chat; text that looks like a password or key is not saved |

## Assumptions

- The data ends on 30 Nov 2026, so "last month" is November and dues are counted as of that day.
- "Paid in October" means payouts dated in October; October's own sales are shown beside it.
- "Did best" means highest net sales, excluding GST.
- A bill due on the as-of date is not yet overdue.
- The bot reads a snapshot of the sheet, not the live sheet.

## Limitations

- Questions outside the listed topics are declined.
- Memory resets when the hosted bot is redeployed.

## Run it yourself

Needs Python 3.11 or newer.

    pip install -r requirements.txt
    copy .env.example .env        (then add your keys)
    python -m app.bot

`TELEGRAM_BOT_TOKEN` is required. The AI key can be DeepSeek, Gemini or OpenAI. Voice notes need a Groq, OpenAI or
Gemini key. The live bot runs on Railway with the start command `python -m app.bot`.

## How I build

I follow the same five steps for anything I build: brief, plan, slice, test each slice, report.

```mermaid
flowchart LR
    A["1. Brief<br/>what, for whom, the rules"] --> B["2. Plan<br/>architecture and data flow"]
    B --> C["3. Slice<br/>small pieces, one at a time"]
    C --> D["4. Test<br/>tests and edge cases per slice"]
    D --> E["5. Report<br/>what passed, what did not"]
    E -->|next slice| C
```

## How it was built

I designed the solution: the product idea, the architecture and the memory design pattern, building on the chat memory
and Telegram polling from my earlier bot. I used **Claude Code** as an agentic coding partner, to help architect,
implement, test and review it under my direction. Parallel Claude agents audited the data, computed reference answers
and reviewed the code.

See [docs/PLAN.md](docs/PLAN.md) for the build plan.
