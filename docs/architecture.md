# Architecture

This document describes how the application is put together: packages, data
model, scoring, time handling, the background poller, scraping and schema
migrations. For installation and operations see [deployment.md](deployment.md).

## Overview

The app is a single Flask process with a SQLite database:

```mermaid
flowchart LR
    browser[Browser] -->|HTTPS| caddy[Caddy<br/>reverse proxy + TLS]
    caddy -->|127.0.0.1:8000| gunicorn[gunicorn<br/>1 worker, 4 threads]
    gunicorn --> flask[Flask app<br/>wsgi:app]
    flask --> sqlite[(SQLite<br/>instance/tdf.db)]
    subgraph process[Same Python process]
        flask
        poller[APScheduler poller<br/>every 10 min]
    end
    poller --> updater[vuelta.updater]
    updater --> scraper[vuelta.scraper]
    scraper -->|primary| pcs[procyclingstats.com]
    scraper -->|fallback| cs[cyclingstage.com]
    updater --> sqlite
    flask -.->|SMTP, disabled by default| mail[tdf.mailer]
```

The scheduler lives inside the web process, which is why production runs
gunicorn with **exactly one worker** (`wsgi.py`, `deploy/tdf.service`) and why
`run.py` starts the development server with `use_reloader=False`: a second
worker or the reloader would start a second poller.

## Packages

| Path | Role |
|---|---|
| `config.py` | `Config` class: secrets, database path, timezone, poller timings, admin bootstrap, SMTP, default Vuelta scoring, archive URL prefix. |
| `run.py` / `wsgi.py` | Entry points for local development and for gunicorn. Both call `tdf.create_app()`. |
| `tdf/` | Application factory and shared pieces, plus the **archived Tour de France 2026** round. |
| `vuelta/` | The **active La Vuelta a España 2026** round. Self-contained; shares only the database, the `users` table and the Flask extensions with `tdf/`. |
| `templates/`, `static/` | Jinja templates and assets. `templates/vuelta/` is the active UI; top-level templates belong to the archived Tour. |
| `scripts/` | Operational tools: `diagnostico.py` (post-deploy health check), `sync_riders.py` (three-way rider list sync), `duckdns-update.sh` (dynamic DNS). |
| Root `*.py` scripts | One-off maintenance scripts from the Tour round (insert or fix a stage result, reopen voting). They use `sqlite3` directly and are kept for history. |

### Shared pieces in `tdf/`

* `__init__.py` – `create_app(config_class=Config, start_scheduler=True)`. Registers
  blueprints, template filters, the blocked-account guard, runs `db.create_all()`,
  migrations and both seeders, and optionally starts the scheduler.
* `extensions.py` – the `SQLAlchemy` and `LoginManager` singletons.
* `auth.py` – register, login (username or email) and logout. Shared by both rounds.
* `models.py` – `User` (shared) plus the Tour models.
* `migrations.py` – idempotent `ALTER TABLE` statements (see [Migrations](#schema-migrations)).
* `archive.py` – `archive_guard`, which restricts the Tour screens to admins.
* `timeutils.py` – `LOCAL_TZ` (`America/Santiago`) and `now_local()`.
* `mailer.py` – SMTP vote reminders and post-stage recap emails (Tour round only).

### The active round in `vuelta/`

* `models.py` – `VueltaStage`, `VueltaStageResult`, `VueltaRider`, `VueltaPrediction`,
  `VueltaScoring`.
* `jerseys.py` – the four jerseys (name, meaning, colour, emoji) and stage type labels.
* `scoring.py` – configurable scoring, per-prediction breakdown, ranking.
* `updater.py` – result updates from the scraper, manual stage closing, reopening,
  saving the scoring configuration.
* `scraper.py` – cyclingstage.com (route) and procyclingstats.com (start list, results).
* `seed.py` – embedded route and start list, idempotent seeding, rider refresh.
* `stats.py` – personal stats, cumulative progression, group records and badges.
* `timeutils.py` – converts the European start time of each stage to Chile time.
* `main.py`, `admin.py` – participant and admin blueprints.

## URL map and access control

| Blueprint | Prefix | Access |
|---|---|---|
| `auth` | none | Public: `/login`, `/register`; `/logout` requires login. |
| `vuelta` | none | `@login_required` on every page; `/` redirects to the dashboard or to login. |
| `vuelta_admin` | `/admin` | `admin_required`: login plus `is_admin`, otherwise **403**. |
| `main` (Tour) | `/archivo/tdf2026` | `archive_guard`: anonymous users go to login, non-admins get **404**. |
| `admin` (Tour) | `/archivo/tdf2026/admin` | `archive_guard` plus `admin_required`. |

`archive_guard` is attached with `bp.before_request` when the module is imported,
not inside `create_app()`, because Flask forbids configuring a blueprint after it
has been registered; doing it in the factory would break a second `create_app()`
call in the same process (tests, maintenance scripts).

**Blocked accounts.** `User.is_active` returns `not is_blocked`, so Flask-Login
rejects a blocked account everywhere. A `before_request` hook additionally logs out
a blocked user who still holds a session cookie and explains why. Blocked users
are excluded from the ranking, stats and stage detail, but their history is kept
and counts again if they are unblocked. Accounts listed in `ADMIN_EMAILS` and the
admin's own account cannot be blocked from the panel.

**Admin bootstrap.** On an empty database the seeder creates an admin from
`ADMIN_USERNAME` / `ADMIN_EMAIL` / `ADMIN_PASSWORD`. Independently, any account
whose email is in `ADMIN_EMAILS` is promoted to admin at startup, on registration
and on login.

## Data model

All tables live in one SQLite file (`instance/tdf.db`).

| Table | Model | Notes |
|---|---|---|
| `users` | `User` | Shared by both rounds. `is_admin`, `is_blocked`, hashed password (Werkzeug). |
| `vuelta_stages` | `VueltaStage` | 21 stages, `date`, `start_time` (Chile time), `is_finished`. |
| `vuelta_stage_results` | `VueltaStageResult` | Podium plus `red/green/blue/white_rider`. One per stage. |
| `vuelta_riders` | `VueltaRider` | Start list used by the bet dropdowns; `is_favorite` sorts favourites first. |
| `vuelta_predictions` | `VueltaPrediction` | One per user and stage (`uq_vuelta_user_stage`). Picks are stored as **rider names (text)**, not foreign keys, so editing the rider list never changes existing bets. Stored `points`. |
| `vuelta_scoring` | `VueltaScoring` | Single row (`id=1`) with the points per place and per jersey, editable from the admin panel. |
| `stages`, `stage_results`, `riders`, `predictions` | Tour models | Archived Tour data, untouched. |
| `reminder_logs`, `stage_recap_logs` | Tour models | One row per stage once an email has been sent; prevents duplicates. |

The Vuelta tables carry the `vuelta_` prefix and were added as new tables, so the
switch from the Tour to La Vuelta needed no migration and left the Tour data intact.

## Time handling

The players are in Chile, so every "now" comparison uses `now_local()`, which returns
the current time in `America/Santiago` as a **naive** datetime. Stage start times
are stored as naive Chile-time datetimes too, which keeps the comparison correct
regardless of the server's own timezone.

Default start times are derived from the European start (13:00 `Europe/Madrid`,
set in `config.py`) and converted **date by date** with `zoneinfo`
(`vuelta.timeutils.europe_to_local`). La Vuelta 2026 runs from 22 August to
13 September, and Chile moves from UTC−4 to UTC−3 on 6 September 2026, so the
conversion yields 07:00 in August and 08:00 from 6 September without any manual
correction. The admin can still edit each stage's start time.

Betting window, per stage:

* **opens** at 00:00 (Chile) on the day before the stage;
* **closes** `VOTING_CLOSE_HOURS_BEFORE` (1 h) before `start_time`;
* only the first unfinished stage is offered on the dashboard; later ones are shown
  as locked.

The admin action *reopen voting* sets `start_time = now + 2 h`, which reopens bets
for one hour.

## Scoring

Both rounds score a prediction against the stage result in the same way:

1. **Stage winner pick:** if the picked rider finished 1st, 2nd or 3rd, the
   prediction earns the points for that place (only the best match counts).
2. **Each jersey pick:** if the picked rider wears that jersey after the stage, the
   prediction earns that jersey's points. A jersey without a published result scores 0.

Names are compared with `tdf.scoring._norm`: trimmed, lower-cased and stripped of
combining accents through Unicode NFKD, so "Pogačar" equals "Pogacar". Ligatures
such as "æ" are not decomposed by NFKD; the tests document this limitation.

| | Tour de France (archived) | La Vuelta (active) |
|---|---|---|
| 1st / 2nd / 3rd | 3 / 2 / 1, fixed | configurable, default 3 / 2 / 1 |
| Jerseys | yellow, green, polka dot, white: +1 each | red, green, blue polka dot, white: configurable, default +1 each |
| Range | n/a | 0–99 per item; 0 disables that prize |

Points are stored on each prediction and recalculated:

* for a stage when it is closed (automatic update or manual entry);
* for every finished stage after each update run, to absorb manual edits;
* for every finished stage when the admin saves new scoring values, so changes
  apply retroactively. Invalid input (non-integer or outside 0–99) rolls back the
  whole form.

The ranking sorts by points (descending) and username, and tied players share the
same position (1, 1, 3…).

## Background poller

`tdf.__init__._start_scheduler` creates an APScheduler `BackgroundScheduler` in the
`America/Santiago` timezone with one interval job, `vuelta_results_poller`:

* runs every `RESULTS_POLL_INTERVAL_MINUTES` (10);
* looks at the first unfinished stage and does nothing until
  `start_time + STAGE_EXPECTED_DURATION_HOURS` (4.5 h) has passed, so sources are
  not queried while the race is still on;
* then calls `vuelta.updater.update_results()`, which, for each unfinished stage whose
  start time has passed, scrapes the result, stores it (never overwriting a stored
  value with an empty one), marks the stage finished and recalculates points;
* `max_instances=1`, `coalesce=True` and a 5-minute misfire grace time prevent
  overlapping runs. Exceptions are caught and logged so the job keeps running.

The same update can be triggered from the admin panel, and any result can be entered
or corrected by hand. When `REMINDERS_ENABLED` is on and SMTP credentials are set, a
second cron job sends the Tour's daily vote reminder; it is off by default.

Tests build the app with `create_app(..., start_scheduler=False)`, the same switch the
diagnostic script uses, so no thread is started.

## Scraping strategy and safeguards

| Data | Source | Fallback |
|---|---|---|
| Route (dates, cities, km, type) and stage profile images | cyclingstage.com route table and CDN | Embedded `STAGES_2026` in `vuelta/seed.py` |
| Start list | procyclingstats.com start list | Embedded start list (184 riders, 23 teams) |
| Stage podium and the four jersey holders | procyclingstats.com stage page | cyclingstage.com results page (podium and red jersey only) |

Details:

* **procyclingstats** stage pages contain result tabs (`STAGE`, `GC`, `POINTS`, `KOM`,
  `YOUTH`, …). Tab labels and result containers are paired by position, and the leader
  of each classification gives the red, green, blue and white jersey holders.
* **Stable rider names.** procyclingstats shows "ROGLIČ Primož" while the URL is
  `rider/primoz-roglic`. `rider_name()` takes the word order from the URL and the
  accents from the visible text, producing "Primož Roglič", the same string in the
  dropdown and in the results, so hits are detected reliably. Name particles
  ("van", "de", "del"…) are lower-cased and hyphenated surnames are preserved.
* **Best effort everywhere.** Every network call has a timeout (20–25 s) and is wrapped
  in `try/except`; on failure the scraper returns an empty value, logs it and the app
  keeps working with seed data and manual entry. Source pages that change layout
  degrade the same way.
* **Blocked datacenter IPs.** If procyclingstats refuses the server, results come
  from cyclingstage and the missing jerseys are entered by the admin; the start list
  comes from the embedded copy.
* **Seeding touches the network only once.** Seed functions return immediately when
  their table already has rows, so restarts make no HTTP requests.
* **The rider list never shrinks automatically.** The admin "refresh riders" button
  only adds riders and fills missing teams. `scripts/sync_riders.py` performs a full
  add/remove/update sync and runs as a dry run unless `--apply` is passed.

The archived Tour scraper (`tdf/scraper.py`) used cyclingstage.com only: podium and
yellow jersey from the stage page, green and polka-dot leaders from the classification
pages (looking back up to three stages when a page is missing), white jersey by hand.

## Statistics, badges and the final ceremony

`vuelta/stats.py` computes, from stored points (no re-scoring): personal stats
(points, position, exact winners, podium hits, jersey hits per jersey, best stage,
current streak, average vs group average), a cumulative points series per player for
the Chart.js chart, group records (best single stage, most picked winner) and eight
badges (for example exact winner once and three times, a three-stage scoring streak,
a perfect stage, betting on every stage, leading the ranking).

The final ceremony (`static/js/ceremony.js`, no external libraries) shows an animated
podium with canvas fireworks followed by a bar-chart race of cumulative points. Its
data comes from `/ceremonia/datos`. It becomes available to everyone once no stage is
left open and the last stage has its podium and all four jerseys; it then opens
automatically once per browser session. Admins can preview it at any time.

## Email

`tdf/mailer.py` sends multipart (text and HTML) emails over SMTP with STARTTLS, by
default through Gmail with an App Password. It implements a daily vote reminder for
players who have not bet yet and a post-stage recap with the player's points and
position. Both are recorded in log tables to avoid duplicates, and both are disabled
unless `REMINDERS_ENABLED=1` and `MAIL_USERNAME`/`MAIL_PASSWORD` are set. The Vuelta
round does not send email.

## Schema migrations

The project deliberately does not use Alembic; it is a small SQLite database with
real data that must never be recreated. The approach is:

1. `db.create_all()` creates any missing table. New features add **new tables**
   whenever possible (all Vuelta tables, the email log tables), which needs no migration.
2. Column additions to existing tables go in `tdf/migrations.py` as idempotent
   `ALTER TABLE … ADD COLUMN` statements that first inspect `PRAGMA table_info`.
   The only one so far adds `users.is_blocked` (`NOT NULL DEFAULT 0`).
3. Seeders run after migrations and only insert data that is missing.

All of this runs inside `create_app()`, so a deploy only needs a service restart.
The deploy workflow takes a timestamped copy of the database before every deploy.

## Tests

`tests/` uses pytest with a temporary SQLite file per test. A fixture blocks HTTP
(`requests.Session.request`) and SMTP, the seeders' scraper calls are replaced by
empty results so the embedded data is used, and the app is built with
`start_scheduler=False`. The suite covers scoring for both rounds, name normalization
and scraper parsing helpers, time zone conversion and betting window boundaries, and
HTTP smoke tests (login redirects, registration and login, admin-only pages, archive
visibility, placing bets, the result updater with a mocked scraper).
