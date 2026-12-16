# tally-talk

Ask a restaurant chain's books a question in Telegram, by text or voice note. Python calculates every number;
the AI model only chooses which calculation to run. The data in `data/` is the dummy set supplied with the assignment.

## Run

    pip install -r requirements.txt
    copy .env.example .env        (then put your bot token in it)
    python -m app.bot

The AI key can be DeepSeek, Gemini or OpenAI. Without one the bot still answers common questions by
keywords. Voice notes need a Gemini, Groq or OpenAI key (DeepSeek has no speech to text here).

## How the numbers are checked

    python -m unittest

The tests compare the calculations with the totals the sheet computes itself (Summary and Vendor payables tabs),
check each aggregator settlement against daily sales, and check that replies show only calculated amounts.

## Assumptions

- The data ends on 30 Nov 2026, so "last month" is November and dues are counted as of that day.
- "Paid in October" means payouts dated in October; October's own sales are shown beside it.
- "Did best" means highest net sales, excluding GST.

## Built with

Claude Code (AI coding tool) wrote the code with the author, who directed the design. The chat memory and Telegram
polling are reused from the author's earlier bot.

See [docs/PLAN.md](docs/PLAN.md) for the plan.
