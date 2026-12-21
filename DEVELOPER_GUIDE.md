# Inspirit Backend: Developer Guide

This guide is for the next developer who takes over this backend. Read it once from top to bottom. After that you should know how the project is laid out, how to run it, where each feature lives, which rules apply across the whole code base, and what is still unfinished or running on test data.

---

## Contents

1. [What the product is](#1-what-the-product-is)
2. [Project layout](#2-project-layout)
3. [Running it locally](#3-running-it-locally)
4. [Request flow and cross-cutting rules](#4-request-flow-and-cross-cutting-rules)
5. [Apps one by one](#5-apps-one-by-one)
6. [Payments (Stripe) in detail](#6-payments-stripe-in-detail)
7. [Realtime: WebSockets](#7-realtime-websockets)
8. [Push notifications (Firebase)](#8-push-notifications-firebase)
9. [Django Admin](#9-django-admin)
10. [Conventions for writing code here](#10-conventions-for-writing-code-here)
11. [Known gaps, tech debt and gotchas](#11-known-gaps-tech-debt-and-gotchas)
12. [Go-live checklist](#12-go-live-checklist)
13. [Test data that needs real client values](#13-test-data-that-needs-real-client-values)

---

## 1. What the product is

Inspirit is a mobile app (Flutter, separate repo `inspirit-main`) for remembering people who have died. This repo is its Django backend. Users can:

- Create a **memorial** (`Person`) and add **memories** with photos. They can share a memorial privately, with friends, or with anyone who scans its **QR code**.
- Post to a **feed** with photos and videos, comment, like, and **schedule** posts.
- Create **events** such as funerals and memorial services, shown on a map.
- **Chat** one-to-one or in groups, in real time.
- Build a **family tree**.
- Leave **condolences**, light **candles**, buy **flowers** and give **donations** on a memorial. The owner can withdraw that money to their bank.
- Pay for a **subscription**. Free users can only view.

---

## 2. Project layout

```
backend/
├── inspirit/            Django project: settings.py, urls.py, asgi.py (HTTP + WebSocket)
├── users/               Custom User, OTP, friends, blocks, user reports, social login
│   ├── access.py        Blocking/friend helpers used everywhere
│   ├── social_auth.py   Google/Apple ID-token verification
│   └── templates/emails/code.html   HTML email for OTP codes
├── memory/              Person (memorial), Memory, MemoryImage, family tree
│   ├── access.py        Who may see or change a memorial
│   ├── family_tree.py   Family tree API (members + relations)
│   └── templates/memory/  Public HTML memorial pages (QR code target)
├── condolence/          Condolence messages
├── event/               Event, EventImage
├── post/                Post, PostMedia, Comment, reactions, Report
│   └── access.py        published_q(): hides scheduled posts until due
├── chat/                ChatRoom, Message, read state, per-user settings
│   ├── consumers.py     ChatConsumer (room socket), InboxConsumer (live socket)
│   ├── live.py          Pushes inbox events: unread counts, presence, badge
│   └── signals.py       Chat → notifications
├── notifications/       Notification, FCMDevice, firebase_service.py, notification_utils.py
├── subscriptions/       Plan, Subscription, WebhookEvent
│   ├── access.py        is_subscribed, upload limits, sync_user_access
│   ├── middleware.py    FreeUserReadOnlyMiddleware
│   └── stripe_sync.py   Plan → Stripe price, Stripe subscription → DB
├── tribute/             Candles, flowers, donations, withdrawals, memorial reports
│   └── payments.py      Stripe Checkout, Connect, transfers
├── report/              Empty placeholder app
├── nginx/default.conf   Example nginx config
├── Dockerfile, compose.yaml, entrypoint.sh
├── requirements.txt
└── *.md                 Docs (see the README for the list)
```

Not in git (on disk only): `.env`, `secrets/` (Firebase JSON), `db.sqlite3` and its `*.bak*` backups, `media/`, `venv/`, `*.log`.

---

## 3. Running it locally

### 3.1 Requirements

- Python **3.12** (the Dockerfile uses 3.12.3)
- Redis. **Always required**, because `CHANNEL_LAYERS` uses Redis even in development.
- Postgres 16 (optional; SQLite works for development)
- Docker (optional, recommended)
- [Stripe CLI](https://stripe.com/docs/stripe-cli) for testing payments locally

### 3.2 Without Docker (SQLite)

```bash
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env`:

```env
DEBUG=True
USE_SQLITE=True
REDIS_HOST=localhost
ALLOWED_HOSTS=localhost,127.0.0.1,10.0.2.2,<your LAN IP>
# Leave EMAIL_BACKEND unset to print OTP codes in the terminal
```

Then:

```bash
docker run -d --name redis -p 6379:6379 redis:7-alpine
python manage.py migrate
python manage.py seed_plans
python manage.py createsuperuser
python manage.py runserver 0.0.0.0:8000
```

`daphne` comes first in `INSTALLED_APPS`, so `runserver` runs the ASGI server and WebSockets work.

> Tip: to reach the server from an Android emulator, use `10.0.2.2:8000`. From a real phone, use your machine's LAN IP and add it to `ALLOWED_HOSTS`.

Optional: `python manage.py seed_dummy_data` fills the database with fake users, memorials, posts and chats.

### 3.3 With Docker

```bash
cp .env.example .env     # set POSTGRES_*, SECRET_KEY, etc.
docker compose up --build
docker compose exec server python manage.py seed_plans
```

Postgres is exposed on host port `5434` by default (`POSTGRES_HOST_PORT`). Media and static files live in Docker volumes.

### 3.4 Checks before you commit

There is **no automated test suite yet** (every `tests.py` is empty). At a minimum, run:

```bash
python manage.py check
python manage.py makemigrations --check --dry-run   # must say "No changes detected"
```

Then test your change by hand through Swagger (`/swagger/`) or Postman (`Inspirit.postman_collection.json`).

### 3.5 Local database backups

The previous developer copied `db.sqlite3` to `db.sqlite3.bak-<date>-<feature>` before each risky migration. Keep doing this (`cp db.sqlite3 db.sqlite3.bak-$(date +%F)-<name>`); the files are git-ignored.

---

## 4. Request flow and cross-cutting rules

These rules apply to the whole code base. Break one and you will probably open a security hole.

### 4.1 Authentication

- Default authentication is **JWT** (`Authorization: Bearer <access>`). Access tokens last **30 minutes** and refresh tokens **30 days**. Refresh tokens rotate and the old one is blacklisted.
- The default permission is **`IsAuthenticated`**. A public view must say so explicitly with `permission_classes = [AllowAny]` (or `[]`).
- Auth endpoints use `throttle_scope = 'auth'` (10/min by default).
- `LoginView`, `VerifyOTPView`, `GoogleLoginView` and `AppleLoginView` all answer with `auth_response()` (`users/views.py`): `access_token`, `refresh_token`, `verify`, `profile_complete`, `is_subscribed`. The app uses these flags to choose its first screen.

**Sign-up flow:** `register` stores an `OTP` row (email + hashed password) and emails a 6-digit code. `verify-otp` creates or activates the user. Codes expire after 10 minutes or 5 wrong guesses.

**Password reset:** `password/reset/request`, then `password/reset/confirm` (checks the OTP and opens a 10-minute window), then `password/reset`.

**Google/Apple:** the app sends the provider's ID token. `users/social_auth.py` verifies its signature, issuer, audience (`GOOGLE_CLIENT_IDS` / `APPLE_CLIENT_IDS`) and expiry. For Apple it also checks the nonce. The user is matched by `google_sub` / `apple_sub`, then by verified email, and is created if neither matches.

### 4.2 Free users are read-only

`subscriptions/middleware.py` (`FreeUserReadOnlyMiddleware`) rejects every `POST/PUT/PATCH/DELETE` under `/api/` from a logged-in user without a subscription. The response is **403 `{"code": "subscription_required"}`**. The exceptions are in `ALWAYS_ALLOWED`: auth, profile, deleting the account, subscriptions, webhooks, FCM devices, marking notifications read, and owners collecting tribute money.

- Staff are never limited.
- Chat messages are checked separately in `chat/consumers.py`.
- **When you add a write endpoint that free users need, add its path regex to `ALWAYS_ALLOWED`.**

### 4.3 Upload limits

`subscriptions/access.check_upload(user, files, replacing=())` raises 403 `{"code": "upload_limit"}` when an upload would put the user over their plan's `photo_limit` / `video_limit`. Usage counts the files the user has **right now** on posts, memories and events, so it works like a storage quota. **Call it in every new view that accepts photos or videos.**

### 4.4 Blocking

`users/access.py` provides `blocked_user_ids(user)`, `is_blocked_between(a, b)`, `friend_ids(user)` and `are_friends(a, b)`. Blocking works in **both directions** and must hide content everywhere: feeds, comments, likes, memorials, condolences, events, chat, and friend requests. **Every new list endpoint that shows other users' content must exclude `blocked_user_ids(request.user)`.**

### 4.5 Memorial visibility

Always use the helpers in `memory/access.py`. Never write `Person.objects.get(pk=...)` in a view.

- `visible_persons(user)`: what is listed for the user (their own memorials, plus friends' memorials marked `friends` or `public`, without blocked users).
- `get_visible_person(user, pk)`: open a memorial for reading, or 404.
- `get_owned_person(user, pk)`: open a memorial for editing (owner only), or 404.
- `public` memorials can also be opened by anyone through the `share_token` UUID: `/api/persons/shared/<token>/` (API) and `/m/<token>/` (HTML page).

### 4.6 Scheduled posts

Posts with a future `scheduled_date` + `scheduled_time` (UTC) are hidden by `post/access.published_q()`. Apply it to every query that lists posts to people other than the author.

### 4.7 Error shape

Most custom errors return `{"error": "<human message>"}`, sometimes with a `"code"`. The app shows `error` to the user, so write it as a sentence a user can understand.

---

## 5. Apps one by one

### `users`
- `User` (custom, `AUTH_USER_MODEL = 'users.User'`) logs in with **email** (`USERNAME_FIELD = 'email'`). Important fields:
  - `is_active`: the account can log in.
  - `is_verified`: the email was confirmed (or the user signed in with Google/Apple).
  - `subscription_status`: `basic` / `premium` / `gold` / null. It is **derived** from the current plan's name (see 6.1). Do not set it by hand.
  - `online_sockets`, `last_seen`: presence.
  - `stripe_customer_id`.
- `Friendlist` stores friendships, **one row per direction**. Accepting a request creates both rows, and removing a friend deletes both.
- `FriendRequest`, `BlockedUser`, `UserReport` (one per reporter/reported pair).
- `DeleteUserView` deletes the account and cleans up after it.

### `memory`
- `Person` = a memorial. `user` is the owner; `privacy` is `private`/`friends`/`public`; `share_token` is the UUID in the QR code.
- `Memory` + `MemoryImage`. A memory gets a QR code pointing to `/api/memories/web/<id>/`.
- Family tree (`memory/family_tree.py`): `FamilyMember` (exactly one `is_me=True` per owner) and `FamilyRelation`, which stores only `parent` and `spouse` links. Children, siblings, grandparents and so on are derived from those. The old `FamilyTree` model with 8 photo slots is **legacy**: migration 0011 converts it, and it should not be used.
- `PersonSerializer` returns dates both formatted (`date_of_birth`) and raw (`date_of_birth_iso`).

### `condolence`
Condolences on a memorial. Visibility follows `memory/access.py`. A new condolence notifies the memorial owner.

### `event`
`Event` (free-text `event_type`; suggestions are in `EVENT_TYPES`) + `EventImage`. `latitude` and `longitude` are null for old events. There are a feed endpoint and a per-user endpoint.

### `post`
`Post` (content, optional `memory` **or** media but not both, optional `memorial`, optional schedule), `PostMedia` (photo or video; the type is detected from the file extension), `Comment`, `PostReaction`, `CommentReaction`, and `Report` (one per user per post). Serializers add `comment_count` and the latest comment.

### `chat`
- `ChatRoom` holds both one-to-one rooms and groups (`is_group`, name, photo, admin). Creating a one-to-one room that already exists returns the existing room.
- `Message` has text, `image`, `audio` or `file`. Binary uploads arrive over the socket (max 10 MB) and the type is detected from magic bytes.
- `RoomReadState` gives unread counts; `RoomUserSettings` stores mute and clear (clear hides messages up to `cleared_at` for that user only).
- REST endpoints manage rooms, participants, leaving, media, mute, clear and history. Messages are sent over the socket.

### `notifications`
- `Notification`: recipient, actor, type, title, message, a generic `target`, and `extra_data`.
- Create notifications **only** through `notification_utils.py` (`notify_post_liked`, `notify_friend_request_received`, `notify_system_message`, …). These helpers save the row, send the FCM push, and update the live badge.
- Chat notifications are grouped: one unread row per sender and room, with a counter in `extra_data`.

### `subscriptions` and `tribute`
See [section 6](#6-payments-stripe-in-detail).

---

## 6. Payments (Stripe) in detail

> **All Stripe usage today is in TEST mode.** See [section 13](#13-test-data-that-needs-real-client-values).

There is **one** webhook URL: **`POST /api/webhooks/stripe/`** (`subscriptions/views.StripeWebhookView`). It:
1. Verifies the signature with `STRIPE_WEBHOOK_SECRET`, then `STRIPE_CONNECT_WEBHOOK_SECRET`.
2. Records the event ID in `WebhookEvent` so each event is processed only once.
3. Passes the event to `tribute.payments.handle_event` first (tribute checkouts, `account.updated`), and handles subscription events itself if tribute does not.

**Design rule: nothing may depend on the webhook alone.** When the app comes back from a Stripe page, it calls a *confirm* endpoint that reads the result from Stripe directly. This works even on a dev machine that Stripe cannot reach. Both paths are idempotent.

Stripe pages redirect back to `/api/tributes/stripe/return/?result=...`. The app's WebView catches this URL; in a normal browser the page just says it can be closed.

### 6.1 Subscriptions

1. Staff manage `Plan` rows in the admin: name, price, interval, trial days, photo/video limits, active flag. **You never create prices in the Stripe dashboard.** `stripe_sync.ensure_price()` creates the Stripe product and price at the first checkout, and creates a new price whenever the amount or interval changes. Existing subscribers keep their old price.
2. `POST /api/create-subscription/ {plan_id}` returns `{checkout_url, session_id, trial_days}`. Each account gets **one** free trial.
3. The app opens the Checkout page. When the user returns, the app calls `POST /api/subscriptions/confirm/ {session_id}`.
4. Webhooks (`customer.subscription.*`, `invoice.payment_*`) keep the row in sync through `stripe_sync.sync_subscription()`.
5. Access: statuses `active`, `trialing` and `past_due` count as subscribed (`past_due` is a grace period). If a period ended more than an hour ago with no webhook, `access._fresh()` re-checks Stripe (at most every 10 minutes).
6. `DELETE /api/subscriptions/<id>/` cancels **at period end**. There are no refunds.
7. `GET /api/subscriptions/current/` returns the status, the plan, the limits and current usage.

⚠️ `User.subscription_status` is set by checking whether the plan **name** contains `gold`, `premium` or `basic` (`access.tier_for_plan`). If you rename a plan and drop those words, the tier becomes null. Access itself (`is_subscribed`) does not depend on the name.

### 6.2 Tributes (candles, flowers, donations)

- **Candle:** free, one per user per memorial.
- **Flowers / donations:** a `pending` `FlowerOrder` / `Donation` is created together with a Stripe Checkout session (`payments.create_checkout`). It becomes `paid` through `POST /api/tributes/checkout/confirm/` or through the webhook (`fulfill_session`). Stripe's card fee is stored in `stripe_fee` and **deducted from the owner's balance**. The platform takes **no fee of its own**.
- **Flower decision:** the memorial owner chooses `withdraw` (take the money) or `delivery` (the platform delivers the flowers to an address). Withdrawing flower money needs **admin approval**; requests nobody handles are approved after 24 h (`approve_flower_money` command / `approve_due_money_requests()`).
- **Payout account:** `POST /api/tributes/payout-account/` creates a Stripe **Connect Express** account and returns the onboarding link. The status becomes `connected` once payouts are enabled.
- **Withdraw:** `POST /api/persons/<id>/tributes/withdrawals/` creates a `WithdrawRequest`, which is paid with a `stripe.Transfer` to the connected account. If the platform balance is not yet available, the request stays pending with a note, and staff retry it with the admin action **"Send the Stripe transfer for pending requests"**.
- **Payment status `demo`:** rows created before Stripe was connected. They count as paid; `demo` payout accounts cannot receive money.

### 6.3 Memorial reports and freezing

Anyone can report a memorial as fake (`/api/persons/<id>/report/`). The **first report freezes** the memorial's money: no flowers, donations, flower decisions or withdrawals. The owner uploads proof (`/api/persons/<id>/verification/`, up to 10 files of 15 MB each). Staff then **verify** or **reject** it in the admin (`MemorialReview`). A verified memorial can never be reported again. Proof files get random names because `/media/` is public.

### 6.4 Testing payments locally

```bash
stripe login
stripe listen --forward-to localhost:8000/api/webhooks/stripe/
# copy the printed whsec_... into STRIPE_WEBHOOK_SECRET and restart the server
```

Test cards: `4242 4242 4242 4242` (success), `4000 0000 0000 0002` (declined), `4000 0025 0000 3155` (3-D Secure). Any future expiry date and any CVC work.

⚠️ The `stripe-cli` service in `compose.yaml` forwards to `/webhooks/stripe/`, but the real path is **`/api/webhooks/stripe/`**. Fix the URL before you use that profile.

---

## 7. Realtime: WebSockets

Routing is in `inspirit/asgi.py` and `chat/routing.py`. Authentication uses the JWT access token in the query string.

| URL | Consumer | Purpose |
|---|---|---|
| `/users/chat/<room_id>/?token=<access>` | `ChatConsumer` | A chat room. Send JSON `{"message": "..."}` or a binary frame (image/audio/file, ≤10 MB). The room is marked read on connect. |
| `/users/inbox/?token=<access>` | `InboxConsumer` | One per logged-in app. The app sends `"ping"` every 25 s. Server events (`type`): `room_updated`, `room_read`, `room_changed`, `presence`, `notification`. See the docstring in `chat/live.py`. |

A user counts as online while they have an open inbox socket that pinged in the last 90 s.

There is **no `/ws/` prefix**. `websocket_test.html` and `WEBSOCKET_API_DOCUMENTATION.md` are older and show a different URL.

In production, nginx must forward the `Upgrade`/`Connection` headers (`nginx/default.conf` and `VPS_DEPLOYMENT_GUIDE.md` already do).

---

## 8. Push notifications (Firebase)

- `notifications/firebase_service.py` is a singleton around `firebase-admin`. It sends with `messaging.send_each_for_multicast` (the old `send_multicast` was removed by Google) and deactivates invalid tokens.
- Credentials come from `FIREBASE_CREDENTIALS` (a file path or raw JSON), falling back to `secrets/firebase-service-account.json`. It must be a **service account key**. `google-services.json` is the Android client config and **will not work**.
- The app registers its token with `POST /api/notifications/devices/`. If a token is already registered to another account, it moves to the account that registered it last.
- FCM `data` values must be strings; the service converts them.
- To test: `python manage.py test_notifications --user-id <id>`.

---

## 9. Django Admin

The project has no separate admin dashboard. The built-in **Django Admin** is the back office: staff use it to manage plans, money, moderation and users.

- **URL:** `https://<domain>/admin/` (locally `http://localhost:8000/admin/` or `http://localhost:7001/admin/` with Docker)
- **Login:** the admin's **email** and password (`USERNAME_FIELD = 'email'`)

### 9.1 Creating an admin account

| How | Command |
|---|---|
| Docker (automatic) | Set `DJANGO_SUPERUSER_EMAIL`, `DJANGO_SUPERUSER_PASSWORD`, `DJANGO_SUPERUSER_USERNAME`, `DJANGO_SUPERUSER_NAME` in `.env`. On each start, `entrypoint.sh` creates the account, or updates it and **resets its password to the `.env` value**. |
| Manually | `python manage.py createsuperuser` (or `docker compose exec server python manage.py createsuperuser`) |
| Promote an existing user | In the admin, open **Users** and tick `is_staff` (and `is_superuser` for full rights) |

Staff accounts (`is_staff=True`):
- are **not limited** by subscriptions (no read-only mode, no upload limits)
- see **all memorials** through the API (`visible_persons`)
- are hidden from the app's user list

Give staff rights only to trusted people.

### 9.2 What is in the admin (by app)

| Section | Models | What staff do there |
|---|---|---|
| **Users** (`users/admin.py`) | User, Friendlist, UserReport | Search users by email, username or name. Filter by subscription, active, staff or verified. Activate or deactivate accounts. Review **user reports** (tick `is_reviewed`). |
| **Memory** (`memory/admin.py`) | Person (memorial), Memory, MemoryImage, FamilyMember, FamilyRelation | Look up memorials and their privacy, memories, images and family trees. **Assign an owner** (`Person.user`) to old ownerless memorials. |
| **Post** (`post/admin.py`) | Report (post reports) | Moderation. Actions: **Mark selected reports as reviewed** and **Mark selected reports as dismissed**. To remove an offending post, use the API or the Django shell; the `Post` model is not registered. |
| **Subscriptions** (`subscriptions/admin.py`) | Plan, Subscription, WebhookEvent | **Create and edit plans:** name, description, price, interval, trial days, photo/video limits, `is_active` (editable from the list). The Stripe product and price IDs are read-only and created automatically. Changing the price or interval creates a new Stripe price at the next checkout. View subscriptions and their Stripe status. Use **WebhookEvent** to check whether Stripe events arrived and were processed. |
| **Tribute** (`tribute/admin.py`) | FlowerItem, Candle, FlowerOrder, Donation, WithdrawRequest, PayoutAccount, MemorialReview (+ proofs), MemorialReport | See below. |

### 9.3 Money and trust tasks (Tribute)

| Task | Where | How |
|---|---|---|
| Manage the **flower catalog** | Flower items | Add or edit name, price, image, `is_active`, `sort_order` |
| **Approve flower money** | Flower orders, filtered by `money_status = requested` | Action **Approve the money requests (adds to the balance)** or **Reject the money requests (owner chooses again)**. Requests nobody handles are approved after 24 h. |
| Track **flower delivery** | Flower orders with `owner_choice = delivery` | Read the `delivery_address`; set `delivery_status` to requested, then sent, then delivered |
| **Pay withdrawals** | Withdraw requests, filtered by `status = pending` | Action **Send the Stripe transfer for pending requests**. If the Stripe balance is not available yet, the `note` says so; retry later. `status` can also be edited from the list (for example to `rejected`). |
| Check **payout accounts** | Payout accounts | Whether an owner finished Stripe Connect onboarding (`connected`) |
| **Verify a reported memorial** | Memorial reviews, filtered by `status = submitted` | Open the review to read the reports and the attached proof files. Action **Verify** unfreezes the memorial for good. Action **Reject the proof** keeps it frozen; write `admin_note` first, because the owner sees it. The owner gets a notification either way. |
| See **who reported** a memorial | Memorial reports | Reason and note per reporter |
| See **donations / candles** | Donations, Candles | Payment status and Stripe fee per donation |

### 9.4 Models that are NOT in the admin yet

These apps have an empty `admin.py`, so their data can only be reached through the API, the Django shell, or the database:

- `chat`: ChatRoom, Message, RoomReadState, RoomUserSettings
- `condolence`: Condolence
- `event`: Event, EventImage
- `notifications`: Notification, FCMDevice
- `post`: Post, PostMedia, Comment, reactions (only Report is registered)
- `users`: OTP, FriendRequest, BlockedUser

To add one, register it in that app's `admin.py`:

```python
from django.contrib import admin
from .models import Event

@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ('title', 'user', 'event_type', 'date', 'location')
    search_fields = ('title', 'user__email')
    list_filter = ('event_type', 'date')
```

Registering **Post**, **Comment** and **Condolence** is a good next step, so moderators can delete reported content directly.

### 9.5 Admin tips

- Static files for the admin are served by WhiteNoise. With Docker, `collectstatic` runs automatically. Without Docker, run `python manage.py collectstatic` when `DEBUG=False`.
- Do not edit `stripe_*` IDs, `payment_status` or subscription `status` by hand. Stripe is the source of truth, and webhooks overwrite these fields.
- Deleting a `User` cascades to their memorials, posts, chats and so on. Deactivate the account (`is_active = False`) unless you really mean to delete everything.
- In production, use a strong admin password. You can also restrict `/admin/` by IP in nginx.

---

## 10. Conventions for writing code here

- **One feature per commit.** Write a short imperative message that says what the user gets ("Let people report a memorial and freeze its money until verified").
- Put permission logic in each app's **`access.py`**, not inline in views.
- Explain *why* in docstrings and comments. The existing code is written this way; keep it up.
- Add `throttle_scope = 'auth'` to any new unauthenticated endpoint.
- Write user-facing errors as plain sentences: `{"error": "..."}`.
- Money is stored as `Decimal`, converted to cents only at the Stripe boundary (`to_cents` / `from_cents`), and returned to the app as a string with 2 decimals.
- Give every Stripe object you create `metadata={'app': 'inspirit', ...}`. Use idempotency keys for transfers.
- Use `select_for_update()` inside `transaction.atomic()` when you change payment state.
- After changing a model, run `makemigrations` and **commit the migration with the change**. Back up `db.sqlite3` first.
- If your change affects the Flutter app, mention it in the commit or PR.

---

## 11. Known gaps, tech debt and gotchas

| # | Issue | Notes |
|---|---|---|
| 1 | **No automated tests** | All `tests.py` are empty. Adding tests for the access rules, the middleware and the payment flows is the highest-value next step. |
| 2 | Media is served by Django when `DEBUG=False` | `inspirit/urls.py` falls back to `django.views.static.serve`. Use nginx for `/media/` in production (see `nginx/default.conf`), and later S3 or similar storage. |
| 3 | Media is public | Anyone with the URL can open a file. Proof documents use random names, but they are still public. |
| 4 | `approve_flower_money` needs cron | Otherwise auto-approval only happens when someone reads a balance. Example: `0 * * * * docker compose exec -T server python manage.py approve_flower_money` |
| 5 | Withdrawals depend on available Stripe balance | Card payments take days to become available; the request stays pending with a note until staff retry it. |
| 6 | `stripe_webhooks.log` is written to the current working directory | It is configured in `settings.LOGGING`. There is no rotation. |
| 7 | `compose.yaml` stripe-cli path is wrong | See 6.4. |
| 8 | Some docs are outdated | `subscriptions/README.md` (paths), `post_api_documentation.txt`, `WEBSOCKET_API_DOCUMENTATION.md`, `websocket_test.html`. When in doubt, trust the code and `/swagger/`. |
| 9 | Unused dependencies and apps | `allauth`, `dj_rest_auth` (social login is custom, in `social_auth.py`), the Facebook provider, the `report` app, the legacy `FamilyTree` model, `memory/qr_code_fix_instructions.py`. Remove them carefully, because migrations may reference some of them. |
| 10 | `requirements.txt` lists both `dotenv` and `python-dotenv` | Only `python-dotenv` is needed. |
| 11 | Plan tier comes from the plan name | See 6.1. |
| 12 | Product decision still open | Any logged-in user can list any non-blocked user's posts and events (`/api/posts/profile/<id>/`, `/api/events/user/<id>/`). |
| 13 | Swagger metadata placeholders | `inspirit/urls.py` |
| 14 | No CI pipeline | Consider at least `manage.py check` + `makemigrations --check` + tests on each push. |

---

## 12. Go-live checklist

- [ ] All items in [section 13](#13-test-data-that-needs-real-client-values) replaced with the client's real values
- [ ] `DEBUG=False`, a new strong `SECRET_KEY`, correct `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS`
- [ ] Postgres with a strong password and **automatic backups**
- [ ] HTTPS (Certbot), with nginx serving `/media/` and `/static/` and forwarding WebSockets
- [ ] Stripe **live** keys; live webhook endpoint `https://<domain>/api/webhooks/stripe/` with these events: `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `customer.subscription.created/updated/deleted`, `invoice.payment_succeeded`, `invoice.payment_failed`
- [ ] A second Stripe webhook endpoint for **connected accounts** (`account.updated`), with its secret in `STRIPE_CONNECT_WEBHOOK_SECRET`
- [ ] Stripe Connect enabled in live mode (platform profile, branding, payout terms)
- [ ] Real plans created in the admin (or `seed_plans`, then edited); test-mode `stripe_price_id`s are replaced automatically on the first checkout
- [ ] Test-mode subscriptions, payments and payout accounts removed from the production database (or start from a clean database)
- [ ] Real flower catalog entered
- [ ] Production SMTP sender working (send a test OTP)
- [ ] Firebase service account of the production project; push tested on iOS and Android
- [ ] `GOOGLE_CLIENT_IDS` / `APPLE_CLIENT_IDS` set to the production apps
- [ ] Cron for `approve_flower_money`
- [ ] Strong admin password; never run `seed_dummy_data` on production
- [ ] Log rotation for `stripe_webhooks.log` and the Docker logs

---

## 13. Test data that needs real client values

**Many values in this project are currently test, demo or placeholder data.** The client must provide the real ones before launch:

| Area | Current (test) | Needed from the client |
|---|---|---|
| **Stripe** | Test-mode secret key (`sk_test_…`), test webhook secret, all payments and subscriptions are test objects, Connect accounts are test accounts | Live Stripe account (business details, bank), live publishable and secret keys, live webhook secrets (main + Connect), Connect activated, final currency |
| **Subscription plans** | Placeholder Basic $4.99/mo (3-day trial, 10 photos / 5 videos), Premium $9.99/mo (7-day trial, 50 / 20), Gold $89.99/yr (unlimited) | Final names, prices, billing intervals, trials, upload limits and descriptions |
| **Flower catalog** | Sample items | Real products, prices and images, plus how delivery is handled |
| **Email** | Developer Gmail + app password | Client's domain email or SMTP service and the "from" address |
| **Firebase** | Service account for project `inspirit-ca18b` | Confirm it is the client's production project, or provide its service account JSON |
| **Google sign-in** | Client IDs hard-coded as defaults in `settings.py` | Production iOS, Android and web OAuth client IDs |
| **Apple sign-in** | Bundle ID `com.inspiritmemora.inspirit` (default in `settings.py`) | Confirm the bundle ID; add a Services ID if web or Android Apple sign-in is needed |
| **Server** | Localhost, `DEBUG=True`, simple admin credentials | Domain, VPS, SSL, admin email |
| **Legal / support** | `support@example.com`, "MIT License" in Swagger | Support email, terms of service and privacy policy URLs |
| **Payout policy** | Platform fee 0%; Stripe fee deducted from the owner; flower money auto-approved after 24 h | Client to confirm the business rules (fees, approval window, refund policy) |

When the client delivers these values, put them in the production `.env` and `secrets/`. Never put them in code or git.
