# Readiness report

Checked on 2026-12-05, and the UI again on 2026-12-06 after fixes that are not yet deployed. Written by Claude Code from its own checks; "How I checked" says what was run. Live means https://webdev-121326044.onrender.com; local means a developer machine, not Render.

## 1. Live URL and how to verify it

https://webdev-121326044.onrender.com

```bash
curl -s https://webdev-121326044.onrender.com/health      # {"status":"ok","db":"ok"}
node checks/ex4.mjs                                       # reads liveUrl from course.json
```

- `/health` answered 200 with the database up. How I checked: the first command, on the live site.
- Plain http is redirected to https (301). How I checked: `curl` on `http://webdev-121326044.onrender.com/health`.
- CI (test, coverage, mcp, spec) passed on commit 7bbcec2. How I checked: the GitHub checks of that commit.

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
| Database down | `/health` 503 `{"status":"error","db":"down"}`; the page still loads; sign-in shows "Something went wrong. Please try again."; the log has the full error. a signed-in user who reloads sees that sentence and a Try again button (not yet deployed; the live version shows the sign-in form with no error) |
| Broken JSON | 400 "The request could not be read." |
| Write without signing in | 401 "Not authenticated" |
| Unknown path | 404 "Page not found" |
| Browser offline | "Unable to reach the server to load events." |
| Model unavailable | keyword results and "Smart search isn't available right now, showing keyword results" |
| Bad deploy | roll back in Render, Events. **Not rehearsed, no timing.** |

- How I checked: database down with a local container and a wrong database address, and the signed-in reload again on 2026-12-06 with the local app and an unreachable database; broken JSON and unsigned write with `POST /api/events` on the live site; the unknown path with `POST /api/notes` on the live site; offline in headless Chromium; the model row with a faked answer in the browser and the fallback tests in `tests/`.

## 4. Four states of one screen

The upcoming events list on the main page.

| State | Text on screen | Screenshot |
| --- | --- | --- |
| Loading | "Loading upcoming events..." | [loading](docs/ui/state-loading.png) |
| Content | the event card with Sign up and Save | [content](docs/ui/state-content.png) |
| Empty | "No upcoming lab events found" | [empty](docs/ui/state-empty.png) |
| Error | "Unable to reach the server to load events." | [error](docs/ui/state-error.png) |

- How I checked: local app in headless Chromium on 2026-12-06, with a delayed, a filled and an empty API answer faked in the browser, then offline and Refresh. Not repeated on the live site with a real account.

## 5. Request waterfall

Sign-in screen of the live site, signed out, cache disabled.

| Request | Slow 4G, start to end (ms) | Waits for |
| --- | --- | --- |
| `/` | 0-629 | nothing |
| `/static/style.css` | 606-1204 | the page |
| Alpine from cdn.jsdelivr.net | 609-1279 | the page |
| `/api/auth/me` | 1295-1881 | Alpine |
| `/api/auth/me` again | 1297-1870 | Alpine |

- 5 requests, 1881 ms on approximate Slow 4G; without throttling 6 requests (with a 404 favicon), 439 ms.
- The live version measured here sends `/api/auth/me` twice, because `x-init="init()"` repeated Alpine's own call of `init()`. The attribute is removed in the code, which then sends it once locally (2026-12-06); not yet deployed.
- How I checked: headless Chromium through its debugging protocol, network emulation of 562 ms latency and 180 kB/s down. This is an emulation of the F12 panel, not the panel itself. A signed-in waterfall was not measured.

## 6. Security basics checked

| Check | Result |
| --- | --- |
| https | http answers 301 to https (live) |
| A second account changing the first one's data | refused: delete 403, cancel 403, edit 403, delete room 403; cancelling another's reservation 404; unsigned 401; data unchanged |
| Admin page signed out | 303 to `/` (live) |
| Session cookie | HttpOnly, SameSite=Lax, Secure |
| Passwords | PBKDF2-SHA256, 600 000 iterations |
| Google sign-in | `state` is checked; no PKCE |
| Rate limiting | **none** |
| Security headers | no HSTS, CSP, X-Frame-Options or X-Content-Type-Options seen |

- How I checked: https, admin redirect and headers with `curl` on the live site; the second account in-process against the local test database (not the live site), once as a user and once as another organizer; cookie flags, password hashing and PKCE by reading `src/routes/auth.py`, `src/services/auth.py` and `src/clients/google_oauth.py`; rate limiting by searching `src/`.

## 7. Known gaps, ranked by risk

1. **No rate limiting.** Passwords can be guessed without limit, and any signed-in account can use up the model quota. How I checked: search of `src/`.
2. **Recovery is unproven.** No rollback was rehearsed, and I did not check that data survives a redeploy. How I checked: neither was run.
3. **The model name is out of date.** `gemini-2.5-flash` is listed as deprecated with a shutdown date of 2026-12-01 and automatic routing to `gemini-3.5-flash-lite`; the live model search was never tried. How I checked: Google's deprecations page, 2026-12-05.
4. **No security headers, and no PKCE** in Google sign-in. How I checked: section 6.
5. **A screen in the spec is missing:** "My reservations" with saved events. How I checked: read the pages.
6. **The UI fixes are not live.** Until they are merged and deployed, the live site still shows an outage as a sign-out and has the unmet items fixed on 2026-12-06. How I checked: `git log`; the fixes are not on `main`.

## 8. Model feature

Smart search turns a sentence into filters (`src/clients/gemini.py`, 10 s timeout).

- **What leaves the app:** the text the user typed, today's date and the room names are sent to Google. No email, account or event data is added, but whatever a user types is sent. Google's pricing page says free-tier content is used to improve its products. How I checked: read `_build_search_prompt` in `src/services/events.py` and the pricing page.
- **Price of one call:** about $0.0003. Estimate: an 862-character prompt is about 215 input tokens, plus an assumed 80 output tokens, at $0.30 and $2.50 per million (gemini-3.5-flash-lite, paid standard tier, https://ai.google.dev/gemini-api/docs/pricing, read 2026-12-05). Token counts were not measured, and thinking tokens would add to the output.
- **When the provider is down:** timeout, 429, other errors, a missing key and invalid output all end in the keyword fallback. Filters from the model are validated before use. How I checked: read the client and service; the fallback tests run in CI.
- **In production:** not checked. I do not know whether `GEMINI_API_KEY` is set on Render, and no live search was made.

## 9. MCP

- The MCP server is not deployed. It runs locally over stdio (`npm run mcp`) against the database its environment names. How I checked: read `mcp-server/server.py` and `package.json`.
- **Who may call it:** whoever can start the process. The four project tools act as the user of the `MCP_TOKEN` session token, through the same services as the HTTP API; without a valid token they refuse. `find_free_rooms` needs an organizer or admin. All four only read. `find_lecture` and `search_lectures`, from Exercise 1, read a local file and need no token. How I checked: read the code.
- Protocol checks passed 12/12. How I checked: `npm test`, locally. No tool was called against the production database.
- The server writes every incoming message to stderr, including tool arguments. How I checked: read `main()`.
