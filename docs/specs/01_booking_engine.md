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
   * Subtract synced external calendar busy blocks (from `Company.external_calendar_sync` — Google/Outlook/iCal).
4. **Layer 4 — Service Segmentation & Rules:**
   * Required contiguous block = `Service.duration_mins + Service.buffer_mins`.
   * Exclude any slot starting in the past or inside the company's minimum advance booking window.
   * Return candidate start timestamps in UTC (formatted to `Company.timezone` at the API boundary).

---

## 3. Atomic Booking Creation & `HOLD` Flow (`BookingService`)
1. **Concurrency Lock:** Execute inside `django.db.transaction.atomic()`. Lock the target `Worker` row (or `Company` row if unassigned) and target `Tool` row (if applicable) using `select_for_update()`.
2. **Re-validate Slot:** Re-run conflict check against blocking appointments inside the lock. If a collision exists, raise a `SlotUnavailableError`.
3. **Client Resolution:** Look up `Client` by `(company_id, phone_e164)`. If not found, create a new `Client` record.
4. **Payment & Risk Evaluation:**
   * Base policy comes from `Service.payment_policy` (`FREE`, `DEPOSIT`, `FULL_PREPAY`, `AUTH_CAPTURE`).
   * **No-Show Protection Rule:** If `Client.no_show_count >= 2` (configurable per company) and the company has an active `PaymentProvider`, override `FREE` to require `DEPOSIT` or `FULL_PREPAY`.
   * **Package Redemption:** If `package_id` is provided, verify `Service.is_package_eligible = True`, `Package.status = ACTIVE`, `Package.remaining_sessions > 0`, and not expired. Atomically decrement `remaining_sessions` (set `EXHAUSTED` if it reaches `0`) and bypass upfront payment.
5. **Initial Appointment Status:**
   * **No payment required (or paid via `Package`):** Create `Appointment` with `status = CONFIRMED` and `hold_expires_at = None`.
   * **Payment required:** Create `Appointment` with `status = HOLD` and `hold_expires_at = now() + 15 minutes`.
6. **Post-Creation Side Effects (via `transaction.on_commit`):**
   * Generate a unique cryptographically secure `cancellation_token`.
   * If `CONFIRMED`: enqueue Celery tasks for confirmation message (WhatsApp/Email), external calendar sync, and scheduled reminders.
   * If `HOLD` from `VOICE_AI` or `WHATSAPP_AI`: enqueue Celery task to generate the payment link and send it to `Client.phone_e164`.

---

## 4. Expired `HOLD` Cleanup (Celery Beat)
* Periodic task running every 1 minute.
* Finds all `Appointment` rows where `status = HOLD` and `hold_expires_at <= now()`.
* Marks them as `CANCELLED_COMPANY` (recording reason: hold expired) and triggers the **Waitlist Rescue** check for that freed slot.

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
3. **15-Minute Priority Window:**
   * Select the first `WAITING` entry, update `status = NOTIFIED` and `notified_at = now()`.
   * Send a priority WhatsApp/SMS with a direct booking link valid for 15 minutes.
4. **Resolution:**
   * If the client books within 15 minutes -> update `WaitlistEntry.status = BOOKED`.
   * If 15 minutes elapse without booking -> Celery Beat updates `status = EXPIRED` and automatically notifies the next `WAITING` entry in the queue.

