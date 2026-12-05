# Readiness report

Checked on 2026-12-05 and 2026-12-06. The UI fixes of 2026-12-06 are merged and deployed. Written by Claude Code from its own checks, except where it says "by hand": those are my own checks on the live site, which I reported and Claude Code did not observe; "How I checked" says what was run. Live means https://webdev-121326044.onrender.com; local means a developer machine, not Render.

## 1. Live URL and how to verify it

https://webdev-121326044.onrender.com

```bash
curl -s https://webdev-121326044.onrender.com/health      # {"status":"ok","db":"ok"}
node checks/ex4.mjs                                       # reads liveUrl from course.json
```

- `/health` answered 200 with the database up. How I checked: the first command, on the live site.
- Plain http is redirected to https (301). How I checked: `curl` on `http://webdev-121326044.onrender.com/health`.
- CI (test, coverage, mcp, spec) passed on `main` at the merge of the UI fixes (04f2144), and the live site serves those fixes. How I checked: the GitHub check runs of `main`; the live stylesheet is identical to the committed one and the live page contains the new start-up error state, 2026-12-06.
- **Checked by me on the live site:** Google sign-in with a real account, the signed-in screens, and data surviving a redeploy. How I checked: by hand; reported on 2026-12-06. The exact steps and responses are not recorded here.

## 2. Environment variables

| Variable | Required | Secret | Read in |
| --- | --- | --- | --- |
| `DATABASE_URL` | yes | yes | `src/data/db.py`, `src/data/migrate.py`, `src/env_files.py` |
| `SESSION_SECRET` | yes | yes | `src/services/auth.py` |
| `DATABASE_URL_UNPOOLED` | migrations only | yes | `src/data/migrate.py` |
| `TEST_DATABASE_URL` | tests only | yes | `tests/` |
| `PUBLIC_BASE_URL` | for Google sign-in off localhost | no | `src/clients/google_oauth.py` |
| `GOOGLE_CLIENT_ID` | for Google sign-in | no | `src/clients/google_oauth.py` |
| `GOOGLE_CLIENT_SECRET` | for Google sign-in | yes | `src/clients/google_oauth.py` |
| `GEMINI_API_KEY` | no, search falls back | yes | `src/clients/gemini.py` |
| `MODEL_NAME` | no | no | `src/clients/gemini.py` |
| `MCP_TOKEN` | MCP server only | yes | `mcp-server/server.py` |
| `PORT` | no, 8000 by default | no | `Dockerfile` |

- The app refuses to start without `DATABASE_URL` or `SESSION_SECRET`. How I checked: read `REQUIRED_VARIABLES` in `src/main.py`; it is covered by the test suite in CI.
- On Render, the database address, `PUBLIC_BASE_URL` and a Google client ID are set. How I checked: live `/health` is ok, and `/api/auth/google/login` redirects to Google with a client ID and the redirect address `https://webdev-121326044.onrender.com/api/auth/google/callback`. I did not see the Render dashboard, so the other values there are unchecked.
- Only `.env.example` is tracked, and a history search found no Google key, Google client secret or Neon password. How I checked: `git ls-files`, and a count of three key patterns over `git log -p --all` (0 matches).

## 3. What happens when things fail

| Failure | What happens |
| --- | --- |
| Database down | `/health` 503 `{"status":"error","db":"down"}`; the page still loads; sign-in shows "Something went wrong. Please try again."; the log has the full error. a signed-in user who reloads sees that sentence and a Try again button |
| Broken JSON | 400 "The request could not be read." |
| Write without signing in | 401 "Not authenticated" |
| Unknown path | 404 "Page not found" |
| Browser offline | "Unable to reach the server to load events." |
| Model unavailable | keyword results and "Smart search isn't available right now, showing keyword results" |
| Bad deploy | roll back in Render, Events. Rehearsed; the time it took is not recorded here. |

- How I checked: database down with a local container and a wrong database address, and the signed-in reload again on 2026-12-06 with the local app and an unreachable database (I also checked the outage and the rollback by hand; reported on 2026-12-06); broken JSON and unsigned write with `POST /api/events` on the live site; the unknown path with `POST /api/notes` on the live site; offline in headless Chromium; the model row with a faked answer in the browser and the fallback tests in `tests/`.

## 4. Four states of one screen

The upcoming events list on the main page.

| State | Text on screen | Screenshot |
| --- | --- | --- |
| Loading | "Loading upcoming events..." | [loading](docs/ui/state-loading.png) |
| Content | the event card with Sign up and Save | [content](docs/ui/state-content.png) |
| Empty | "No upcoming lab events found" | [empty](docs/ui/state-empty.png) |
| Error | "Unable to reach the server to load events." | [error](docs/ui/state-error.png) |

- How I checked: local app in headless Chromium on 2026-12-06, with a delayed, a filled and an empty API answer faked in the browser, then offline and Refresh. I also checked the four states by hand on the live site; reported on 2026-12-06.

## 5. Request waterfall

Sign-in screen of the live site, signed out, cache disabled, after the UI fixes were deployed.

| Request | Slow 4G, start to end (ms) | Waits for |
| --- | --- | --- |
| `/` | 0-624 | nothing |
| `/static/style.css` | 583-1183 | the page |
| Alpine from cdn.jsdelivr.net | 583-1249 | the page |
| `/api/auth/me` | 1264-1832 | Alpine |

- 4 requests, 1832 ms on approximate Slow 4G; without throttling 5 requests (with a 404 favicon), 229 ms.
- The earlier version sent `/api/auth/me` twice (5 requests, 1881 ms on 2026-12-05), because `x-init="init()"` repeated Alpine's own call of `init()`. It is now sent once.
- How I checked: headless Chromium through its debugging protocol, network emulation of 562 ms latency and 180 kB/s down, 2026-12-06. This is an emulation of the F12 panel, not the panel itself. A signed-in waterfall was checked by hand; its numbers are not recorded here.

## 6. Security basics checked

| Check | Result |
| --- | --- |
| https | http answers 301 to https (live) |
| A second account changing the first one's data | refused: delete 403, cancel 403, edit 403, delete room 403; cancelling another's reservation 404; unsigned 401; data unchanged |
| Admin page signed out | 303 to `/` (live) |
| Session cookie | HttpOnly, SameSite=Lax, Secure |
| Passwords | PBKDF2-SHA256, 600 000 iterations |
| Google sign-in | `state` is checked; no PKCE |
| Rate limiting | **none**: 30 wrong passwords in a row were each answered 401 |
| Sign-out | **removes the cookie only**: a copy of the old token still works (7 day lifetime) |
| Validation errors | **repeat what was sent**, a submitted password included, back to the sender |
| Server log | **the access log holds the search text** (it is in the query string) |
| Blocked organizer | **can still list free rooms** |
| Security headers | no HSTS, CSP, X-Frame-Options or X-Content-Type-Options seen |

- How I checked: https, admin redirect and headers with `curl` on the live site; the second account in-process against the local test database (not the live site), once as a user and once as another organizer; cookie flags, password hashing and PKCE by reading `src/routes/auth.py`, `src/services/auth.py` and `src/clients/google_oauth.py`; rate limiting by searching `src/`. I also repeated the second-account test by hand on the live site; reported on 2026-12-06. The sign-out, wrong-password, validation, blocked-organizer and log rows were reproduced locally on 2026-12-06 with fake data or no database; the headers were also checked that way.

## 7. Known gaps, ranked by risk

1. **Sign-out does not end the session.** Whoever holds a copy of the cookie stays signed in until it expires. How I checked: local run, the old token got 200 after sign-out.
2. **No rate limiting.** Passwords can be guessed without limit, and any signed-in account can use up the model quota. How I checked: 30 wrong passwords locally, and a search of `src/`.
3. **The model name is out of date.** `gemini-2.5-flash` is listed as deprecated with a shutdown date of 2026-12-01 and automatic routing to `gemini-3.5-flash-lite`; the code still defaults to the old name. How I checked: Google's deprecations page, 2026-12-05.
4. **Private text goes further than needed:** search text is written to the access log, and a validation error repeats a password to its sender. How I checked: section 6.
5. **A blocked organizer can list free rooms.** How I checked: section 6.
6. **No security headers, and no PKCE** in Google sign-in. How I checked: section 6.
7. **A screen in the spec is missing:** "My reservations" with saved events. How I checked: read the pages.

## 8. Model feature

Smart search turns a sentence into filters (`src/clients/gemini.py`, 10 s timeout).

- **What leaves the app:** the text the user typed, today's date and the room names are sent to Google. No email, account or event data is added, but whatever a user types is sent. Google's pricing page says free-tier content is used to improve its products. How I checked: read `_build_search_prompt` in `src/services/events.py` and the pricing page.
- **What stays behind:** the search text is part of the query string, so it appears in the server's access log. How I checked: local run, 2026-12-06.
- **Price of one call:** about $0.0003. Estimate: an 862-character prompt is about 215 input tokens, plus an assumed 80 output tokens, at $0.30 and $2.50 per million (gemini-3.5-flash-lite, paid standard tier, https://ai.google.dev/gemini-api/docs/pricing, read 2026-12-05). Token counts were not measured, and thinking tokens would add to the output.
- **When the provider is down:** timeout, 429, other errors, a missing key and invalid output all end in the keyword fallback. Filters from the model are validated before use. How I checked: read the client and service; the fallback tests run in CI.
- **In production:** I checked the search on the live site by hand; reported on 2026-12-06. Whether it answered with smart filters or the keyword fallback is not recorded here.

## 9. MCP

- The MCP server is not deployed. It runs locally over stdio (`npm run mcp`) against the database its environment names. How I checked: read `mcp-server/server.py` and `package.json`.
- **Who may call it:** whoever can start the process. The four project tools act as the user of the `MCP_TOKEN` session token, through the same services as the HTTP API; without a valid token they refuse. `find_free_rooms` needs an organizer or admin. All four only read. `find_lecture` and `search_lectures`, from Exercise 1, read a local file and need no token. How I checked: read the code.
- Protocol checks passed 12/12. How I checked: `npm test`, locally. No tool was called against the production database.
- The server writes every incoming message to stderr, including tool arguments. How I checked: read `main()`.
