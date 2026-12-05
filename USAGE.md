# Usage

One row per agent session. In Gemini CLI, type `/stats` before you quit and copy the input and output tokens. Copilot shows credits instead of tokens: write those in the credits column. The free tier charges nothing, so record what the session **would cost at the provider's published list price**, and note once below the table which price list you used. Leave the cost empty for rows that only show credits.

| Date | Tool | Input tokens | Output tokens | Credits (if no tokens) | List-price cost |
|---|---|---|---|---|---|
| 2026-10-14 | Gemini CLI, gemini-3.5-flash-lite (utility router + summarizer) | 3,277 | 34 | | $0.001 |
| 2026-10-14 | Gemini CLI, gemini-3.8-flash (main), same session | 25,041 | 46 | | $0.019 |
| 2026-11-10 | Gemini CLI, gemini-3.8-flash (main), Slice 1 plan and build | 7,841,810 (7,424,791 from cache) | 33,391 | | $0.995 |
| 2026-11-10 | Gemini CLI, gemini-3.5-flash-lite (utility router + summarizer), same session | 12,921 | 259 | | $0.005 |
| 2026-11-10 | Gemini CLI, gemini-3-flash-preview (loop detector), same session | 22,653 | 233 | | $0.012 |
| 2026-11-23 | Gemini CLI, gemini-3.8-flash (main), Slice 2 plan and step 1 | 2,087,801 (1,827,481 from cache) | 9,162 | | $0.367 |
| 2026-11-23 | Gemini CLI, gemini-3.5-flash-lite (utility router + summarizer), same session | 20,860 | 301 | | $0.007 |
| 2026-12-04 | Gemini CLI, gemini-3.8-flash (main), MCP tools and AI search (one session, 2026-12-03 to 2026-12-04) | 29,545,153 (7,885,332 from cache) | 29,752 | | $16.948 |
| 2026-12-04 | Gemini CLI, gemini-3.1-pro-preview (main), same session | 1,721,260 (1,291,756 from cache) | 2,316 | | $1.145 |
| 2026-12-04 | Gemini CLI, gemini-3.5-flash-lite (utility router), same session | 8,623 | 199 | | $0.003 |
| 2026-12-04 | Gemini CLI, gemini-3.8-flash (main), second `/stats` of the same session id | 33,030,999 (22,300,842 from cache) | 70,904 | | $9.986 |
| 2026-12-04 | Gemini CLI, gemini-3.5-flash-lite (utility router + summarizer), second `/stats` | 52,019 | 1,046 | | $0.018 |
| 2026-12-04 | Gemini CLI, gemini-3-flash-preview (loop detector), second `/stats` | 6,435 | 120 | | $0.004 |
| 2026-12-05 to 2026-12-06 | Claude Code, claude-sonnet-5-5 (main), Exercise 4, UI fixes and review, one session, up to this documentation update | 30,876,582 (30,313,205 from cache) | 199,316 | | $7.28 |
| 2026-12-05 to 2026-12-06 | Claude Code, claude-haiku-5-5 (web page reading subagents), same session | 502,443 (237,199 from cache) | 41,253 | | $0.056 |

Prices used: Gemini Developer API, paid standard tier (ai.google.dev/gemini-api/docs/pricing, 2026-10-14): Gemini 3.8 Flash $0.75 input / $3.75 output per 1M tokens (introductory rate until 2026-12-31), Gemini 3.5 Flash-Lite $0.30 / $2.50; output includes thinking tokens.

For the 2026-11-10 rows (aistudio.google.com/docs/pricing, read 2026-11-11):
- Prices per 1M tokens, input / cached input / output:
  - Gemini 3.8 Flash: $0.75 / $0.075 / $3.75 (until 2026-12-31).
  - Gemini 3.5 Flash-Lite: $0.30 / $0.03 / $2.50.
  - Gemini 3 Flash Preview: $0.50 / $0.05 / $3.00.
- I assumed the cache reads are part of the input tokens `/stats` shows. So the main row is 417,019 tokens at the input price plus 7,424,791 at the cached price.
- I assumed the cache was the automatic (implicit) kind, so no cache storage price is added.

The 2026-11-23 rows use the same prices and assumptions as the 2026-11-10 rows.

For the 2026-12-04 rows (aistudio.google.com/docs/pricing, read 2026-12-04, paid standard tier, per 1M tokens, input / cached input / output):
- Gemini 3.8 Flash: $0.75 / $0.075 / $3.75 through 2026-12-31 (it doubles from 2027-01-01). 21,659,821 uncached input tokens, 7,885,332 cached and 29,752 output tokens: $16.245 + $0.591 + $0.112.
- Gemini 3.5 Flash-Lite: $0.30 / $0.03 / $2.50.
- Gemini 3.1 Pro Preview, not in the earlier price lists: $2.00 / $0.20 / $12.00 for prompts up to 200k tokens and $4.00 / $0.40 / $18.00 above. `/stats` does not show the size of each request, so I used the lower prices; if every request was above 200k the row would be about $2.28.
- I made the same assumptions as for the earlier rows: the cache reads are part of the input tokens `/stats` shows, and the cache is the automatic kind, so no storage price is added.
- Gemini 3 Flash Preview: $0.50 / $0.05 / $3.00, from the 2026-11-10 list above; I did not read that page again. In the second `/stats`, `gemini-3.1-pro-preview` shows one request and 0 tokens, so it has no row.
- I have two `/stats` outputs with the same session id (089f6260…): the first after 97 tool calls, 14 hours of wall time and +711 -47 lines, the second at exit after 209 tool calls, 47 hours of wall time and +2182 -94 lines. Their counters do not overlap (the second has 227 requests on 3.8 Flash against 97, and no 3.1 Pro tokens against 1.72M), so I added both. Together they cover the MCP tools and the AI search, 28.1 dollars at list price. If the second output turns out to include the first, the total is too high by the first three rows.

Claude Code rows: counted from the session transcript and priced at the list prices on https://platform.claude.com/docs/en/about-claude/pricing, read 2026-12-06 (cache writes and reads at their own rates).
