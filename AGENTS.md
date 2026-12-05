# Instructions for the agent

Read this file at the start of every session. Keep it short and correct; update it when the project changes.

## Project
<!-- One or two sentences: what the app does and for whom. Link SPEC.md. -->
A lab booking web app for the Technical University: organizers publish lab events in rooms with a limited number of seats and equipment such as laptops, and users sign up for a seat and book equipment if they have none of their own. Admins manage rooms, accounts and all events. Users are usually students, organizers are teachers or teaching assistants, and admins are lab or IT staff.

See `SPEC.md` for goals, non-goals and acceptance criteria.

## Commands
<!-- How to install, run, test. Keep these exact and working. -->
Run everything from the repository root. Settings come from `.env.local` (local development: the local PostgreSQL) and then `.env` (Neon connection strings, written by `neon env pull --file .env -s postgres`, plus the other secrets); copy `.env.example` as a guide. Exported variables win over both, and `.env.local` wins over `.env`. `DATABASE_URL` and `SESSION_SECRET` have no defaults, and the app refuses to start without them.

- Install: `python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt` (`requirements.txt` holds only what the running app needs; test tools go in `requirements-dev.txt`)
- Docker: `docker build -t labbooking .`, then `docker run -p 8000:8000 -e DATABASE_URL -e SESSION_SECRET labbooking` (the image holds no `.env` files; it listens on `PORT`, 8000 by default)
- Database, local machine (PostgreSQL 18 installed and running): once, `sudo -u postgres createuser --createdb "$USER" && createdb labbooking && createdb labbooking_test`. The server's socket is in `/tmp` but psycopg looks in `/var/run/postgresql`, so name it: `DATABASE_URL=postgresql:///labbooking?host=/tmp` and `TEST_DATABASE_URL=postgresql:///labbooking_test?host=/tmp`
- Database, codespace: `docker run -d --name labdb -p 5432:5432 -e POSTGRES_PASSWORD="$PGPASSWORD" postgres:18`, then set `DATABASE_URL` to point at it
- Migrate: `python -m src.data.migrate` (applies the files in `migrations/` that have not run yet; with `.env.local` present this is the local database; without it, the Neon `production` branch over `DATABASE_URL_UNPOOLED`)
- Demo data, local only: `python -m src.data.seed` (demo accounts at example.com, new random passwords printed once; never run it against the deployed database; it refuses a Neon host)
- Python: development happens locally on Python 3.14; CI and the codespace use 3.12, so do not use anything newer than 3.12 offers.
- Run: `uvicorn src.main:app --reload --port 8000`
- Test: `python -m pytest` (the data-layer tests run only when `TEST_DATABASE_URL` is set, and wipe that database first)
- Coverage: `npm run coverage` (the script in `package.json`, which CI also runs: 100% of lines and branches in `src/services`, then 80% of lines in all of `src`)
- MCP server: `npm run mcp`

## Conventions
<!-- Folder layout, naming, where business rules live, how errors are returned to the client. -->
- `src/main.py`: creates the FastAPI app, mounts `src/static/` and includes the routes.
- `src/routes/`: HTTP route handlers. They read the request, call a service, and turn the result into a status code. No rules and no SQL here.
- `src/services/`: **all business rules live here**: seats, equipment, overlaps, roles, blocking, notifications, and the checks on the model's output. Services know nothing about HTTP or MCP, and get the data layer and the model client passed in, so tests can pass fakes. The one exception is `src/services/factories.py`, which builds the services for the routes and the MCP server, so it imports `src/data/` and the model client.
- `src/data/`: data access. The only place that writes SQL. Two exceptions, on purpose: `create_registration_if_seat_free` checks the seat count itself, because only a locked event row stops two people taking the last seat; and it counts and allocates equipment (laptops) under the same lock, returning a result code while the service picks the user-facing message. `cancel_registration` also locks the event row, because it must count the registrations to tell whether the event was full before the cancel (`was_full`), and it deletes the equipment booking in the same transaction; the service decides whether to notify the people who saved the event. A third exception is the transaction itself: `transaction()` in `src/data/db.py` and the `lock_*` primitives (`FOR UPDATE`, rooms in ascending id) belong to the data layer, because only it holds the connection. The rules that use them stay in `src/services/event_management.py`: it opens one transaction, locks the event row first and then the rooms, checks the overlap, removes the latest registrations or equipment bookings, and writes the notifications. Lock order, always: the event row, then the rooms by ascending id. A lock primitive called outside a transaction raises.
- Errors: a service raises a `ServiceError` subclass from `src/services/errors.py` with a message for the user. Routes map `BlockedUserError` and `ForbiddenError` to 403, `NotFoundError` to 404, `ConflictError` to 409 (a state that does not allow the action, such as an overlapping room) and `ValidationError` to 422 (input that is not acceptable), and the client gets `{"detail": "<message>"}`. A new subclass needs an entry in `ERROR_STATUS` in `src/routes/events.py`, or the route fails with a `KeyError`.
- Other errors: `src/routes/errors.py` answers an unknown path with 404 "Page not found", a body that cannot be read (broken JSON) with 400, and any unexpected error with 500 and one sentence; the full error goes only to the server log, and an unreadable body is never logged. A readable request with missing or wrong fields stays 422. `GET /health` (no sign-in; `src/routes/health.py`, `src/services/health.py`, `ping()` in `src/data/db.py`) returns 200, or 503 when the database does not answer.
- Accounts: `src/services/account_admin.py` holds the rules for roles, blocking and deleting (at least one active admin remains, blocking or deleting frees seats and laptops, an organizer's active events are cancelled only after the admin confirms). Its lock order is the admin rows, then the target account, then event rows by ascending id. An "active" event is draft or published and not finished yet.
- Notifications: written in the same transaction as the change they describe, with the event's title and time (Europe/Sofia) in the text, because `notifications.event_id` becomes NULL when an event is deleted. The "Reservation is open" message is sent when the user loads `GET /api/notifications`: the service locks that user's saved rows (`lock_saved_events_not_announced`), sends the message for those whose reservation has opened, and marks them (`saved_events.open_notified`), so a second page load adds nothing. People who asked about laptops are in `equipment_watchers`; the first freed laptop tells them once and removes them. Announcements are published events that have not started, ordered by `events.published_at`.
- Google sign-in: `src/clients/google_oauth.py` is the only file that names Google's endpoints (authorization code flow; it reads the id, email and `email_verified` from the userinfo endpoint). The rules are in `src/services/google_signin.py`: the `state` in the cookie must match, an unverified email is never used, a known `google_id` signs in, an email with a password account is linked only after that password is given (a signed 10-minute `google_link` cookie carries Google's id until then), an unknown email gets a `user` account whose `password_hash` is `NO_PASSWORD` (`!`, never a valid hash). Routes: `src/routes/google.py`. Settings: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and `PUBLIC_BASE_URL` for the redirect address (`<PUBLIC_BASE_URL>/api/auth/google/callback`). Tests fake Google; none calls it.
- Routes: `src/routes/events.py` (events, with `/mine` declared before `/{event_id}`), `src/routes/rooms.py` (room list, free rooms, and creating, editing and deleting rooms, admin only; a room any event points to cannot be deleted), `src/routes/notifications.py` and `src/routes/admin.py` (`/api/admin/users`, and the `/admin` page: a visitor goes to `/`, a signed-in non-admin gets 403 "You don't have access to this page"). A time sent without a zone means Europe/Sofia and is converted in the route.
- `src/clients/gemini.py`: the only file that names the model provider and the only place that calls it, with a timeout. `src/clients/errors.py` holds the neutral errors it raises, so the services never import the provider's file; `src/services/factories.py` imports the client only to build the service.
- `src/static/`: the HTML, CSS and JavaScript pages.
- `migrations/`: numbered SQL files with schema only, no data. `schema_migrations` records which have run; a migration that has run is never edited, only followed by a new one.
- `mcp-server/server.py`: the MCP server. Its tools import from `src/services/`, never from `src/data/`.
- `tests/`: pytest tests. A test that proves an acceptance criterion has its id in its name, for example `test_AC_7_full_event_is_refused`.

## Layers
<!-- Fill in the file or folder for each layer. -->
Requests arrive two ways and both end in the same place:

- HTTP route handler → service → data access → database
- MCP tool → **the same service** → data access → database

A route handler reads the request and turns a result into a status code. A service holds the
rules and knows nothing about HTTP or about MCP. Only the data layer writes SQL. An MCP tool
that talks to the database directly is a second, unguarded way into your data: never add one.

## The model feature
<!-- Provider, env var, and the call site. -->
- The provider is named in exactly one file: `src/clients/gemini.py`, which is also the call site. `src/services/factories.py` imports it to build the service and does not name the provider itself.
- The key comes from an environment variable and is never committed or logged.
- Every call has a timeout and a deterministic fallback, so the app still works when the provider is down or rate-limited.
- The model's output is re-checked against real data before anything is saved or shown.
- Tests never call the provider: they pass in a fake client.

## The MCP server
<!-- Where it lives and how it authenticates. -->
- Lives in `mcp-server/`, grew out of Exercise 1.
- Every tool calls a service function; none touches the data layer or the database directly.
- It carries a user, and enforces exactly the same authorization rules as the HTTP API.
- Adding a tool means adding a row to the table in `SPEC.md` too.

## Tests and coverage
- Every acceptance criterion in `SPEC.md` has an id like `AC-3`, and a test whose title contains that id.
- The coverage gate runs in CI: 100% of the lines, functions and branches of the service layer, 80% of the lines overall.
- A test is evidence. Changing a test so the code passes destroys the evidence.

## Always ask before
- deleting files or folders
- editing a migration that has already run
- installing or removing dependencies
- committing, pushing, tagging or changing CI
- anything that touches secrets or `.env`
- changing an authentication or authorization rule
- adding, renaming or removing an MCP tool
- changing a coverage threshold
- sending user data to a third-party model
- changing a goal, non-goal or acceptance criterion in `SPEC.md`
- anything the approved plan or request doesn't cover, such as another file, a new table or migration, a different library, or a cascade
- creating, dropping, migrating or seeding a database, running anything with `sudo`, or starting containers

## Never
- commit secrets, passwords, API keys or an OAuth client secret
- weaken or delete a test to make it pass
- lower a coverage threshold or switch off a CI job to make the build green
- add an MCP tool that reaches past the service layer
- log a prompt that contains somebody's personal data
