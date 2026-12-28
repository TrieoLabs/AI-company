# HANDOVER - m2c
**Last Round:** 1/6 (01_VISION_AND_PRD.md)
**Updated (UTC):** 2026-12-28 06:43 UTC

# HANDOVER.md — Project `m2c` (Round 1 Summary)

### Key Decisions Locked
* **Architecture & Core Stack:** Core engine built on Go, Postgres (Multi-tenant), and Next.js (Mobile-first PWA). Strict design principle: 95% shared engine, 5% vertical wrapper, 0% hardcoded rules/strings.
* **Webhook Ingestion SLA:** Ingress must respond with `HTTP 200 OK` in `< 100ms` via a unified `TelephonyAdapter` interface. Events are enqueued immediately using a Postgres Transactional Outbox pattern.
* **Meta Unit Economics Protection:** Initial WhatsApp templates locked strictly to Utility tier (~₹0.115) to prevent Meta reclassification to Marketing tier (~₹0.86, a 7.5x cost multiplier).
* **P0 Lead Scoring:** Native Go rule engine driven by DB-configured regex/keyword lists (`HOT`, `WARM`, `COLD`). Python NLP/LLM microservices are explicitly deferred to P1.
* **Mobile-First Operator UX:** Desktop CRM rejected in favor of a zero-friction Next.js PWA focused on two primary actions: `[Call Back (tel:)]` and `[Open WhatsApp (wa.me/)]`.
* **Deferred Scope:** Explicitly excluded from P0: Multi-agent AI conversational loops, Practo/Eka Care EMR slot booking, native mobile apps, and payment gateway links.

### Unresolved Risks
* **Telephony Payload Fragmentation:** Inconsistent webhooks from Delhi NCR legacy PBXs, Airtel/Jio landlines, and basic SIM forwarding (`*61*`/`*67*`) may cause payload parsing edge cases or high duplicate rates.
* **Meta Template Reclassification:** Dynamic parameter injection in template bodies still carries a baseline risk of automated trigger flags by Meta's compliance bots.
* **Outbox Delivery Strategy:** Retry limits, backoff strategies, and Dead-Letter Queue (DLQ) policies for Meta API rate-limiting/outages remain undefined.

### Focus for Round 2
* **Interface Contracts:** Define Go code signatures for `TelephonyAdapter` and concrete payload schemas for Exotel, Knowlarity, and Generic SIP adapters.
* **Database & Outbox Schema:** Draft the Postgres schema for tenant isolation, lead upserts, outbox message status queues, and DB-driven regex rules.
* **Outbox Worker & Meta API Spec:** Define the async worker execution loop (locking mechanism, retry backoff, Meta Cloud API HTTP payload generation).
