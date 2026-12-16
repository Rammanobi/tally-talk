# Brief and plan

## Brief

An owner or finance head asks a question in Telegram, by text or voice note, and gets the answer built at that
moment from the restaurant data, with its source. PDF on request.

**Rules**
- Python calculates every number. The AI model only picks the calculation and words the reply.
- A reply containing a figure that the calculation did not return is blocked and replaced by a fixed reply.
- Memory keeps what was asked (topic, month, outlet), never figures. Figures are recalculated each time.
- Every answer names the data it came from and the date it is correct to (30 Nov 2026).

**Deadline:** Fri 18 Dec 2026, 9:00 AM IST.

## Slices

| # | Slice | Done when | Needs from owner |
|---|---|---|---|
| 1 | Data and calculations | Tests match the sheet's own totals | Nothing |
| 2 | Telegram bot, text | The three sample questions are answered in Telegram | Bot token |
| 3 | AI model and number guard | Free-worded questions pick the right calculation | AI model API key |
| 4 | Memory and follow-ups | "And for Indiranagar?" works | Nothing |
| 5 | Voice notes | A spoken question is answered | Nothing new |
| 6 | PDF, what-if, data warnings | Bonus questions answered | Nothing |
| 7 | Hosting, README, recording, submit | Live link works from another phone | Hosting account, recording |

Each slice is built, tested and reported before the next starts.

## Reused from the earlier memory bot

| Part | Decision |
|---|---|
| Telegram long polling, retry, saved offset, long-message split | Keep (slice 2) |
| 12-message window, rolling summary, saved preferences, `/memory`, `/forget` | Keep (slice 4) |
| Secret filter | Keep (slice 4) |
| LangGraph answer then summarise flow | Keep and extend (slices 3 and 4) |
| Owner-only lock | Change: reviewers must be able to try it, so each chat is isolated instead |
| Job fetching, posters, approve buttons, bulk-delete confirmation, paid evals | Leave out |
