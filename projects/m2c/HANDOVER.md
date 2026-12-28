# HANDOVER - m2c
**Last Round:** 2/6 (02_ARCH_DEBATE.md)
**Updated (UTC):** 2026-12-28 06:53 UTC

# HANDOVER.md — Round 2 Summary & Round 3 Execution Plan

## 1. Key Decisions Locked
* **Architecture Stack:** Converged on a single Go 1.22 binary deployment backed by PostgreSQL 16 and a Next.js 14 mobile dashboard, rejecting complex queue infrastructure (RabbitMQ/SQS/Envoy) to maintain a ~$7/mo operational budget.
* **Async Task Processing:** Replaced external message brokers with a PostgreSQL transactional outbox pattern using `SELECT ... FOR UPDATE SKIP LOCKED` polled by internal Go goroutines.
* **Telephony Isolation:** Standardized provider ingestion behind a Go `TelephonyAdapter` interface (handling Exotel, Knowlarity, SIP), locking webhook response times to strictly `<20ms` HTTP `200 OK`.
* **Meta Utility Rate Guardrail:** Implemented a runtime regex filter on template variables to block marketing terms (`offer`, `discount`, `free`), enforcing Meta Utility tier pricing (₹0.115 vs ₹0.86).
* **Lead Scoring Pipeline:** Approved an in-memory Go rule scoring engine to dynamically classify patient WhatsApp replies into `HOT`, `WARM`, and `COLD` triage states.

## 2. Unresolved Risks
* **Single Point of Failure (PostgreSQL):** Combining state DB and outbox queue into a single Postgres instance risks total ingestion halt if database connection pools exhaust during high-burst periods.
* **Regex Over-Filtering:** Rigid runtime keyword rejection could block valid transactional patient queries, causing false-positive message drops in the outbox queue.
* **Meta API Rate-Limiting:** Potential throttling during peak clinic non-operational hours (e.g., 1–3 PM, 7–9 PM bursts) without a fully defined adaptive backoff policy.

## 3. Focus for Round 3
* **Database DDL & Migration Files:** Write production-ready SQL migrations (`000001_init.up.sql`) covering core tables (`tenants`, `leads`, `outbox_messages`), indexes, and transaction boundaries.
* **Go Code Interface Specifications:** Define explicit Go interface types for `TelephonyAdapter`, outbox worker event handlers, and Meta Cloud API HTTP wrapper clients.
* **Operator Dashboard Integration:** Outline Next.js 14 PWA design, real-time update strategy (SSE/WebSockets), and operator manual override endpoints.
