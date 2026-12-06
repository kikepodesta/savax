# Functional Spec 02 — Payments, Stripe Connect & SAVAX Secure

## 1. Architecture & Multi-Provider Design
All payment operations MUST pass through `booking/services/payment_service.py`.
* Credentials and API keys are stored encrypted at rest in `PaymentProvider.credentials` (Fernet-encrypted JSON).
* All monetary amounts are stored and calculated as `INTEGER` in cents (`gross_amount`, `platform_fee`, `net_company_amount`). Every `Transaction` stores its ISO-4217 `currency` (VARCHAR(3), default `EUR`, copied from `Service.currency`), and every `Appointment` stores `price_snapshot` (cents) at booking time.
* Charges use Stripe **destination charges**: the PaymentIntent is created on the platform account with `transfer_data.destination = stripe_account_id` and `application_fee_amount = platform_fee`. `platform_fee` = `gross_amount * platform_fee_bps / 10000` (`Plan.data.platform_fee_bps`, fallback `PLATFORM_FEE_BPS` env).
* Default provider is `STRIPE_CONNECT` (Stripe Express accounts). Modular `OTHER` provider type is reserved for high-risk acquirers (e.g., dedicated processing for `SPIRITUAL` vertical if required).

---

## 2. Merchant Onboarding (Stripe Connect Express)
1. **Account Creation:** When a `Company` on `PROFESSIONAL` or `INTEGRAL` activates payments, `PaymentService` creates a Stripe Express account (`accounts.create`) and saves the `stripe_account_id` inside `PaymentProvider.extra_data`.
2. **KYC / DAC7 Link:** Generate a temporary onboarding link (`accountLinks.create`) so the professional completes identity verification (DNI/NIE/CIF), business category (MCC), bank IBAN, and EU DAC7 tax details directly in Stripe's hosted flow.
3. **Webhook Synchronization:** Listen to `account.updated` webhooks to update `charges_enabled` and `payouts_enabled` inside `PaymentProvider.extra_data`. Online payments remain disabled until `charges_enabled = True`.
4. **Prohibited Activities Compliance:** Platform Terms of Service strictly prohibit adult/sexual services or deceptive claims. Service catalog validation must block prohibited keywords/categories to protect the master Stripe Connect account.

---

## 3. Payment Policies & SAVAX Secure (`Service.payment_policy`)
Every `Service` defines its default checkout behavior:
* **`FREE`:** No upfront charge; appointment is confirmed immediately (unless overridden by the client's `no_show_count` risk rule).
* **`DEPOSIT`:** Charges `Service.deposit_amount` upfront via PaymentIntent. Remainder is collected in person (Tap to Pay / Cash) or via a follow-up link.
* **`FULL_PREPAY`:** Charges 100% of `Service.price_amount` upfront.
* **`AUTH_CAPTURE` (SAVAX Secure):**
  1. Creates a Stripe PaymentIntent with `capture_method="manual"` (funds are authorized/held, not yet captured).
  2. `Transaction.payment_status` is set to `AUTHORIZED` and `Appointment.status` to `CONFIRMED`.
  3. Upon service completion (or automated post-session trigger), `PaymentService` captures the funds (`CAPTURED`) and transfers `net_company_amount` to the connected account while retaining `platform_fee`.
  4. If cancelled within `Service.cancel_window_hrs`, the authorization is released (`REFUNDED` / cancelled intent) with zero charge to the client. If cancelled outside the window, or marked `NO_SHOW`, the authorization is captured as the penalty.
  5. **Authorization horizon:** card authorizations expire after ~7 days. `AUTH_CAPTURE` bookings are therefore limited to start at most `AUTH_CAPTURE_MAX_ADVANCE_DAYS` (default `5`) days ahead (enforced by `AvailabilityEngine`, `BookingService.create` and `reschedule`). Automatic re-authorization (saved card + off-session re-auth) is a possible later extension; the MVP enforces the limit.
  6. **Auto-capture safety net:** a Celery Beat job captures `AUTHORIZED` transactions whose appointment ended more than `AUTO_CAPTURE_AFTER_HOURS` (default `12`) ago and marks the appointment `COMPLETED`, so authorizations are never lost by expiry.
  7. The authorization is confirmed by the `payment_intent.amount_capturable_updated` webhook (manual-capture intents never emit `succeeded` until captured).

---

## 4. Anti-Chargeback Defense & Vertical Risk Isolation
* **Mandatory Legal Waiver:** Before confirming any paid checkout (Web Widget or Payment Link), the client must explicitly accept the cancellation policy and right-of-withdrawal waiver.
  * Store exact UTC timestamp in `Transaction.waiver_accepted_at` and client IP in `Transaction.waiver_ip_address` as compelling evidence for bank disputes.
* **`SPIRITUAL` Vertical Rules** (isolated in `booking/services/vertical_rules.py`):
  * Require upfront payment (`FULL_PREPAY`, `DEPOSIT`, or irrevocable methods like `BIZUM`). `FREE` and `AUTH_CAPTURE` are coerced to an upfront policy at booking time, and the panel only offers `DEPOSIT` / `FULL_PREPAY` for these companies.
  * The disclaimer must be explicitly accepted (checkbox) in addition to the waiver; checkout is rejected otherwise.
  * Display mandatory disclaimer at checkout: *"Entertainment and personal development purposes only; no guaranteed outcomes."*
  * Keep payment risk configuration and acquirer routing isolated from low-risk verticals (`WELLNESS`, `BEAUTY`, `PROFESSIONAL`).

---

## 5. In-Person Billing (`TAP_TO_PAY`) & Session Bundles (`PACKAGE`)
* **Tap to Pay (SAVAX App):** Expose Django Ninja endpoints to generate Stripe Terminal connection tokens and create `card_present` PaymentIntents routed to the `Company`'s connected account. Supports settling remaining balances on `DEPOSIT` appointments or walk-in sessions.
* **Session Packages (`Package`):**
  * Purchasing a bundle creates a `Transaction` (`package_id` populated) and a `Package` with `status = ACTIVE` and `remaining_sessions = total_sessions`.
  * Redeeming a session during booking creates a `Transaction` with `payment_method = PACKAGE_CREDIT` and `gross_amount = 0`, decrementing `remaining_sessions` atomically.

---

## 6. Webhook Handling & Idempotency
All Stripe webhooks (`payment_intent.succeeded`, `payment_intent.payment_failed`, `charge.refunded`, `charge.dispute.created`, `account.updated`) MUST:
1. Verify the Stripe signature header (`STRIPE_WEBHOOK_SECRET`).
2. Be strictly idempotent (check current `Transaction.payment_status` before mutating state).
3. Record every processed Stripe `event.id` in `WebhookEvent` (unique) so replays are dropped before any state check.
4. On `payment_intent.succeeded` (or `amount_capturable_updated` for `AUTH_CAPTURE`) for a `HOLD` appointment: transition `Appointment.status` to `CONFIRMED`, set `Transaction.payment_status` (`PARTIAL_DEPOSIT` for `DEPOSIT`, `CAPTURED` for `FULL_PREPAY`, `AUTHORIZED` for `AUTH_CAPTURE`), increment `Client.total_spent` by the captured amount, and enqueue Celery confirmation & calendar sync tasks.
5. **Late payment after HOLD expiry** (Spec 01 §7): if the appointment is already `CANCELLED_COMPANY` because its HOLD expired, lock the `Worker`/`Tool` rows and re-check the slot:
   * Still free -> re-confirm the appointment (`CONFIRMED`) and record the payment as in step 4.
   * Re-occupied -> automatic full refund (`Refund.create`) or authorization release (`PaymentIntent.cancel`) for `AUTH_CAPTURE`; `Transaction.payment_status = REFUNDED`; `Appointment.cancellation_reason = LATE_PAYMENT_REFUNDED`; notify the client with a waitlist offer for that date.
6. `payment_intent.payment_failed` leaves the appointment in `HOLD` (the client may retry until it expires). `charge.refunded` -> `REFUNDED`; `charge.dispute.created` -> `DISPUTED`. Each transition is skipped if the transaction is already in the target state.


---

## 7. Mercado Pago (Mexico & Argentina)
`booking/services/mercadopago.py`, `ProviderType.MERCADO_PAGO`. Available where `core/countries.py` lists `MERCADO_PAGO` (`MX`, `AR`); Stripe Connect is not offered in `AR`.
1. **Onboarding (marketplace OAuth):** the professional is redirected to `auth.mercadopago.com/authorization` (`platform_id=mp`, signed `state` with the company id, 1 h max age). The callback `/gestion/payments/mercadopago/callback/` exchanges the code (`/oauth/token`) and stores `access_token`, `refresh_token` and `public_key` in the Fernet-encrypted `PaymentProvider.credentials`; `extra_data.charges_enabled = True`.
2. **Checkout Pro:** a preference is created with the seller's token. It carries `marketplace_fee = platform_fee`, `external_reference = Transaction.id`, `notification_url = /api/webhooks/mercadopago`, and an expiry equal to `hold_expires_at`; the waiver timestamp and IP are stored as for Stripe.
3. **Webhooks:** `x-signature` is validated with the SDK `WebhookSignatureValidator` (`MERCADOPAGO_WEBHOOK_SECRET`). Deliveries are deduplicated in `WebhookEvent` (`mp:<x-request-id>:<data.id>`), the payment is fetched with the seller's token, and `approved` reuses the shared reconciliation (`PaymentService._on_intent_paid`), including the late-payment re-confirm or automatic refund. `refunded` maps to `REFUNDED` and `charged_back` to `DISPUTED`.
4. **Policies:** `AUTH_CAPTURE` (SAVAX Secure) is Stripe-only. In countries without Stripe it is coerced to `FULL_PREPAY` and hidden in the service form.
