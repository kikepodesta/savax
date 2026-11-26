# Functional Spec 03 — AI Assistants (Voice Pipecat + WhatsApp)

## 1. Core Design Principle
AI assistants (`VOICE_AI` and `WHATSAPP_AI`, available on the `INTEGRAL` plan) are strictly **conversational interfaces** over the transactional Django domain (`booking/services/`).
* AI agents MUST NEVER invent prices, durations, policies, or available time slots.
* Every state-changing action MUST execute through the shared `BookingService` and `AvailabilityEngine`.
* All interactions are logged in `InteractionLog` for auditability, CRM history, and billable AI voice minute tracking (`duration_seconds`).

---

## 2. Voice AI Secretary (`voice_worker/` — Pipecat + Twilio)

### A. Pipeline Stack
* **Telephony:** Twilio Voice Media Streams (`mulaw` 8kHz mono via WebSocket `/voice/ws`).
* **VAD:** Local `SileroVADAnalyzer` enabled for low-latency turn detection and natural barge-in (`allow_interruptions=True`).
* **STT:** Deepgram Nova-3 (`language="es"`).
* **LLM:** OpenAI (`gpt-4o-mini` default via `LLM_MODEL` env var) with strict tool calling.
* **TTS:** Cartesia Sonic (`language="es"`).

### B. Call Lifecycle
1. **Inbound Routing (`POST /voice/incoming`):**
   * Twilio sends `To`, `From`, `CallSid`, and optional `ForwardedFrom` (for pilot mobile call forwarding).
   * Return TwiML `<Connect><Stream url="wss://{host}/voice/ws">` passing call metadata as `<Parameter>` tags.
2. **Tenant & Client Resolution (via `sync_to_async`):**
   * Resolve `Company` by matching `ai_phone_number` against `To` (or `ForwardedFrom`).
   * Look up `Client` by `(company_id, phone_e164=From)`.
   * Create an initial `InteractionLog` (`channel=VOICE_AI`, `direction=INBOUND`, `external_sid=CallSid`).
3. **Dynamic System Prompt Injection:**
   * Inject `Company.business_name`, `vertical_type`, active `Service` catalog (names, durations, prices, deposit amounts), and `Client.full_name` if recognized.
   * Enforce conversational brevity: maximum 2 short sentences per turn.
   * **Mandatory GDPR Opening:** The greeting MUST briefly identify the speaker as the business's automated virtual assistant and note that data is processed to manage the appointment.
   * **Data Minimization:** Never ask for credit card numbers or sensitive clinical details over voice.
4. **Post-Call Cleanup:**
   * On WebSocket disconnect, update `InteractionLog` with `duration_seconds`, `status` (`COMPLETED`, `TRANSFERRED_HUMAN`, or `FAILED`), and enqueue a Celery task to generate `transcript_summary`.

### C. Voice Tool Calling Contract (`voice_worker/tools.py`)
Every tool wraps Django ORM / service calls with `asgiref.sync.sync_to_async`:
* `check_availability(company_id, service_id, date_str, time_range=None)` -> Returns up to 4 real available slots from `AvailabilityEngine`.
* `create_hold_booking(company_id, service_id, start_at_iso, client_name, client_phone)` -> Calls `BookingService` with `booking_channel=VOICE_AI`. If payment is required, creates a 15-minute `HOLD` and enqueues Celery to send the Stripe payment link via WhatsApp/SMS.
* `get_client_appointments(company_id, client_phone)` -> Lists upcoming `CONFIRMED` or `HOLD` appointments for the caller.
* `cancel_or_reschedule_appointment(company_id, appointment_id, action, new_start_at_iso=None)` -> Enforces `Service.cancel_window_hrs` rules before mutating state.
* `transfer_to_human(call_sid, company_id, reason)` -> Uses Twilio REST API to redirect the live call (`<Dial>`) to `Company.forward_fallback_phone` and marks `InteractionLog.status = TRANSFERRED_HUMAN`.

### D. Human Escalation Rules (`transfer_to_human`)
Trigger immediate transfer to `Company.forward_fallback_phone` when:
1. The caller explicitly asks to speak with the professional.
2. The LLM detects anger, a payment dispute, or a sensitive clinical/personal matter outside administrative scope.
3. Speech recognition fails twice consecutively due to poor signal or heavy background noise.

---

## 3. WhatsApp AI Assistant (`WHATSAPP_AI`)
* **Inbound Webhook:** Receives messages from WhatsApp Business API, resolves `Company` via `whatsapp_business_id` and `Client` via `phone_e164`.
* **Capabilities:** Shares the exact same tool set as Voice AI (`check_availability`, `create_hold_booking`, `get_client_appointments`, `cancel_or_reschedule_appointment`) plus FAQ answering.
* **Payment Flow:** When a booking requires a deposit or prepayment, the assistant sends the generated checkout link directly in the WhatsApp thread. Once Stripe confirms payment via webhook, Celery sends an automatic confirmation message in the same thread.
* **Audit:** Every inbound/outbound thread event is recorded in `InteractionLog` (`channel=WHATSAPP`).

