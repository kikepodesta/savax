# Functional Spec 02 — Payments, Stripe Connect & SAVAX Secure

## 1. Architecture & Multi-Provider Design
All payment operations MUST pass through `booking/services/payment_service.py`.
* Credentials and API keys are stored encrypted at rest in `PaymentProvider.credentials` (Fernet-encrypted JSON).
* All monetary amounts are stored and calculated as `INTEGER` in cents (`gross_amount`, `platform_fee`, `net_company_amount`).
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
  4. If cancelled within `Service.cancel_window_hrs`, the authorization is released (`REFUNDED` / cancelled intent) with zero charge to the client.

---

## 4. Anti-Chargeback Defense & Vertical Risk Isolation
* **Mandatory Legal Waiver:** Before confirming any paid checkout (Web Widget or Payment Link), the client must explicitly accept the cancellation policy and right-of-withdrawal waiver.
  * Store exact UTC timestamp in `Transaction.waiver_accepted_at` and client IP in `Transaction.waiver_ip_address` as compelling evidence for bank disputes.
* **`SPIRITUAL` Vertical Rules:**
  * Require upfront payment (`FULL_PREPAY`, `DEPOSIT`, or irrevocable methods like `BIZUM`).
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
3. On `payment_intent.succeeded` for a `HOLD` appointment: transition `Appointment.status` to `CONFIRMED`, increment `Client.total_spent`, and enqueue Celery confirmation & calendar sync tasks.

