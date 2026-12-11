# La Vuelta 2026 Predictions

[![CI](https://github.com/cba820/Tour-De-France-Apuestas/actions/workflows/ci.yml/badge.svg)](https://github.com/cba820/Tour-De-France-Apuestas/actions/workflows/ci.yml)
[![Deploy](https://github.com/cba820/Tour-De-France-Apuestas/actions/workflows/deploy.yml/badge.svg)](https://github.com/cba820/Tour-De-France-Apuestas/actions/workflows/deploy.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.9%20%7C%203.11-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/flask-3.0-000000?logo=flask&logoColor=white)

A web app for a friends-only prediction game around **La Vuelta a España 2026**:
before each stage, players pick the stage winner and who will wear each of the four
leader's jerseys afterwards. Results are scraped automatically, points are computed
with rules the organizer can tune, and a live ranking, personal stats, badges and an
animated final ceremony keep the group engaged. No money involved, just bragging rights.

The previous round, the **Tour de France 2026**, is **archived**: its data is kept
intact and its screens are still available, to admins only
(see [Tour de France archive](#tour-de-france-2026-archive)).

> The repository name keeps "Tour de France" for historical reasons: the project
> started with the Tour and now runs La Vuelta. The user interface is in Spanish.

## Contents

- [Features](#features)
- [How it works](#how-it-works)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Admin](#admin)
- [Data sources](#data-sources)
- [Deployment](#deployment)
- [Tests and linting](#tests-and-linting)
- [Roadmap](#roadmap)
- [License](#license)

## Features

- **Stage predictions** for the stage winner (required) and the four jersey holders
  (optional), editable until the betting window closes.
- **Chile-time scheduling**: betting opens at 00:00 the day before each stage and closes
  one hour before the start, with start times converted from Spanish time date by date
  so the Chilean daylight saving change is handled automatically.
- **Configurable scoring** from the admin panel, applied retroactively to every finished
  stage.
- **Automatic results**: an in-process poller scrapes results once a stage should be
  over, closes the stage and recalculates points; admins can also update or enter
  results by hand.
- **Resilient scraping** with a primary and a fallback source, an embedded route and
  start list, and accent-insensitive name matching.
- **Ranking, personal statistics, group records and badges**, with a cumulative points
  chart.
- **Animated final ceremony**: podium with fireworks and a bar-chart race of points
  stage by stage.
- **Admin tools**: scoring, stage start times, manual results, reopening bets, refreshing
  the start list, user blocking, and the archived Tour round.
- **Email notifications** (vote reminders and post-stage recaps over SMTP), implemented
  for the Tour round and currently switched off.
- **Continuous deployment** to AWS EC2 with GitHub Actions: database backup, health
  check and post-deploy diagnostics.

## How it works

- **Timezone**: the whole app runs on **Chile time** (`America/Santiago`). La Vuelta
  stages start around 13:00 Spanish time; the default start time is computed by
  converting that European time to Chile time **for each date**, so the Chilean clock
  change on 6 September is applied automatically (August stages start at 07:00 Chile
  time, September stages at 08:00). The admin can adjust any stage by hand.
- **Accounts**: shared with the Tour round. Anyone who played the Tour logs in with the
  same username and password.
- **Betting window**: a stage **opens the day before at 00:00** and **closes one hour
  before** the start. Only the active stage (the next unfinished one) accepts bets;
  later stages are shown locked. A bet can be changed any number of times until it closes.
- **What you predict**: the **stage winner** (required) and who wears each of the four
  jerseys when the stage ends (optional):

  | Jersey | Classification |
  |---|---|
  | 🔴 Red | General classification |
  | 🟢 Green | Points |
  | 🔵 White with blue polka dots | Mountains |
  | ⚪ White | Best young rider |

- **Configurable points**: from the admin panel the organizer sets how many points 1st,
  2nd and 3rd place are worth and how much each jersey is worth (range 0–99; `0` disables
  that prize). Defaults are 3 / 2 / 1 and +1 per jersey. **Saving recalculates every
  finished stage**, so the standings stay consistent from start to finish. The current
  values are always shown on the **Reglas y puntajes** (rules) page.
- **Name matching** ignores accents and case, so "Pogačar" and "Pogacar" count the same.
- **Automatic updates**: a poller runs every 10 minutes and, once the active stage should
  have finished (start + 4.5 h), looks for its result; when found it closes the stage and
  recalculates points and standings. The **admin panel** also has an "update results now"
  button and lets the admin enter or correct any result manually.
- **Final ceremony**: once the last stage is closed with its podium and all four jerseys,
  the closing animation (podium, fireworks and points evolution stage by stage) is enabled
  for everyone and opens once per browser session. The admin can preview it beforehand
  from the panel.

### Scoring

For each stage, a prediction earns:

| Hit | Default points |
|---|---|
| Picked winner finishes 1st | 3 |
| Picked winner finishes 2nd | 2 |
| Picked winner finishes 3rd | 1 |
| Each jersey holder guessed (red, green, polka dot, white) | 1 each |

The maximum per stage is therefore 7 points with the defaults (winner + 4 jerseys).
Ties in the ranking share the same position. Blocked accounts are excluded from the
ranking and statistics. The archived Tour round used the same structure with fixed values.

### Screens

| Tab | Route | What it shows |
|---|---|---|
| Apostar (bet) | `/dashboard` | Stage of the day, profile, countdown and bet form |
| Etapas pasadas (past stages) | `/etapas-pasadas` | Official results of finished stages |
| Próximas etapas (upcoming) | `/proximas-etapas` | Locked stages and when they open |
| Posiciones (standings) | `/posiciones` | Overall ranking of players |
| Estadísticas (stats) | `/estadisticas` | Personal metrics, points evolution, records and badges |
| Reglas y puntajes (rules) | `/reglas` | Rules and current scoring |
| Stage detail | `/etapa/<n>` | Result, everyone's bets and your points breakdown |
| Administración (admin) | `/admin/` | Scoring, stages, results, start list and the Tour archive |
| Users (admin) | `/admin/usuarios` | Registered accounts, activity and block/unblock |

Other endpoints: `/login`, `/register`, `/logout`, `POST /apostar/<stage_id>` (place a
bet), `/ceremonia/datos` (ceremony JSON), and the admin actions `POST /admin/puntajes`,
`/admin/actualizar`, `/admin/inscritos`, `/admin/reabrir-votacion`, `/admin/etapa/<n>`
and `/admin/usuarios/<id>/bloqueo`.

## Architecture

```mermaid
flowchart LR
    browser[Browser] -->|HTTPS| caddy[Caddy<br/>reverse proxy + TLS]
    caddy --> gunicorn[gunicorn<br/>1 worker]
    gunicorn --> flask[Flask app]
    flask --> db[(SQLite)]
    poller[APScheduler poller<br/>in the same process] --> scraper[Scraper]
    scraper -->|primary| pcs[procyclingstats.com]
    scraper -->|fallback| cs[cyclingstage.com]
    poller --> db
    flask -.->|SMTP, disabled| mailer[Mailer]
```

- One Flask application created by `tdf.create_app()`. La Vuelta blueprints are mounted
  at the root; the archived Tour blueprints under `/archivo/tdf2026`.
- The results poller runs inside the web process, so gunicorn must run **one worker**.
- Schema changes are additive: new tables are created by `db.create_all()` and the few
  column additions are idempotent `ALTER TABLE` statements run at startup. No manual
  migration step is needed on deploy.

See [docs/architecture.md](docs/architecture.md) for the data model, scoring, poller,
scraping safeguards and migrations.

## Tech stack

| Layer | Technology |
|---|---|
| Language | Python (3.9 on the server, 3.11 for local development; CI tests both) |
| Web framework | Flask 3, Jinja2 templates |
| Auth | Flask-Login, Werkzeug password hashing |
| Database | SQLite via Flask-SQLAlchemy / SQLAlchemy |
| Background jobs | APScheduler (in-process `BackgroundScheduler`) |
| Scraping | requests + Beautiful Soup 4 |
| Timezones | `zoneinfo` + `tzdata` |
| Frontend | Bootstrap 5, Bootstrap Icons, Tom Select, Chart.js (from CDN), vanilla JS canvas animation |
| Email | `smtplib` with STARTTLS (Gmail App Password) |
| Serving | gunicorn behind Caddy (automatic HTTPS), systemd |
| Hosting | AWS EC2 (Amazon Linux 2023), DuckDNS |
| CI/CD | GitHub Actions: ruff + pytest, SSH deploy |

## Project structure

The code is split by race. `tdf/` holds the application factory and everything shared
(authentication, users, extensions, migrations), plus the archived Tour de France round.
`vuelta/` is the current La Vuelta round and depends on `tdf/` only for those shared pieces.

```
run.py                  Local entry point (python run.py)
wsgi.py                 Production entry point (gunicorn wsgi:app)
config.py               Configuration (secrets, database, timings, admin, default scoring)
tdf/                    App factory + shared auth + Tour de France 2026 (archived)
  __init__.py           create_app: La Vuelta at the root, the Tour under /archivo/tdf2026
  archive.py            Guard that restricts the Tour archive to admins
  auth.py               Register / login / logout (shared)
  extensions.py         db and login_manager
  migrations.py         Idempotent ALTER TABLE statements run at startup
  models.py             User + Tour models
  main.py, admin.py     Tour screens (archived, admin only)
  scraper.py, scoring.py, seed.py, updater.py, stats.py, mailer.py, timeutils.py
vuelta/                 La Vuelta a España 2026 (active round)
  models.py             VueltaStage, VueltaStageResult, VueltaRider,
                        VueltaPrediction, VueltaScoring
  jerseys.py            The four jerseys
  scoring.py            Configurable points, breakdown and ranking
  scraper.py            cyclingstage (route) + procyclingstats (start list and results)
  seed.py               Initial data (embedded fallback) and start list refresh
  updater.py            Closing stages, recalculation and saving scoring
  stats.py              Statistics, progression and badges
  main.py, admin.py     Participant and admin screens
  timeutils.py          Spanish time to Chile time conversion
templates/
  vuelta/               La Vuelta screens
  auth/                 Login and registration
  *.html                Archived Tour screens
static/
  css/vuelta.css        La Vuelta styles
  css/style.css         Archived Tour styles
  js/ceremony.js        Final ceremony (shared by both rounds)
  js/rider-select.js    Searchable rider dropdowns
scripts/
  diagnostico.py        Post-deploy health check (database, sources, configuration)
  sync_riders.py        Three-way sync of the rider list (dry run by default)
  duckdns-update.sh     Keeps the DuckDNS domain pointing at the server
deploy/                 setup.sh and the systemd unit (see docs/deployment.md)
docs/                   Architecture and deployment guides
tests/                  pytest suite
*.py (root)             One-off maintenance scripts from the Tour round
instance/tdf.db         SQLite database (created automatically, not versioned)
```

## Getting started

Requirements: Python 3.9 or newer.

```bash
git clone https://github.com/cba820/Tour-De-France-Apuestas.git
cd Tour-De-France-Apuestas
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows:     .venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

Open **http://localhost:5000**. The development server listens on all interfaces, so
other devices on the local network can use the machine's IP.

On the first start the SQLite database (`instance/tdf.db`) is created and filled with
the 21 Vuelta stages, the start list and the default scoring, plus the archived Tour
data. The app tries the online sources first and falls back to the data embedded in
`vuelta/seed.py` and `tdf/seed.py` when they are unreachable. Later starts do not touch
the network for seeding.

gunicorn is only installed on Linux (`requirements.txt` uses a platform marker); on
Windows use `python run.py`.

## Configuration

Settings live in [`config.py`](config.py). These can be overridden with environment
variables:

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` | development placeholder | Flask session signing key. **Must** be set in production. |
| `ADMIN_USERNAME` | `admin` | Username of the initial admin created on an empty database |
| `ADMIN_EMAIL` | `admin@tdf.local` | Email of that initial admin |
| `ADMIN_PASSWORD` | `admin1234` | Password of that initial admin. **Must** be changed in production. |
| `ADMIN_EMAILS` | maintainer's address | Comma-separated emails that are always promoted to admin |
| `REMINDERS_ENABLED` | `0` | Enables email reminders and recaps (`1`, `true` or `yes`) |
| `MAIL_SERVER` | `smtp.gmail.com` | SMTP server |
| `MAIL_PORT` | `587` | SMTP port |
| `MAIL_USE_TLS` | `1` | Use STARTTLS (`1`, `true` or `yes`) |
| `MAIL_USERNAME` | empty | SMTP user; email is disabled while empty |
| `MAIL_PASSWORD` | empty | SMTP password (a Gmail App Password); email is disabled while empty |
| `MAIL_FROM` | `MAIL_USERNAME` | Sender address |
| `REMINDER_HOUR` / `REMINDER_MINUTE` | `20` / `0` | Daily reminder time (Chile time) |
| `SITE_URL` | `http://localhost` | Public URL used for links inside emails |

Other settings are constants in `config.py`: database path (`instance/tdf.db`), timezone
(`America/Santiago`), poll interval (10 min), expected stage duration (4.5 h), betting
close (1 h before start), the European start time used for defaults (13:00
`Europe/Madrid`), default Vuelta points and the archive URL prefix.

In production the variables are set in the systemd unit (`deploy/tdf.service`).

## Admin

There are two ways to become admin:

- **`ADMIN_EMAILS`**: any account whose email is in this list is promoted automatically at
  every startup, on registration and on login. These accounts cannot be blocked from the
  panel.
- **Initial admin**: on an empty database an admin account is created from
  `ADMIN_USERNAME` / `ADMIN_EMAIL` / `ADMIN_PASSWORD`. Locally that is `admin` /
  `admin1234`, a development default that must be overridden in production.

The admin panel (`/admin/`) lets the organizer:

- set the points for each place and jersey (recalculates everything);
- trigger a results update, or enter and correct any stage result by hand;
- edit stage start times and reopen a closed stage;
- reopen bets on the active stage for one hour in exceptional cases;
- refresh the start list from the source (only adds riders, never removes them);
- list users and block or unblock accounts (blocked accounts keep their history);
- preview the final ceremony;
- open the Tour de France archive.

### Diagnostics

`scripts/diagnostico.py` checks the database, admins, stages, riders, scoring, the
integrity of the Tour archive and the external sources. The deploy workflow runs it
after every deploy. `[XX]` marks a failure and `[!!]` a warning.

### Email reminders

**Disabled** by configuration (`REMINDERS_ENABLED=0`): the scheduler does not schedule
the daily reminder and the admin panel hides the send buttons. To turn them back on, set
`REMINDERS_ENABLED=1` and configure `MAIL_USERNAME` / `MAIL_PASSWORD` (a 16-character
Gmail App Password). The reminder and the post-stage recap are implemented for the
Tour round.

## Tour de France 2026 archive

The Tour data (21 stages, bets, results and points) **was not modified**: it stays in its
original tables (`stages`, `predictions`, `stage_results`, `riders`). Its screens moved
under `/archivo/tdf2026/` and are **visible to admins only**: participants see no link
and get a 404 if they type the URL. Admins reach it from the **"Archivo TDF 2026"**
button in the La Vuelta admin panel.

The archive is read-mostly: closing a historical stage from there sends no email.

To bring the Tour back next season, register its blueprints at the root again in
`tdf/__init__.py` and remove the admin guard.

## Data sources

Two sources are used, each for what it publishes most reliably:

- **[cyclingstage.com](https://www.cyclingstage.com/vuelta-2026-route/)**: the route of
  the 21 stages (dates, cities, distance, type) and the stage profile images from its
  CDN. It was also the Tour's source.
- **[procyclingstats.com](https://www.procyclingstats.com/race/vuelta-a-espana/2026/startlist)**:
  start list and results. Its stage page has tabs with the stage result and the four
  classifications that define the jerseys (general, points, mountains, youth), which
  cyclingstage does not publish for La Vuelta.

Rider names are rebuilt from the word order of the procyclingstats URL
(`rider/primoz-roglic`) and the accents of the visible text (`ROGLIČ Primož`), so they
always come out the same ("Primož Roglič") in the bet dropdown and in the results, and
hits are detected unambiguously.

Scraping is *best effort*. If a site changes its layout, the app keeps working with the
data embedded in `vuelta/seed.py` and the admin can enter results by hand. Datacenter IPs
such as EC2 are sometimes blocked by procyclingstats, which is covered:

- **Start list**: falls back to the embedded start list (184 riders from 23 teams), so the
  dropdown is never incomplete. The "refresh start list" button retries the live source.
- **Results**: falls back to cyclingstage, which provides the podium and the red jersey;
  the green, blue and white jerseys are then entered from the admin panel. The log states
  which source was used.

## Deployment

Production runs on a single AWS EC2 instance: Caddy (automatic HTTPS) in front of
gunicorn with one worker, managed by systemd, with a DuckDNS domain kept up to date by a
cron script. Every push to `main` that touches application code triggers
[`deploy.yml`](.github/workflows/deploy.yml), which backs up the database, pulls the code,
installs dependencies, restarts the service, waits for the app to answer and runs the
diagnostics. Documentation, test and CI-only changes do not deploy.

Full guide: [docs/deployment.md](docs/deployment.md).

## Tests and linting

```bash
pip install -r requirements.txt -r requirements-dev.txt
pytest
ruff check .
```

The suite runs offline: HTTP and SMTP are blocked, the scrapers are replaced by the
embedded data, the background poller is not started and each test uses a temporary
SQLite database. It covers scoring for both rounds, name normalization and scraper
parsing helpers, timezone conversion and betting window boundaries, and HTTP smoke tests
for authentication, admin-only pages, the archive and placing bets.
[CI](.github/workflows/ci.yml) runs ruff and the tests on Python 3.9 and 3.11 for every
push and pull request to `main`.

## Roadmap

- Reactivate the Tour de France round for the 2027 season (blueprints back at the root).
- Match riders whose names contain ligatures such as "æ" regardless of spelling
  (currently a documented limitation of the name normalization).
- Attach an Elastic IP to the server so the public IP no longer changes on stop/start.

## License

[MIT](LICENSE) © 2026 Sebastian Orellana
