# SAVAX — Product Overview, Verticals & Plan Tiers

## 1. Product Vision & Four Core Pillars
**SAVAX** (*"Your business. Always on."*) is an AI-powered virtual secretary and operational management platform for independent professionals and small businesses. It replaces fragmented tools by unifying four pillars under the professional's own brand (no marketplace lock-in):

1. **Agenda & Smart Bookings:** 24/7 real-time availability, web booking widget, two-way external calendar sync (Google/Outlook/iCal), atomic slot locking, and automated waitlist rescue.
2. **Payments & SAVAX Secure:** Online prepayments, deposits, session packages, Tap to Pay in-person billing (SAVAX App), and anti-chargeback protection (Auth & Capture + legal waiver).
3. **24/7 AI Attention:** Autonomous conversational agents over **WhatsApp** and **Voice Phone Calls** (Pipecat + Twilio) that answer FAQs, check live availability, book appointments, and send payment links.
4. **Admin & CRM:** Centralized client history, no-show risk tracking, automated omnichannel reminders, and business/revenue analytics.

---

## 2. Target Verticals (`Company.vertical_type`)
The platform shares a single codebase, adapting defaults, copy, and legal clauses per vertical:

* **`WELLNESS`** (Massage therapists, reflexologists, acupuncturists, holistic therapists):
  * Focus on recurring appointments, session bundles (`Package`), buffers between sessions, and deposit protection.
  * Sensitive health/wellness data requires explicit GDPR consent (`Client.gdpr_consent_at`).
* **`SPIRITUAL`** (Tarot readers, astrologers, psychics, holistic guidance):
  * Supports `IN_PERSON`, `PHONE`, and `ONLINE` modalities.
  * High chargeback risk: requires upfront payment (`FULL_PREPAY`, `DEPOSIT`, or irrevocable methods like Bizum) and mandatory legal disclaimer at checkout (*"Entertainment and personal development purposes only; no guaranteed outcomes"*) plus explicit right-of-withdrawal waiver (`Transaction.waiver_accepted_at`).
  * Must remain isolated in payment risk configuration from low-risk verticals.
* **`BEAUTY`** (Estheticians, hairdressers, beauty salons):
  * Heavy use of multi-staff (`Worker`), shared equipment/rooms (`Tool`), session packages, and waitlist rescue for last-minute cancellations.
* **`PROFESSIONAL`** (Consultants, advisors, lawyers):
  * Focus on online/in-person consultations, strict calendar sync, upfront consultation fees, and professional email/WhatsApp reminders.

---

## 3. Plan Tiers & Feature Matrix (`Plan.name`)
Feature access and limits are controlled via `Plan.setup` and `Plan.data` (JSONB):

* **`BASIC`:**
  * Single professional (`OWNER`), public brandable Web Booking Widget, base schedule (`BaseRule`) and exceptions (`ScheduleException`).
  * Manual appointment management, automated basic confirmations/reminders (Email/SMS).
  * Basic analytics: created vs. cancelled appointments, weekly activity.
* **`PROFESSIONAL`:**
  * Everything in `BASIC` plus multi-staff (`Worker`) and resource/equipment management (`Tool`).
  * Online payments via Stripe Connect (`FREE`, `DEPOSIT`, `FULL_PREPAY`, `AUTH_CAPTURE`), Tap to Pay via SAVAX App, session bundles (`Package`), and automated `WaitlistEntry` rescue.
  * Advanced analytics: confirmed/modified/paid metrics and revenue tracking.
* **`INTEGRAL`:**
  * Everything in `PROFESSIONAL` plus 24/7 **WhatsApp AI Assistant** and 24/7 **Voice AI Secretary** (Pipecat + Twilio).
  * Automated payment links sent via WhatsApp during/after AI calls and chats.
  * Full `InteractionLog` tracking (transcripts, summaries, recordings, and billable AI voice minutes).

