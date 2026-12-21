# Inspirit Backend

The REST + WebSocket API behind the **Inspirit** mobile app (Flutter): a place to remember loved ones.
Users make digital memorials, share memories, post to a feed, plan events, chat, build a family tree, and leave candles, flowers and donations on a memorial.

> ⚠️ **This project still runs on test and placeholder credentials (Stripe test mode, a developer Gmail, and others).**
> Before going live, the client must supply real accounts and keys. See
> [Things that are still test data](#-things-that-are-still-test-data-need-real-values-from-the-client).

---

## Tech stack

| Area | What we use |
|---|---|
| Language / framework | Python 3.12, Django 5.2, Django REST Framework 3.16 |
| Auth | JWT (`djangorestframework-simplejwt`), email + OTP, Google and Apple ID-token sign-in |
| Realtime | Django Channels 4 + Daphne (ASGI), Redis channel layer |
| Database | PostgreSQL 16 (production / Docker), SQLite (quick local dev) |
| Payments | Stripe: Checkout (subscriptions and tributes), Connect Express (payouts to memorial owners) |
| Push notifications | Firebase Cloud Messaging (`firebase-admin`) |
| Email | SMTP (OTP codes, sent as HTML email) |
| API docs | Swagger / ReDoc (`drf-yasg`) |
| Static files | WhiteNoise. Media is stored on local disk (`media/`) |
| Deployment | Docker Compose (server + Postgres + Redis), with nginx and Certbot on the host |

---

## Features at a glance

| App | What it does |
|---|---|
| `users` | Sign up with email OTP, log in, Google/Apple sign-in, JWT refresh, password reset/change, profile, friends and friend requests, blocking, reporting users, deleting an account |
| `memory` | Memorials (`Person`) with privacy (private / friends / public via QR code), memories with images, QR codes, a public memorial web page (`/m/<token>/`), and the family tree (members + relations) |
| `condolence` | Condolence messages on a memorial |
| `event` | Events (funeral, memorial service, …) with images and map coordinates; an event feed |
| `post` | Feed posts with photos/videos, linked memories and memorials, scheduled posts, likes, comments, comment likes, reports |
| `chat` | One-to-one and group chat over WebSocket, an inbox socket (unread counts, online status, notification badge), mute, clear, shared media |
| `notifications` | In-app notifications plus FCM push; device token registration |
| `subscriptions` | Plans (managed in the admin and synced to Stripe), Stripe Checkout, trials, webhooks. Free users are **read-only**, and plans set photo/video upload limits |
| `tribute` | Candles, flowers and donations on a memorial (Stripe Checkout), owner balance, withdrawals through Stripe Connect, memorial reports and the "freeze until family is verified" flow |
| `report` | Empty placeholder app (post reports live in `post`, user reports in `users`) |

---

## Quick start

### Option A: Docker (closest to production)

```bash
cp .env.example .env          # then fill in values (see below)
docker compose up --build
```

- API: http://localhost:7001
- Swagger: http://localhost:7001/swagger/
- Admin: http://localhost:7001/admin/ (created from `DJANGO_SUPERUSER_*` in `.env`)

On start, `entrypoint.sh` runs `migrate`, then `collectstatic`, then creates or updates the superuser.

### Option B: Local Python with SQLite

```bash
python3.12 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# in .env set:  DEBUG=True  USE_SQLITE=True  REDIS_HOST=localhost
docker run -d -p 6379:6379 redis:7-alpine      # Channels needs Redis, even locally
python manage.py migrate
python manage.py seed_plans                    # default subscription plans
python manage.py createsuperuser
python manage.py runserver 0.0.0.0:8000        # Daphne/ASGI, so WebSockets work too
```

For a full walkthrough (Stripe webhooks locally, Firebase, the data model, conventions, and pitfalls), read **[DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md)**.

---

## Environment variables

Copy `.env.example` to `.env`. The main variables:

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | Django secret key. Required when `DEBUG=False` |
| `DEBUG` | `True` for local development only |
| `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` | Domains, comma-separated |
| `USE_SQLITE` | `True` uses `db.sqlite3` instead of Postgres |
| `POSTGRES_DB/USER/PASSWORD/HOST/PORT` | Postgres connection |
| `REDIS_HOST`, `REDIS_PORT`, `REDIS_PASSWORD` | Channel layer for WebSockets |
| `EMAIL_BACKEND`, `EMAIL_HOST…`, `DEFAULT_FROM_EMAIL` | SMTP for OTP emails. If unset, codes are only printed to the console |
| `STRIPE_SECRET_KEY`, `STRIPE_PUBLISHABLE_KEY` | Stripe API keys |
| `STRIPE_WEBHOOK_SECRET` | Signing secret of the main webhook endpoint |
| `STRIPE_CONNECT_WEBHOOK_SECRET` | Signing secret of the Connect (connected accounts) webhook endpoint |
| `STRIPE_CURRENCY` | Default `usd` |
| `FIREBASE_CREDENTIALS` | Path to a Firebase **service account** JSON, or the raw JSON. Defaults to `secrets/firebase-service-account.json` |
| `GOOGLE_CLIENT_IDS`, `APPLE_CLIENT_IDS` | Accepted audiences for Google/Apple ID tokens |
| `AUTH_THROTTLE_RATE` | Rate limit on auth endpoints (default `10/min`) |
| `DJANGO_SUPERUSER_*` | Admin account created on Docker start |

Secrets (`.env`, `secrets/`, `db.sqlite3`, `media/`, logs) are git-ignored. **Never commit them.**

---

## API overview

All endpoints are under `/api/` and require `Authorization: Bearer <access_token>` unless marked public.
The full, live list is at **`/swagger/`**. A Postman collection is in `Inspirit.postman_collection.json`.

| Prefix | Area |
|---|---|
| `/api/users/` | register, verify-otp, login, google/login, apple/login, token/refresh, password/*, profile, friends, friend-requests, blocks, report |
| `/api/persons/`, `/api/memories/`, `/api/memory-images/` | Memorials and memories |
| `/api/persons/shared/<uuid>/`, `/m/<uuid>/` | Memorial behind a QR code (API / public HTML page) |
| `/api/family-tree/` | Family tree, members, relations |
| `/api/condolences/`, `/api/person/<id>/condolences/` | Condolences |
| `/api/events/` | Events, feed, images |
| `/api/posts/`, `/api/scheduled-posts/`, `/api/comments/`, `/api/reports/` | Feed |
| `/api/chat-rooms/`, `/api/messages/` | Chat REST |
| `/api/notifications/` | Notifications, stats, FCM devices |
| `/api/plans/`, `/api/create-subscription/`, `/api/subscriptions/…` | Subscriptions |
| `/api/flowers/`, `/api/persons/<id>/tributes/…`, `/api/tributes/…` | Tributes, earnings, payouts |
| `/api/webhooks/stripe/` | Stripe webhook (public, signature-checked) |

**WebSockets.** Pass the JWT access token in the query string:

- `ws(s)://<host>/users/chat/<room_id>/?token=<access>`: one chat room
- `ws(s)://<host>/users/inbox/?token=<access>`: live chat list, presence and notification badge

---

## Django Admin

The built-in **Django Admin** at **`/admin/`** is the back office. Log in with an admin **email** and password.

**Create an admin:** set `DJANGO_SUPERUSER_*` in `.env` (Docker creates the account on start), or run `python manage.py createsuperuser`.

| Section | What staff manage |
|---|---|
| **Users** | Users (search, activate/deactivate, staff rights), friendships, user reports |
| **Memory** | Memorials, memories, memory images, family-tree members and relations |
| **Post** | Post reports. Actions: mark as reviewed / dismissed |
| **Subscriptions** | **Plans** (price, interval, trial, photo/video limits; synced to Stripe automatically), subscriptions, Stripe webhook events |
| **Tribute** | Flower catalog, candles, donations, flower orders (**approve/reject money**, delivery status), withdraw requests (**send Stripe transfer**), payout accounts, memorial reports, memorial reviews (**verify / reject proof** to unfreeze a reported memorial) |

Staff accounts are never limited by subscriptions. Chat, events, condolences, notifications and posts are **not registered in the admin yet**.
See [DEVELOPER_GUIDE.md § 9](DEVELOPER_GUIDE.md#9-django-admin) for every admin task step by step.

---

## Management commands

| Command | Purpose |
|---|---|
| `python manage.py seed_plans` | Creates the default Basic / Premium / Gold plans (skips plans that already exist) |
| `python manage.py approve_flower_money` | Auto-approves flower-money requests older than 24 h. **Run it hourly from cron in production** |
| `python manage.py seed_dummy_data` | Fills the database with fake users and content. **Local/dev only** |
| `python manage.py test_notifications --user-id N` | Sends a test notification/push |

---

## 🚧 Things that are still test data (need real values from the client)

The backend works end to end, but these items are **test, demo or placeholder values**. They must be replaced with the client's own accounts before launch:

| Item | Current state | What the client must provide |
|---|---|---|
| **Stripe** | **Test mode** keys (`sk_test_…`). Webhook secret comes from a test endpoint or the Stripe CLI. All plans, subscriptions, payments and Connect accounts in the database are test objects | Live Stripe account (business verified), live `STRIPE_SECRET_KEY` / `STRIPE_PUBLISHABLE_KEY`, live webhook endpoints and their secrets (`STRIPE_WEBHOOK_SECRET`, `STRIPE_CONNECT_WEBHOOK_SECRET`), **Stripe Connect enabled** with the platform profile complete, and the final currency |
| **Subscription plans** | `seed_plans` creates placeholder plans: Basic $4.99/mo, Premium $9.99/mo, Gold $89.99/yr, with made-up trial days and photo/video limits | Final plan names, prices, intervals, trials and upload limits (edit them in the admin) |
| **Flower catalog** | Sample flower items entered in the admin | Real flower products, prices and images |
| **Email (SMTP)** | A developer Gmail account with an app password | Client's domain mailbox / SMTP provider (e.g. SendGrid, SES, Google Workspace) and the sender address |
| **Firebase (push)** | Service account of Firebase project `inspirit-ca18b` in `secrets/` | Confirmation that this is the client's production Firebase project (or a new service account JSON from it) |
| **Google / Apple sign-in** | OAuth client IDs and the Apple bundle ID `com.inspiritmemora.inspirit` are **hard-coded defaults** in `settings.py` | The client's production OAuth client IDs and bundle ID, set through `GOOGLE_CLIENT_IDS` / `APPLE_CLIENT_IDS` |
| **Domain / hosting** | `localhost`, sample domains in `.env.example` | Production domain, VPS, and SSL |
| **Django secrets** | Local `SECRET_KEY`, `DEBUG=True`, simple admin password | New strong `SECRET_KEY`, `DEBUG=False`, a strong admin password |
| **Swagger info** | `support@example.com`, "MIT License" placeholders in `inspirit/urls.py` | Real support contact, terms URL and license |
| **Demo rows** | Some tribute payments and payout accounts may have status `demo` (made before Stripe was connected) | Delete or ignore them on the production database |

See the [go-live checklist in DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md#12-go-live-checklist).

---

## Other docs in this repo

| File | Content |
|---|---|
| [DEVELOPER_GUIDE.md](DEVELOPER_GUIDE.md) | **Start here as a new developer** |
| [VPS_DEPLOYMENT_GUIDE.md](VPS_DEPLOYMENT_GUIDE.md) | Deploying to an Ubuntu VPS with Docker, nginx and Certbot |
| [FIREBASE_NOTIFICATION_GUIDE.md](FIREBASE_NOTIFICATION_GUIDE.md) | Push notifications |
| [WEBSOCKET_API_DOCUMENTATION.md](WEBSOCKET_API_DOCUMENTATION.md) | Chat socket messages (older; check against `chat/consumers.py` and `chat/live.py`) |
| [CHANGES_2026-11-15.md](CHANGES_2026-11-15.md) | Security review and fixes log |
| `subscriptions/README.md`, `post_api_documentation.txt` | Older notes. Some paths are out of date (e.g. real paths start with `/api/`, not `/subscriptions/`) |
