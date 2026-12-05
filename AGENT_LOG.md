# Agent log

One entry per agent session, newest at the bottom. Be honest: what went wrong is the useful part.

<!-- Copy this block for each session:

## YYYY-MM-DD · <short title>
- Goal:
- Delegated:
- Checkpoints:
- Went wrong:
- Changed by hand:

-->

## 2026-10-14 · Exercise 1 MCP server
- Goal: work through Exercise 1, steps 1–10, in file`mcp-server/server.py`.
- Delegated: Claude Code recorded the step 8 transcript, pointed `.gemini/settings.json` and `.vscode/mcp.json` at `server.py`, created `package.json` with the `mcp` script, ran the description experiment and filled in the practice copy's logs.
- Checkpoints: the step's own test commands after every step; the real self-check (`node mcp-server/check.mjs -- npm run --silent mcp`) at 12/12;.
- Went wrong: Gemini 2.5 Flash is no longer available to new users, and Gemini 3.8 Flash kept answering 503 "high demand" and then hit the free daily quota after one successful run, so I paied to finish the experiment; a review found inputs that still crash the server (a `tools/call` without `params` or `name`, `"arguments": null`, a non-string `query`), and they are not fixed yet.
- Changed by hand: 

## 2026-10-14 · Gemini CLI explains the protocol
- Goal: understand each part of the protocol with the exercise's prompts: reading stdin line by line and logging to stderr, `initialize` and `notifications/initialized`, `tools/list` and its JSON Schema, the shape of a `tools/call` result, and tool errors versus protocol errors.
- Delegated: explanations only; every prompt told Gemini not to write the code.
- Checkpoints: Gemini wrote no files; the self-check still passes 12/12.
- Went wrong: I used the prompts as written, so they asked about Node.js (`readline`, `console.error`, `readFileSync`) although my server is in Python; in the last prompt I left the `<paste it here>` placeholder instead of my `handle` function, so Gemini searched the folder itself and read `check.mjs`, `messages.jsonl` and the README but never `server.py`, and explained the expected replies instead of reviewing my handler.
- Changed by hand: nothing, the session produced explanations and no code.

## 2026-10-14 · Gemini CLI: connecting the server and the description experiment
- Goal: step 9: check that Gemini loads both tools, ask "What does lecture 7 cover?" without naming a tool, record the usage, and compare a vaguer and a much more precise `find_lecture` description.
- Delegated: the tool choice; Gemini decided which tool to call and I allowed each call.
- Checkpoints: `/mcp` showed `my-project` with 2 tools; `/mcp desc` showed which description was really loaded; Gemini's local session logs showed which tool each run called.
- Went wrong: at first I edited the description and asked the same question four more times in the same session; `/mcp` does not restart the server, so Gemini still had the original description, and with the answer already in the conversation it once answered from memory, once read `lectures.json` and `course.json` directly, and once read the self-check files before calling the tool; none of that measured the description, so I redid both runs with `/quit` and a fresh session each time. I also quit the vague-description session without running `/stats`, so `USAGE.md` only has the first session.
- Changed by hand: the `find_lecture` description in `server.py` between runs; the precise description stayed in.

## 2026-10-14 · Claude Code: step 9 write-up and step 10
- Goal: understand what step 9 asks, tell which Gemini runs were valid, and finish the README, `USAGE.md` and this log.
- Delegated: reading Gemini's session logs to see which runs were fresh sessions and which tool each one called; the Gemini rows and price note in `USAGE.md`; "How to start it" and "The description experiment" in `mcp-server/README.md`; a code block around my transcript; this log.
- Checkpoints: I ran every Gemini session myself and pasted the output; the self-check passed 12/12 with both `python3 mcp-server/server.py` and `npm run --silent mcp`; no commit or push by the agent.
- Went wrong: Claude added at first wrote the two models' tokens as one summed row, which I had split into one row per model.
- Changed by hand: ran the step 8 session and pasted the transcript; changed the `mcp` script in `package.json` from `python` to `python3`.

## 2026-11-10 · Gemini CLI: plan and build Slice 1
- Goal: plan Slice 1 (AC-1 to AC-5) without writing any code, then build it in three steps: the database tables with a few seeded rows, then sign-in, then the list screen. Gemini was to stop after each step so I could check it.
- Delegated: Gemini CLI (gemini-3.8-flash) wrote the plan and then all of Slice 1: `requirements.txt`, `.python-version`, the two migrations, `src/` (data, services, routes and the static page) and the tests. It installed the packages with `pip install -r requirements.txt`, created the `labbooking` database, and ran both migrations by hand with `psql`.
- Checkpoints:
  - The plan was reviewed before any code was written. It had five tables (`users`, `rooms`, `events`, `registrations`, `saved_events`) and seven endpoints: register, login, logout, me, upcoming events, and sign-up and save, which only refuse blocked users. It had one page with a sign-in view and a list view, and the files for each layer, each mapped to the criteria it serves. I approved it without changes.
  - After each step Gemini reported what it had built and gave me commands to check it. It ran the coverage gate (`pytest --cov=src/services --cov-fail-under=100 && pytest --cov=src --cov-fail-under=80`) and `node checks/ex3.mjs`, and finished with 17 passing tests and 93.56% coverage.
- Went wrong:
  - My approval prompt still contained its placeholder, `<your corrections, or "none">`. I sent it twice, because I cancelled the first run at its `sudo -n docker ps` command after about ten minutes of Docker probing.
  - The build differed from the approved plan:
    - The plan had no seed migration. The build added `002_seed_slice1.sql`, with the demo passwords in plain text in its comments.
    - The plan had `psycopg2-binary` and a connection pool. The build uses psycopg 3 with one connection per call.
    - The plan had `organizer_id` without a cascade. The build added `ON DELETE CASCADE`.
  - It hard-coded fallbacks for `SESSION_SECRET`, in a public repository, and for the database URL. The first database default was `labdb` over TCP, which needed a password.
  - After step 2, I sent a correction ("missing .env loading. Use database name labbooking"). It made the fix and went straight on to build step 3 without stopping.
  - Its `.env` write failed ("Path not in workspace"), but its step 3 report still said `.env` settings were respected. It never asked before touching `.env`. The chat also shows no question before `pip install`; the CLI may have shown its own approval prompt.
  - The data-layer tests ran against my development database and depended on its seed rows. The 17 passing tests therefore don't prove that the SQL works on a clean database.
- Changed by hand: during the session, only my correction after step 2 and cancelling the `sudo` command. The review and the fixes afterwards happened in a separate Claude Code session (see "Spec vs result" in `SPEC.md`).

## 2026-11-11 · Booking conflict rule
Goal: service function refusing overlapping bookings, plus its test
Autonomy: alone within the step, I read the diff before commit
Checkpoints used: plan review, tests green before commit
Went wrong: first version compared dates as text
Changed by hand: renamed the error to BookingConflict

## 2026-11-20 · Users and roles line in the spec
- Goal: headline, users and main scenario from the spec, plus one roles line in `SPEC.md` and `AGENTS.md`
- Autonomy: alone for reading and answering, edits only in files I approve, I read the diff before commit
- Checkpoints used: exact text shown before editing, `node checks/ex2.mjs` green after the edit
- Went wrong: called users "students, mostly" as if the spec said so; edited `SPEC.html` without approval
- Changed by hand: nothing yet

## 2026-11-23 · Slice 2 plan
- Goal: a plan of at most one page for Slice 2 (AC-6 to AC-18), no code
- Autonomy: plan only, no file written until I approve; then one step at a time, asking before the migration, I read the diff before commit
- Checkpoints used: plan review against `SPEC.md` and the code before any code, a second review of the revised plan, `git status` clean of new files until I approved
- Went wrong: the first plan moved the laptop rule into the data layer without saying so, kept the route's hard-coded message, would have failed AC-15, and added things I did not ask for (403 on cancel, `is_read`, an empty state for reservations)
- Changed by hand: nothing in the code yet
- Final plan:

```markdown
# Slice 2 plan: signing up and saving events

## Files
- AGENTS.md: the second data-layer exception (laptops counted under the event lock)
- migrations/003_slice2_tables.sql (new)
- src/data/events.py: seat and laptop locking in sign-up, cancel with a was-full result, saved-event removal, savers' notification rows
- src/services/events.py: sign-up messages, cancel, saver notifications
- src/routes/events.py: book_equipment on sign-up, the service's message, DELETE /{event_id}/register
- src/static/index.html: "Request laptop" checkbox, Cancel, Save, banners
- tests/test_data_layer.py and tests/test_events_service.py (plain names), tests/test_slice2_events_api.py (new, AC tests)

## Migration (ask before running it)
- equipment_bookings: id, user_id → users ON DELETE CASCADE, event_id → events ON DELETE CASCADE,
  created_at, UNIQUE (user_id, event_id)
- notifications: id, user_id → users ON DELETE CASCADE, event_id → events ON DELETE SET NULL,
  message TEXT NOT NULL (includes the event's title and time), created_at

## Endpoints (all: 401 not signed in, 422 bad event_id or book_equipment)
| Method | Path | Returns |
|---|---|---|
| POST | /api/events/{event_id}/register?book_equipment= | 200 "You are signed up" / "You are signed up with a laptop" / "No equipment left: please bring your own"; 403 "Your account is blocked"; 404 "Event not found" (unknown or draft); 409 "You are already signed up", "This event is full", "Reservation is not open" |
| DELETE | /api/events/{event_id}/register | 200 "Your reservation is cancelled"; 404 "You have no reservation for this event" (unknown event or no reservation) |
| POST | /api/events/{event_id}/save | 200 "Event saved" (also the second time); 403 "Your account is blocked"; 404 "Event not found" (unknown or draft); 409 "You are already signed up for this event" |

## Service rules (src/services/events.py)
- sign_up(user, event_id, book_equipment=False): refuse blocked → published event → reservation open
  (inside the window, start in the future) → create_registration_if_seat_free(user_id, event_id, book_equipment),
  which returns created / created_with_equipment / created_without_equipment / duplicate / full / missing.
  The service maps the code to an error or returns {**registration, "message": ...}.
  A successful sign-up also removes the user's saved_events row for that event.
- cancel_reservation(user, event_id): no blocked and no published check. No reservation →
  NotFoundError("You have no reservation for this event"). If the data layer reports the event was full,
  everyone who saved it gets "{title} at {time}: a seat has opened up", with the time in Europe/Sofia.
- save_event: unchanged; refuses blocked users, drafts and users who are signed up.

## Authorization
- 401 from get_current_user, before any service runs.
- 403 only from BlockedUserError, in sign_up and save_event.
- Cancel acts only on the caller's own registration (user["id"]).

## UI states
- Not signed up: Sign up, "Request laptop", Save. Signed up: Cancel, no Save. Blocked: no actions, the block message.
- Loading: buttons disabled while a request runs. Error: the server's detail. Success: the server's message.
  Empty: the Slice 1 "No upcoming lab events found".

## Tests
- tests/test_slice2_events_api.py:
  test_AC_6_user_signs_up_with_free_seats, test_AC_7_user_signs_up_full_event_refused_with_409,
  test_AC_8_user_signs_up_outside_window_refused_with_409, test_AC_9_user_signs_up_with_equipment_or_falls_back,
  test_AC_10_user_cancels_reservation_and_frees_seat_and_equipment,
  test_AC_11_cancel_notifies_savers_and_first_to_sign_up_wins, test_AC_12_duplicate_signup_refused_with_409,
  test_AC_13_signup_unknown_or_draft_refused_with_404, test_AC_14_signup_past_start_time_refused_with_409,
  test_AC_15_cancel_missing_or_unknown_refused_with_404, test_AC_16_save_draft_or_unknown_refused_with_404,
  test_AC_17_save_event_twice_is_idempotent, test_AC_18_save_event_already_signed_up_refused_with_409
- Plain-named service tests with fakes, and data-layer tests that run only with TEST_DATABASE_URL,
  including one that signing up removes the saved row.

## Steps (each tested and committed on its own; stop after each)
1. Migration and the AGENTS.md exception. Ask before running the migration.
2. Data layer and data-layer tests.
3. Service layer and service tests.
4. Routes and tests/test_slice2_events_api.py.
5. UI, then the full test suite and the coverage gates.
```

- Changed in review:
  - laptop count stays in the data function but returns only a result code, named in `AGENTS.md`: the first plan moved a rule into the data layer without saying so
  - the message comes from the service, not the route's hard-coded "You are signed up": sign-up now has three messages
  - cancel has no blocked or published check, and both a missing reservation and an unknown event get 404 "You have no reservation for this event": AC-15, and the spec refuses only sign-up and save for blocked users
  - the data layer only reports that the event was full, the service decides who is notified: the rule stays in the service
  - no `is_read`, the message holds the event's title and time: the spec has no read state, and AC-34 needs the title and time after the event is deleted
  - 200 instead of "200/201", and 422 listed: my prompt asked for every status code
  - AC-18 only gets its API test: its rule and service test already existed
  - AC tests in `tests/test_slice2_events_api.py`, plain names elsewhere: as in Slice 1
  - no empty state for reservations: there is no endpoint behind it in this slice
  - ask before the migration, data-layer tests only with `TEST_DATABASE_URL`: "Always ask before", and the Slice 1 tests ran against my development database
  - notification time in Europe/Sofia: the spec's time-zone rule, and only the browser converted times
  - blocked users see no actions, Cancel included: the spec's event page says "no actions"
  - signing up removes the saved row: the new goal in `SPEC.md`, so savers aren't told about seats in an event they're already in

## 2026-11-25 · Gemini CLI: build Slice 2
- Goal: build Slice 2 (AC-6 to AC-18) from the approved plan, one step at a time: migration, data layer, service, endpoints, authorization and the `signed_up` and `saved` flags, UI.
- Delegated: Gemini CLI (gemini-3.8-flash) wrote the migration, the code and the tests of each step and ran the tests. Claude Code did not talk to Gemini: it read diffs, ran read-only checks and made the small edits I approved, and I pasted every prompt and answer between them. I made all nine Slice 2 commits myself (2026-11-24 and 2026-11-25).
- Checkpoints:
  - I approved the migration before it ran; Claude Code also applied migrations 001 to 003 to an empty temporary database, which was dropped afterwards.
  - After each step I read the diff and ran `python -m pytest` (72 tests pass, the data-layer tests against `labbooking_test`).
  - I tried sign-up with and without a laptop, cancel and save in the browser, and the status codes with curl (201, 200, 401, 404, 409). The blocked-user 403 on save is covered by an API test, not by curl.
  - To check that the tests bite, I commented out the cancel rule: exactly the 6 tests that depend on it failed.
- Went wrong:
  - I told Gemini that sign-up returns 200. The course expects 201 for a created registration, so I corrected it before the endpoints step. The final plan above still says 200.
  - `get_event` did not select `title`, so the notification test hit a `KeyError`. Gemini stopped and asked instead of working around it, which was the right thing to do.
  - Two test files each had their own `passwords` fixture. I had it moved to `tests/conftest.py`, with a guard against running on the development database.
  - `format_sofia_time` first accepted strings and naive datetimes that nothing passes in, and had a test written only to cover those branches. I had both removed.
  - The authorization commit also holds the `signed_up` and `saved` flags, because I had not committed step 5 before the flags step started.
  - I could not stage one file in two parts: the command that does it was refused, so I made one combined commit instead.
- Changed by hand: the commits and pushes; the architecture note in `SPEC.md`. I approved each edit Claude Code made: the `.coverage` line in `.gitignore`, the `cancel_registration` sentence in `AGENTS.md`, and the heading and the departure section in `SPEC.md`.

## 2026-12-03 · Gemini CLI: MCP tools for events, reservations and free rooms
- Goal: the four tools in the "MCP tools" table of `SPEC.md` (`list_upcoming_events`, `get_event`, `list_my_reservations`, `find_free_rooms`), acting as the account `MCP_TOKEN` belongs to, each calling a service function; `node checks/ex3.mjs` from 11/18 towards 18/18.
- Delegated: Gemini CLI (gemini-3.8-flash) wrote a plan, then three steps one at a time: the data-layer queries, the service layer with `ForbiddenError` and `src/services/factories.py`, and the MCP server with `tests/test_mcp_server.py`. Claude Code reviewed the plan and every diff, ran read-only checks and made no code changes. It made two commits (8ade020, a57dd8a) because I asked it to; I made the others.
- Checkpoints: the plan was reviewed twice before any code (six corrections, listed below); `python -m pytest` after every step (99 tests at the end of the MCP work); `--cov=src/services --cov-fail-under=100`; `node mcp-server/check.mjs` still 12/12; `ex3.mjs` went from 11 to 13.
- Went wrong:
  - The first plan joined `registrations` and `equipment_bookings` in one query, which multiplies the rows and gives a wrong `free_seats`; it also filtered in SQL, used a `cancelled` status that no migration defines, wrote `event.end_time` although there is no such column, and refused blocked organizers in `find_free_rooms`, which the spec does not say.
  - The test meant to catch the join used one laptop booking, so a bad join would still have passed; I had it changed to 3 registrations and 2 bookings.
  - The first service code guessed time zones for naive datetimes (the boundary, `server.py`, should do that) and had no test for it; the first `find_free_rooms` tests never blocked a room, so they would not have noticed a wrong end time.
  - The first `server.py` caught every exception and returned its text to the client, which could show a database host name.
  - `get_events_service()` was called outside the `try`, so a failure there would have ended the server loop.
  - The service factories import `src/data`, which `AGENTS.md` did not allow; I accepted this in one file and documented it afterwards.
- Changed by hand: the commits after the first two; nothing in the code. The SPEC sentence about "the matching HTTP route" and the `AGENTS.md` lines were edited by Claude Code after I approved them.

## 2026-12-04 · Gemini CLI: AI event search
- Goal: the model feature from `SPEC.md`: a search box that turns text into filters with Gemini, with a 10 second timeout and a keyword search when the model fails; the last four failing `ex3.mjs` model checks.
- Delegated: Gemini CLI (gemini-3.8-flash) wrote a plan, then five steps: the client (`src/clients/errors.py`, `src/clients/gemini.py`), `get_room_names`, the service (`search_events`, new filters on `get_upcoming_events`), the routes (`GET /api/events/search`, filters on `/upcoming`), and the page. Claude Code reviewed the plan and the diffs; it did not call the model and never saw the key.
- Checkpoints: the plan was reviewed twice (below); `python -m pytest` after every step (140 tests at the end); service coverage 100%; one test per failure mode with a fake client, none calls the network; `ex3.mjs` went from 13 to 17. I tried the page in the browser. A real call to the provider with my key: on 2026-12-04, after the commit, `GET /api/events/search?q=python labs` returned `is_fallback: false` and the filters `{"keywords": ["python"]}`. A keyword fallback would have kept both words, so the model answered, which means the request format (`response_mime_type` included) is accepted. I did not see the raw reply, so this rests on that one call.
- Went wrong:
  - The first plan named the provider in the service and the factory, and filtered the suggested filters in the browser, which cannot bring back the events the server had dropped; I had both changed (neutral `errors.py`, a server request for every edit).
  - The client's first version could have chained the original `httpx` exception, which carries the URL, into a traceback; fixed with `from None`.
  - Gemini said it took the request format from the official REST page, but its log shows no page was fetched: it came from memory. `response_mime_type` (snake case) is the field I trust least.
  - The service first caught every exception around the model call, so a bug would have become a quiet keyword search; narrowed to `ModelError`.
  - Blank keywords made `get_upcoming_events` return nothing; the browser split keywords on spaces, so a phrase became two words after the first reload.
  - The timeout is per phase (connect, write, read), not for the whole call, so a slow provider can take longer than 10 seconds in total.
  - One test failed after Gemini made the `</user_query>` escape case-insensitive, because its assertion searched the whole prompt, which contains the closing tag itself; it was a wrong test, and the corrected one checks the user's text only.
- Changed by hand: the commits and the browser check. The `AGENTS.md` lines about `src/clients/` were edited by Claude Code after I approved them.

## 2026-12-04 · CI: first push of the MCP and AI search work
- Goal: a green `test` job on the first push of 11 commits.
- Delegated: Claude Code read the CI logs I pasted, reproduced each failure locally and proposed fixes; I approved each edit and ran the commits myself. Gemini was not involved.
- Checkpoints: after each fix I ran the CI commands in a copy of the tracked files, without `.env` and with the database variables unset, in a fresh virtualenv built only from `requirements.txt`.
- Went wrong, three failures, none visible locally:
  - `npm test` failed with "Missing script": the workflow runs it whenever a `package.json` exists, and mine only had the Exercise 1 `mcp` script. I added a `test` script that runs the MCP conformance check.
  - A bare `pytest` could not import `src`, because I always ran `python -m pytest`, which puts the repository root on the path. I added `pytest.ini` with `pythonpath = .`.
  - 16 API tests failed with a `get_logger()` TypeError. CI installed `opentelemetry-api 1.46.0`, which FastAPI's newest release calls wrongly; my machine had 1.45.2. Claude Code first blamed FastAPI and pinned it, which fixed nothing; the fresh virtualenv showed the same failure and found the real cause. I pinned `opentelemetry-api==1.45.2` instead.
- Still red: the `coverage` job. The service gate is 100%, but the overall gate is 75.75% against 80%, because CI has no PostgreSQL and the 35 data-layer tests are skipped. Locally, with a database, it is 97%. I am leaving it until the database goes into CI.
- Changed by hand: the commits and pushes.

## 2026-12-04 · Gemini CLI plan and data layer, Claude Code service, routes and page: Slice 3 (AC-19 to AC-28)
- Goal: creating, publishing, editing and cancelling events (organizer and admin), the room overlap rule, lowering seats and equipment, and room defaults for admins only.
- Delegated: Gemini CLI wrote a plan (three rounds, reviewed by Claude Code) and Step 1, the migration and data layer. I then told Claude Code to make the Step 1 fixes itself and to write the rest, so Steps 2 to 4 (service, routes, page) were written by Claude Code and not by Gemini. I ran the commits.
- Checkpoints: the plan was sent back twice before any code. After each step I ran `python -m pytest` (231 tests at the end, 105 pass and the rest skip without a database), the 100% gate on `src/services` (line and branch for the new file), and `ex3.mjs`. I checked the concurrency tests with a mutation: without the room lock the create race test fails, and with the wrong order the "latest" test fails.
- Went wrong:
  - The first plan put the overlap rule, the capacity cascade and the notifications into one data-layer function, so the rules would only be tested with PostgreSQL. I had it redone as a `transaction()` plus small primitives, with the rules in the service.
  - Gemini's opposite-moves test failed once; it then changed the test so both threads moved into the same room, which no longer tested the deadlock. Its first failure was a wrong expectation (swapping two events at the same time is refused both ways), but the fix hid it. The new test moves two events at different times.
  - `update_event` built its SQL from dictionary keys, and `insert_notifications` duplicated `create_notifications`. Fixed with a column allow-list and one function.
  - The tests of the primitives ran in one transaction, where `NOW()` is the same for every row, so the "latest" order was only tested by id. Rewritten with explicit `created_at` values.
  - Editing an event: the page offered only rooms with no event at that time, and the event's own room counted as booked by the event itself, so every edit forced a room change. I found this only because I tried the page. The room lookup now takes `exclude_event_id`.
  - `ex3.mjs` looks for the text `AC-25`, not `AC_25`, so I put the id in a docstring of every AC test.
- Chose differently from the plan: a separate `EventManagementService` in its own file; a title, description or duration change sends an "event updated" notification; a `status` in a PATCH body is ignored.
- Not done yet: the bell in the page (Slice 5), the admin page (Slice 4) and Sign in with Google (Slice 6, criteria AC-39 to AC-45 added to `SPEC.md`).

## 2026-12-04 · Claude Code: Slice 4, accounts and roles (AC-29 to AC-32)
- Goal: the last admin cannot be demoted, blocked or deleted; blocking or deleting someone frees their seats and laptops; deleting or blocking an organizer cancels their active events after a warning; promotion; the admin page that is 403 for everyone else.
- Delegated: Claude Code wrote it all (Gemini was not used), after I said "do the slice 4". I did not review a plan first; I read the diff afterwards. I ran the commits.
- Checkpoints: 275 tests with the database, the 100% gate on `src/services`, branch coverage on the two new service files, `ex3.mjs` (AC-29 to AC-32 now traced), and a read-only check of the real routes with the demo accounts (admin 200, student 403, no cookie 303).
- Decisions I should check: an event counts as active only if it is draft or published and has not finished; the warning is a 409 from the server that the page turns into a confirmation, and the server repeats the check; a blocked admin does not count as a remaining admin; blocking or deleting someone tells people who saved a full event that a seat opened.
- Went wrong: my first query counted a finished event as active. I saw it from the seed data (the old Linux lab) when two data tests failed; the test expectations had been right. Not built, because no criterion asks for them: resetting a password and creating an admin account from the admin page, and the list of all events on it.

## 2026-12-05 · Claude Code: Slice 5, notifications and the main page (AC-33 to AC-38)
- Goal: the bell, the notifications still missing (organizer on sign-up, "Reservation is open", laptop freed), deleting an event while keeping its notifications, and the announcements on the main page.
- Delegated: Claude Code wrote it all, after I said "do the slice 5". There was no plan review; I read the diff afterwards. I ran the commits. Migration 005 is new, and I have not applied it to the development database yet.
- Checkpoints: 312 tests with the database, the 100% gate on `src/services`, data tests for the queries, a test where three page loads happen at once and send the "Reservation is open" message once, and `ex3.mjs` (AC-33 to AC-38 traced).
- Decisions to check: "Reservation is open" is sent when the user loads the notifications, not by a timer; a freed laptop tells the people who asked, once, whether or not other laptops are free; sign-up and cancel now run in one transaction with their notifications; only an admin can delete an event; the bell counts what is new since the person last opened the list (kept in the browser, so it is per browser).
- Went wrong: the old cancel tests failed after I added the organizer's message, because they counted every notification; I made them clear the sign-up message first. One data test compared the whole announcement list, which included the seeded lab, so it now looks only at its own events. I have not tried the bell and the new buttons in a browser.

## 2026-12-05 · Claude Code: Slice 6, sign in with Google (AC-39 to AC-45)
- Goal: sign in with Google by the authorization code flow, with the account rules from the spec. Added to the spec this session, after I noticed it was in the requirements and missing from the slices.
- Delegated: Claude Code wrote it, after I said "do the slice 6". I have not reviewed the diff yet, and I have not signed in with a real Google account. Needs `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` and `PUBLIC_BASE_URL` in my `.env`, and the callback address added in Google's console.
- Checkpoints: 350 tests, the 100% gate on `src/services`, 98% overall, and `ex3.mjs` at 18/18. Google is replaced by a fake in the service tests and by `httpx.MockTransport` in the client tests.
- Decisions to check: a Google-only account stores `!` as its password hash; a blocked person is signed in and sees the block message, as with a password; Google's id is saved only after the password is given, and the request lives in a signed cookie for 10 minutes; the email is taken from Google's userinfo endpoint over TLS, so the id token is not parsed.

## 2026-12-05 · Claude Code: Exercise 4, deployment and readiness
- Goal: configuration checks, Neon, `/health` and error handling, Dockerfile, coverage gate, the production checks, the screens table, `READINESS.md` and `docs/UI.md`.
- Delegated: Claude Code wrote the code, and also wrote the screens table in `SPEC.md` (the exercise says the agent may only review it; I told it to write it), `READINESS.md`, the ticks in `docs/UI.md` and this entry. I have not reviewed those texts yet.
- Checkpoints: 391 tests, CI green on commit 7bbcec2, live `/health` 200.
- False claims about the deployment: the agent reported none that it found to be false; I have not checked its claims independently. One test script of its own filled the hidden form first and showed a misleading "link request has expired" message; it was rerun on the visible form.
- Not done: Render rollback, persistence after a redeploy, a live model search.

## 2026-12-06 · Claude Code: UI checklist fixes
- Goal: meet the seven unticked items in `docs/UI.md`, and make `checks/ex3.mjs` trace AC-46 to AC-49.
- Delegated: Claude Code changed `src/static/`, the "no access" page in `src/routes/admin.py`, added `# AC-n` comments to `tests/test_health_and_errors_api.py`, and updated `READINESS.md`, the screens table in `SPEC.md` and `docs/UI.md`. I have not reviewed the diff yet.
- Also changed: removed `x-init="init()"` from both pages, which ran start-up twice.
- Checkpoints: the checklist measured in headless Chromium, mostly with faked API answers.
- Went wrong: the earlier health tests named the criteria only as `AC_46`, so `ex3.mjs` did not find them, and the agent had not run that check then.

## 2026-12-06 · Claude Code: deployment check, practice review and documents
- Goal: confirm the merged UI fixes are live, look at Exercise 5, and bring the documents up to date.
- Delegated: Claude Code checked the live site while signed out (health, new page, one `/api/auth/me`, broken and unsigned writes, waterfall, CI on `main`). I am skipping the peer review of Exercise 5; the agent reviewed my own project instead, without changing files. That is not an independent review, since Claude Code wrote much of the code.
- Findings from that review, not fixed and without my verdicts: a session token survives sign-out; no rate limit; search text in the access log; a validation error repeats the password; a blocked organizer can list free rooms; layering in two routes; unannounced banners; security headers and PKCE missing.
- Then updated `READINESS.md`, the waterfall evidence in `SPEC.md`, this log and `USAGE.md`.
- Checked by me by hand, reported to the agent and not observed by it: live Google sign-in, persistence after a redeploy, the Render rollback, the live model search, and the signed-in checks on the live site. Their times and responses are not recorded yet.

## What the agent did that I did not ask for
I read the whole Slice 2 diff, `git diff be236d5..HEAD`: source, migration and tests.

- **Deleted a file after being told not to.** Gemini ran `rm -f .coverage` four times, although the prompt said "Do not delete any file". I stopped it by adding `.coverage` to `.gitignore` (commit 7512d49), which was the real fix.
- **Added a data function only tests use.** `get_equipment_booking` in `src/data/events.py` is not called by any route or service. I kept it, because the data-layer tests need it to prove that a laptop was booked and then removed.
- **A second rule in the data layer.** The plan had `cancel_registration` in `src/data/events.py`, but it also locks the event row and compares the registration count with `seats` to report `was_full`. `AGENTS.md` named only `create_registration_if_seat_free` as an exception, so I added `cancel_registration` there after the review.
- **The message twice in one response.** The service returns `{**registration, "message": ...}` and the route then wraps it as `{"message": ..., "registration": registration}`, so `message` is also inside `registration`.
- **Defaults that hide mistakes.** The route reads `e.get("signed_up", False)` and `bool(...)`, and `get_upcoming_published_events(user_id=None)` has a default. Every real row has both flags, and nothing calls the function without a user.
- **A behaviour change in the page.** `signUpForEvent` and `saveEvent` no longer return on an error, so the list reloads after a failure too. Only the reload after a successful save was needed.
- **Plan extras caught in review before any code:** a 403 on cancel, an `is_read` column, an empty state for reservations. They were not built.
- **Small things I noticed and left:**
  - inline styles in `index.html`, including a raw `gap: 0.5rem` next to the design tokens, and the laptop checkbox stays ticked after a sign-up;
  - the test `test_deleting_a_saved_row` also tests `create_notifications`, so its name is wrong;
  - AC-7, AC-12, AC-18 and the flags tests rely on the seed (the student is already registered for the lab);
  - cancel and the notifications are separate transactions, and so are sign-up and deleting the saved row; a crash between them would leave the data half-updated.

From the MCP and model sessions (read from the diffs of those steps):
- **Rewrote Exercise 1 code.** In `mcp-server/server.py` Gemini reformatted `find_lecture` and `search_lectures` and replaced `msg["params"]["name"]` with `params.get(...)` and `arguments or {}`. That fixed the crashes my Exercise 1 entry listed as not fixed, but I had not asked for it.
- **Changed the Slice 1 fake data** in `tests/test_slice1_events_api.py`: `start_time` was an ISO string, which the database never returns, and it added `free_equipment`. The service now needs both.
- **Broad exception handling in the first drafts:** `except Exception` in the MCP server returning the exception text, and `except (ModelError, Exception)` in the search service. Both were narrowed after review.
- **Guessing time zones in the service** (naive datetimes read as UTC or Sofia), which the spec does not ask for; removed.
- **A sixth error class**, `ModelNetworkError`, beyond the five in the plan, and a `transport` parameter on the client so tests can use `httpx.MockTransport`; I kept both and Gemini listed the second under Extras.
- **`from None` on raises outside an `except`** block in `gemini.py`, where it does nothing; harmless.
- **A request to rewrite a test:** after one failing run Gemini changed an assertion instead of the code. In that case the assertion was wrong, but it is the move to watch.
- **The same long inline style repeated four times** on the date and select inputs in `index.html`, instead of one CSS class.
