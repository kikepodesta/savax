# AGENTS.md — SAVAX Technical Architecture & Engineering Rules

## 1. Project Overview & Stack
**SAVAX** ("Your business. Always on") is an AI-powered virtual secretary, booking, CRM, and payment protection platform for independent professionals and small businesses across four verticals: `WELLNESS`, `SPIRITUAL`, `BEAUTY`, and `PROFESSIONAL`.

* **Backend Core:** Python 3.12+, Django 5.x (served via Uvicorn ASGI), Django Ninja (REST API & Pydantic schemas), PostgreSQL 16 (with `psycopg` v3).
* **Authentication & Users:** `CustomUser` (`AbstractUser` with email as `USERNAME_FIELD`) configured from the initial migration. API authentication via JWT (`django-ninja-jwt`).
* **Async Tasks & Broker:** Celery + Redis (reminders, WhatsApp/SMS notifications, expired `HOLD` cleanup, waitlist rescue).
* **Real-Time Voice Worker:** FastAPI + **Pipecat** (Twilio Media Streams WebSocket, local **Silero VAD**, Deepgram Nova-3 STT, OpenAI LLM defaulting to `gpt-4o-mini` via `LLM_MODEL` env var, Cartesia Sonic TTS).
* **Payments:** Stripe Connect (Express accounts, Auth & Capture for SAVAX Secure, Tap to Pay SDK support) + modular `PAYMENT_PROVIDER` support.
* **Infrastructure & Deployment:** Monorepo running via `docker-compose.yml` for identical parity between local development and production VPS (IONOS Linux VPS with **Caddy** reverse proxy + automatic SSL).

---

## 2. Repository Structure (Monorepo)
Maintain strict separation between the transactional domain (Django) and the real-time voice streaming domain (Pipecat):

* `AGENTS.md` — Master architectural rules (this file)
* `docker-compose.yml` — Services: `postgres`, `redis`, `web` (Django + Uvicorn), `celery_worker`, `celery_beat`, `voice_worker`, `caddy`
* `.env.example` — Environment variables template
* `requirements.txt` — Python dependencies
* `core/` — Django project settings, ASGI/WSGI, root URLs, `CustomUser`
* `booking/` — Main business app:
  * `booking/models.py` — Canonical Data Model (Section 4)
  * `booking/services/` — Pure business logic (`BookingService`, `AvailabilityEngine`, `PaymentService`)
  * `booking/api/` — Django Ninja REST endpoints & Pydantic schemas
  * `booking/tasks.py` — Celery tasks & periodic beat jobs
* `voice_worker/` — Standalone FastAPI + Pipecat real-time voice service:
  * `voice_worker/main.py` — Twilio TwiML webhook (`/voice/incoming`) + WebSocket (`/voice/ws`)
  * `voice_worker/pipeline.py` — Pipecat pipeline (Silero VAD + Deepgram + OpenAI + Cartesia Sonic)
  * `voice_worker/tools.py` — Async tool calling bridged to Django ORM via `sync_to_async`

---

## 3. Core Engineering & Architectural Rules
1. **Single Source of Truth (`booking/services/`):** Never put availability calculations, appointment creation, or payment logic inside Django Ninja routes, schemas, or Pipecat pipelines. All channels (`WEB_WIDGET`, `WHATSAPP_AI`, `VOICE_AI`, `APP_MANUAL`) MUST call the same service layer (`BookingService`).
2. **Atomic Concurrency Control:** Appointment creation MUST wrap slot verification and `HOLD` creation inside `transaction.atomic()` using PostgreSQL row-level locking (`select_for_update()`) to prevent double bookings across simultaneous web, WhatsApp, and phone calls.
3. **15-Minute `HOLD` Window:** New bookings requiring payment start in `HOLD` status with `hold_expires_at = now() + 15 minutes`. A periodic Celery task releases expired `HOLD` rows and triggers `WaitlistEntry` notifications.
4. **Async Safety in `voice_worker`:** Because Pipecat runs on an `asyncio` audio loop, every Django ORM call inside `voice_worker/tools.py` MUST be wrapped with `asgiref.sync.sync_to_async`.
5. **Security & Secrets:** Never hardcode API keys or payment credentials. `PaymentProvider.credentials` MUST be encrypted at rest in PostgreSQL using a custom field backed by `cryptography.fernet` and `FIELD_ENCRYPTION_KEY` from `.env`. Always store monetary amounts as `INTEGER` in cents (e.g., `6000` = 60.00 EUR).
6. **Multi-Tenancy Isolation:** Every tenant-scoped query MUST filter explicitly by `company_id`.
7. **Naming Conventions:** All Django model classes MUST use PEP 8 `PascalCase` (e.g., `Company`, `BaseRule`, `WaitlistEntry`, `InteractionLog`) and explicit `db_table` in `snake_case`.

---

## 4. Canonical Data Model (PostgreSQL / Django ORM)
Follow these exact models, fields, types, and enums:

### Domain 1: Identity, Business & Subscription
* **`Company`** (`db_table = "company"`)
  * `id` (UUID, PK), `business_name` (VARCHAR), `slug` (VARCHAR, unique)
  * `vertical_type` (ENUM: `WELLNESS`, `SPIRITUAL`, `BEAUTY`, `PROFESSIONAL`)
  * `plan_id` (FK -> `Plan`)
  * `subscription_status` (ENUM: `ACTIVE`, `PAST_DUE`, `CANCELLED`)
  * `ai_phone_number` (VARCHAR, E.164, nullable), `forward_fallback_phone` (VARCHAR, E.164, nullable)
  * `whatsapp_business_id` (VARCHAR, nullable), `external_calendar_sync` (JSONB, default=dict)
  * `timezone` (VARCHAR, default=`Europe/Madrid`)
  * `created_at` (TIMESTAMPTZ), `updated_at` (TIMESTAMPTZ)
* **`Plan`** (`db_table = "plan"`)
  * `id` (UUID, PK), `name` (VARCHAR: `BASIC`, `PROFESSIONAL`, `INTEGRAL`), `setup` (JSONB), `data` (JSONB)
* **`Worker`** (`db_table = "worker"`)
  * `id` (UUID, PK), `company_id` (FK -> `Company`), `user_id` (FK -> `CustomUser`, nullable)
  * `name` (VARCHAR), `role` (ENUM: `OWNER`, `STAFF`), `is_active` (BOOLEAN, default=True)
* **`Tool`** (`db_table = "tool"`)
  * `id` (UUID, PK), `company_id` (FK -> `Company`), `name` (VARCHAR)
  * `type` (ENUM: `MATERIAL`, `MACHINE`), `is_active` (BOOLEAN, default=True)

### Domain 2: Catalog, Availability & CRM
* **`Service`** (`db_table = "service"`)
  * `id` (UUID, PK), `company_id` (FK -> `Company`), `name` (VARCHAR), `description` (TEXT, blank=True)
  * `duration_mins` (INTEGER), `buffer_mins` (INTEGER, default=0)
  * `price_amount` (INTEGER, cents), `currency` (VARCHAR(3), default=`EUR`)
  * `payment_policy` (ENUM: `FREE`, `DEPOSIT`, `FULL_PREPAY`, `AUTH_CAPTURE`)
  * `deposit_amount` (INTEGER, cents, default=0), `cancel_window_hrs` (INTEGER, default=24)
  * `is_package_eligible` (BOOLEAN, default=False)
  * `allowed_modalities` (`ArrayField(models.CharField)` with values: `IN_PERSON`, `ONLINE`, `PHONE`)
* **`BaseRule`** (`db_table = "base_rule"` — Recurring weekly schedule)
  * `id` (UUID, PK), `company_id` (FK -> `Company`), `worker_id` (FK -> `Worker`, nullable — `NULL` applies company-wide)
  * `day_of_week` (INTEGER, `0 = Monday ... 6 = Sunday`, matching Python `date.weekday()`)
  * `start_time` (TIME), `end_time` (TIME)
* **`ScheduleException`** (`db_table = "schedule_exception"` — Date-specific overrides / holidays / sick leave)
  * `id` (UUID, PK), `company_id` (FK -> `Company`), `worker_id` (FK -> `Worker`, nullable — `NULL` blocks entire company)
  * `date` (DATE), `is_blocked` (BOOLEAN, default=True), `custom_start` (TIME, nullable), `custom_end` (TIME, nullable)
* **`Client`** (`db_table = "client"`)
  * `id` (UUID, PK), `company_id` (FK -> `Company`), `full_name` (VARCHAR)
  * `phone_e164` (VARCHAR, indexed — primary lookup key for WhatsApp & Voice AI)
  * `email` (VARCHAR, nullable), `no_show_count` (INTEGER, default=0), `total_spent` (INTEGER, cents, default=0)
  * `gdpr_consent_at` (TIMESTAMPTZ, nullable), `notes` (TEXT, blank=True)
* **`Package`** (`db_table = "package"` — Session bundles & gift cards)
  * `id` (UUID, PK), `company_id` (FK -> `Company`), `client_id` (FK -> `Client`), `service_id` (FK -> `Service`)
  * `total_sessions` (INTEGER), `remaining_sessions` (INTEGER), `expires_at` (TIMESTAMPTZ, nullable)
  * `status` (ENUM: `ACTIVE`, `EXHAUSTED`, `EXPIRED`)

### Domain 3: Transactional Booking & Waitlist
* **`Appointment`** (`db_table = "appointment"`)
  * `id` (UUID, PK), `company_id` (FK -> `Company`), `worker_id` (FK -> `Worker`, nullable), `tool_id` (FK -> `Tool`, nullable)
  * `client_id` (FK -> `Client`), `service_id` (FK -> `Service`), `package_id` (FK -> `Package`, nullable)
  * `start_at` (TIMESTAMPTZ), `end_at` (TIMESTAMPTZ), `buffer_after_mins` (INTEGER, default=0)
  * `status` (ENUM: `HOLD`, `PENDING_PAYMENT`, `CONFIRMED`, `IN_PROGRESS`, `COMPLETED`, `CANCELLED_CLIENT`, `CANCELLED_COMPANY`, `NO_SHOW`)
  * `hold_expires_at` (TIMESTAMPTZ, nullable)
  * `booking_channel` (ENUM: `WEB_WIDGET`, `WHATSAPP_AI`, `VOICE_AI`, `APP_MANUAL`)
  * `modality` (ENUM: `IN_PERSON`, `ONLINE`, `PHONE`)
  * `external_cal_id` (VARCHAR, nullable), `cancellation_token` (VARCHAR, unique)
  * `client_notes` (TEXT, blank=True), `private_notes` (TEXT, blank=True)
  * `price_snapshot` (INTEGER, cents — `Service.price_amount` at booking time), `cancellation_reason` (ENUM, nullable — see `docs/specs/01_booking_engine.md` §8)
* **`WaitlistEntry`** (`db_table = "waitlist_entry"`)
  * `id` (UUID, PK), `company_id` (FK -> `Company`), `service_id` (FK -> `Service`), `worker_id` (FK -> `Worker`, nullable), `client_id` (FK -> `Client`)
  * `desired_date` (DATE), `time_range` (ENUM: `MORNING`, `AFTERNOON`, `ANY`)
  * `status` (ENUM: `WAITING`, `NOTIFIED`, `BOOKED`, `EXPIRED`), `notified_at` (TIMESTAMPTZ, nullable)

### Domain 4: Financial & AI Communications
* **`PaymentProvider`** (`db_table = "payment_provider"`)
  * `id` (UUID, PK), `company_id` (FK -> `Company`), `provider_type` (ENUM: `STRIPE_CONNECT`, `MERCADO_PAGO`, `OTHER`)
  * `credentials` (Fernet-encrypted JSON field), `extra_data` (JSONB, default=dict)
* **`Transaction`** (`db_table = "transaction"`)
  * `id` (UUID, PK), `company_id` (FK -> `Company`), `appointment_id` (FK -> `Appointment`, nullable), `package_id` (FK -> `Package`, nullable)
  * `payment_provider_id` (FK -> `PaymentProvider`), `payment_provider_intent_id` (VARCHAR, nullable)
  * `payment_method` (ENUM: `CARD`, `APPLE_GOOGLE_PAY`, `BIZUM`, `TAP_TO_PAY`, `PACKAGE_CREDIT`, `CASH`)
  * `payment_status` (ENUM: `UNPAID`, `AUTHORIZED`, `CAPTURED`, `PARTIAL_DEPOSIT`, `REFUNDED`, `DISPUTED`)
  * `gross_amount` (INTEGER, cents), `platform_fee` (INTEGER, cents), `net_company_amount` (INTEGER, cents), `currency` (VARCHAR(3), default=`EUR`)
  * `waiver_accepted_at` (TIMESTAMPTZ, nullable), `waiver_ip_address` (INET, nullable)
* **`InteractionLog`** (`db_table = "interaction_log"`)
  * `id` (UUID, PK), `company_id` (FK -> `Company`), `client_id` (FK -> `Client`, nullable), `appointment_id` (FK -> `Appointment`, nullable)
  * `channel` (ENUM: `VOICE_AI`, `WHATSAPP`, `SMS`, `EMAIL`), `direction` (ENUM: `INBOUND`, `OUTBOUND`)
  * `external_sid` (VARCHAR, nullable), `duration_seconds` (INTEGER, default=0)
  * `transcript_summary` (TEXT, blank=True), `recording_url` (VARCHAR, nullable)
  * `status` (ENUM: `COMPLETED`, `TRANSFERRED_HUMAN`, `FAILED`)

---

## 5. Development Workflow & Quality Standards
* Always write `pytest` unit and integration tests for `BookingService`, availability calculations, and webhook handlers.
* Keep `docker-compose.yml` production-ready for a 4–8 GB RAM Linux VPS (IONOS), including `healthcheck` directives on `postgres` and `redis`, Caddy reverse proxy, and full `SileroVADAnalyzer` enabled on `voice_worker`.
* Before opening a PR, run `python manage.py makemigrations --check --dry-run` and `pytest` to verify clean schema state and passing tests.
## 6. Functional Specifications Reference
Before implementing any epic, read the relevant business rules inside `docs/`:
* `docs/PRODUCT_OVERVIEW.md` — Product vision, verticals, and plan tiers.
* `docs/specs/01_booking_engine.md` — Availability engine, atomic `HOLD` flow, cancellations, and waitlist rescue.
* `docs/specs/02_payments_secure.md` — Stripe Connect Express, SAVAX Secure (Auth & Capture), anti-chargeback waiver, Tap to Pay, and packages.
* `docs/specs/03_ai_assistants.md` — Pipecat Voice AI pipeline, tool calling contracts, human transfer rules, and WhatsApp AI flow.

