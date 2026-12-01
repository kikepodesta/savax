# Functional Spec 01 — Booking Engine, Availability & Waitlist Rescue

## 1. Architecture Principle
All booking channels (`WEB_WIDGET`, `WHATSAPP_AI`, `VOICE_AI`, `APP_MANUAL`) MUST invoke the same service layer inside `booking/services/`:
* `AvailabilityEngine`: Pure slot calculation logic.
* `BookingService`: Atomic reservation, rescheduling, cancellation, and waitlist triggers.

---

## 2. Four-Layer Availability Engine (`AvailabilityEngine`)
When computing available start times for `(company_id, service_id, target_date, worker_id=None, tool_id=None)`, evaluate four sequential layers in the `Company.timezone`:

1. **Layer 1 — Base Schedule (`BaseRule`):**
   * Convert `target_date` to `day_of_week` (`0 = Monday ... 6 = Sunday`).
   * Fetch recurring intervals for `company_id`. If `worker_id` is specified and has worker-specific rules, use them; otherwise fall back to company-wide rules (`worker_id IS NULL`).
2. **Layer 2 — Date Overrides (`ScheduleException`):**
   * Query exceptions for `company_id` and `date = target_date` where `worker_id IS NULL` OR `worker_id = target_worker_id`.
   * If any company-wide exception has `is_blocked = True`, return no slots.
   * If a worker-specific exception has `is_blocked = True`, exclude that worker.
   * If `is_blocked = False` and `custom_start` / `custom_end` are set, replace Layer 1 intervals with the custom window.
3. **Layer 3 — Subtract Occupied Time:**
   * Query blocking `Appointment` rows for the worker (and tool, if applicable) on `target_date` whose status is in:
     * `CONFIRMED`, `PENDING_PAYMENT`, `IN_PROGRESS`
     * `HOLD` **only if** `hold_expires_at > now()`
   * Each blocking appointment occupies `[start_at, end_at + buffer_after_mins]`.
   * `HOLD` rows include **Waitlist priority HOLDs** (Section 6): a slot offered to a `NOTIFIED` waitlist client stays blocked for everyone else during the 15-minute window.
   * Subtract synced external calendar busy blocks (from `Company.external_calendar_sync` — Google/Outlook/iCal) through the `ExternalCalendarBusyProvider` interface (`booking/services/external_calendar.py`). **MVP:** the interface is a stub that returns no busy blocks; real two-way sync is a later phase.
4. **Layer 4 — Service Segmentation & Rules:**
   * Required contiguous block = `Service.duration_mins + Service.buffer_mins`.
   * Exclude any slot starting in the past or inside the company's minimum advance booking window (`Company.min_advance_booking_mins`, default `60`).
   * **`AUTH_CAPTURE` horizon:** if the effective payment policy is `AUTH_CAPTURE`, exclude slots starting more than `AUTH_CAPTURE_MAX_ADVANCE_DAYS` (default `5`) days from `now()`. Card authorizations expire after ~7 days, so the authorization must still be valid at service time (see Spec 02 §3).
   * Return candidate start timestamps in UTC (formatted to `Company.timezone` at the API boundary).

---

## 3. Atomic Booking Creation & `HOLD` Flow (`BookingService`)
1. **Concurrency Lock:** Execute inside `django.db.transaction.atomic()`. Lock the target `Worker` row (or `Company` row if unassigned) and target `Tool` row (if applicable) using `select_for_update()`.
2. **Re-validate Slot:** Re-run conflict check against blocking appointments inside the lock. If a collision exists, raise a `SlotUnavailableError`.
3. **Client Resolution:** Look up `Client` by `(company_id, phone_e164)`. If not found, create a new `Client` record.
4. **Payment & Risk Evaluation:**
   * Base policy comes from `Service.payment_policy` (`FREE`, `DEPOSIT`, `FULL_PREPAY`, `AUTH_CAPTURE`).
   * **No-Show Protection Rule:** If `Client.no_show_count >= Company.no_show_threshold` (default `2`) and the company has an active `PaymentProvider` (`charges_enabled = True`), override `FREE` to `DEPOSIT` (when `Service.deposit_amount > 0`) or `FULL_PREPAY` otherwise. `AUTH_CAPTURE` is also upgraded to `FULL_PREPAY` for these clients.
   * **`SPIRITUAL` Vertical Isolation:** For `Company.vertical_type = SPIRITUAL`, upfront payment is mandatory: `FREE` and `AUTH_CAPTURE` are coerced to `FULL_PREPAY` (or `DEPOSIT` if a deposit is configured) and the checkout disclaimer must be accepted (Spec 02 §4). These rules live in an isolated module (`booking/services/vertical_rules.py`).
   * **Payments not enabled:** if the effective policy requires payment and the company has no active `PaymentProvider`, the booking is rejected (`PaymentsNotEnabledError`) instead of silently downgrading to `FREE`.
   * **Package Redemption:** If `package_id` is provided, verify `Service.is_package_eligible = True`, `Package.status = ACTIVE`, `Package.remaining_sessions > 0`, and not expired. Atomically decrement `remaining_sessions` (set `EXHAUSTED` if it reaches `0`) and bypass upfront payment.
5. **Initial Appointment Status:**
   * **No payment required (or paid via `Package`):** Create `Appointment` with `status = CONFIRMED` and `hold_expires_at = None`.
   * **Payment required:** Create `Appointment` with `status = HOLD` and `hold_expires_at = now() + 15 minutes`.
   * **Price snapshot:** Every `Appointment` stores `price_snapshot` (INTEGER, cents) = `Service.price_amount` at booking time, so later catalog price changes never alter what was agreed with the client (refunds, captures and analytics use the snapshot).
6. **Post-Creation Side Effects (via `transaction.on_commit`):**
   * Generate a unique cryptographically secure `cancellation_token`.
   * If `CONFIRMED`: enqueue Celery tasks for confirmation message (WhatsApp/Email), external calendar sync, and scheduled reminders.
   * If `HOLD` from `VOICE_AI` or `WHATSAPP_AI`: enqueue Celery task to generate the payment link and send it to `Client.phone_e164`.

---

## 4. Expired `HOLD` Cleanup (Celery Beat)
* Periodic task running every 1 minute.
* Finds all `Appointment` rows where `status = HOLD` and `hold_expires_at <= now()`.
* Marks them as `CANCELLED_COMPANY` with `Appointment.cancellation_reason = HOLD_EXPIRED` and triggers the **Waitlist Rescue** check for that freed slot.
* If the expired `HOLD` was a **waitlist priority HOLD** (Section 6), the reason is `WAITLIST_HOLD_EXPIRED`, the linked `WaitlistEntry` moves to `EXPIRED`, and the rescue continues with the next `WAITING` entry.
* A payment that succeeds **after** the HOLD expired is reconciled by the late-payment flow (Section 7).

---

## 5. Client Self-Service: Reschedule & Cancel
Clients manage bookings via a magic link using `Appointment.cancellation_token` (or via WhatsApp/Voice AI):

* **Within Cancellation Window** (`now() <= start_at - Service.cancel_window_hrs`):
  * Free cancellation or rescheduling allowed.
  * If a deposit/prepayment or `AUTH_CAPTURE` exists, trigger automatic refund or authorization release via `PaymentService`.
  * If booked with a `Package`, restore `+1` to `Package.remaining_sessions` (and revert status to `ACTIVE` if it was `EXHAUSTED`).
* **Outside Cancellation Window** (`now() > start_at - Service.cancel_window_hrs`):
  * Inform the client of penalty / deposit forfeiture before confirming cancellation.
  * Deposit is retained per business policy; no automatic refund is issued.
* **Freed Slot Event:** Every cancellation sets `status = CANCELLED_CLIENT` (or `CANCELLED_COMPANY`), removes the external calendar event, and immediately triggers the **Waitlist Rescue** flow.

---

## 6. Smart Waitlist Rescue (`WaitlistEntry`)
1. **Registration:** When a desired date has no free slots, the client joins the waitlist with `(company_id, service_id, worker_id, desired_date, time_range)` where `time_range` is `MORNING` (< 14:00 local), `AFTERNOON` (>= 14:00 local), or `ANY`. Initial status: `WAITING`.
2. **Slot Freed Trigger:** When an appointment is cancelled or a `HOLD` expires, Celery queries `WaitlistEntry` matching `company_id`, `service_id`, `desired_date`, compatible `time_range` (`ANY` or matching period), and compatible `worker_id` (`NULL` or matching worker), ordered FIFO by creation time.
3. **15-Minute Priority Window (implemented as a blocking HOLD):**
   * Inside `transaction.atomic()` with the `Worker` (and `Tool`) rows locked, re-validate that the freed slot is still free. If it was re-occupied in the meantime, stop the rescue.
   * Select the first matching `WAITING` entry (FIFO by `created_at`), update `status = NOTIFIED` and `notified_at = now()`.
   * Create an `Appointment` for the waitlist client on the freed slot with `status = HOLD`, `hold_expires_at = now() + 15 minutes`, `booking_channel = WEB_WIDGET`, and link it via `WaitlistEntry.hold_appointment`. Because it is a live `HOLD`, Layer 3 blocks the slot for every other channel during the window.
   * Send a priority notification (Email in MVP; WhatsApp/SMS in phase 2) with a direct link (`/b/<cancellation_token>/`) to claim the slot.
4. **Resolution:**
   * Client claims within 15 minutes -> if no payment is required the HOLD becomes `CONFIRMED`; otherwise the standard checkout runs against the same HOLD. On confirmation, `WaitlistEntry.status = BOOKED`.
   * 15 minutes elapse without claiming -> the HOLD cleanup (Section 4) cancels the HOLD (`WAITLIST_HOLD_EXPIRED`), sets the entry to `EXPIRED`, and automatically notifies the next `WAITING` entry in the queue (creating a new priority HOLD).

---

## 7. Late Payment After HOLD Expiry
A `payment_intent.succeeded` (or `payment_intent.amount_capturable_updated` for `AUTH_CAPTURE`) webhook can arrive after the 15-minute HOLD expired and the cleanup already set the appointment to `CANCELLED_COMPANY` (`HOLD_EXPIRED` / `WAITLIST_HOLD_EXPIRED`). `PaymentService` reconciles it inside `transaction.atomic()` with the `Worker`/`Tool` rows locked:
1. **Slot still free** (no other blocking appointment overlaps `[start_at, end_at + buffer_after_mins]`): re-confirm the same appointment (`status = CONFIRMED`, `hold_expires_at = None`, `cancellation_reason` cleared), record the payment, and enqueue the normal confirmation side effects. A linked `WaitlistEntry` becomes `BOOKED`.
2. **Slot re-occupied:** issue an automatic full refund (or release the authorization for `AUTH_CAPTURE`), set `Transaction.payment_status = REFUNDED`, keep the appointment cancelled with `cancellation_reason = LATE_PAYMENT_REFUNDED`, and send the client a notice offering to join the waitlist for that date (pre-filled waitlist link).
The flow is idempotent: replays of the same event are no-ops once the `Transaction` is no longer `UNPAID`.

---

## 8. Data Model Additions (beyond AGENTS.md §4 baseline)
* `Appointment.price_snapshot` (INTEGER, cents), `Appointment.payment_policy` (effective policy after vertical / no-show rules, snapshotted at booking time), `Appointment.cancellation_reason` (ENUM: `HOLD_EXPIRED`, `WAITLIST_HOLD_EXPIRED`, `CLIENT_REQUEST`, `COMPANY_REQUEST`, `LATE_PAYMENT_REFUNDED`, nullable), `created_at`, `updated_at`.
* `WaitlistEntry.hold_appointment` (FK -> `Appointment`, nullable), `created_at` (FIFO ordering).
* `Company.no_show_threshold` (INTEGER, default `2`), `Company.min_advance_booking_mins` (INTEGER, default `60`).
* `Service.required_tool` (FK -> `Tool`, nullable) — when set, bookings lock and occupy that tool.
* `Client` is unique on `(company_id, phone_e164)`.
* `Company.country` (ENUM: `ES`, `MX`, `AR`, default `ES`) — drives currency (`EUR`/`MXN`/`ARS`, copied to `Service.currency`), phone parsing region, default language (`es`/`es-mx`/`es-ar`), legal checkout texts and available payment providers (`core/countries.py`). Stripe Connect is offered in `ES` and `MX`; `AR` requires Mercado Pago.

