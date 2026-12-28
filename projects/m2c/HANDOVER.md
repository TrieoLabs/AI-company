# HANDOVER - m2c
**Last Round:** 3/6 (03_TASK_BREAKDOWN.md)
**Updated (UTC):** 2026-12-28 06:56 UTC

# HANDOVER.md — Round 3 Summary & Next Phase Plan

### Key Decisions Locked
* **Tech Stack:** Go 1.22+ backend, PostgreSQL 16 database, Next.js 14 App Router UI, Meta WhatsApp Cloud API.
* **Outbox Pattern:** Transactional Outbox via PostgreSQL `FOR UPDATE SKIP LOCKED` locked for non-blocking, reliable async message dispatch.
* **Performance Budget:** Ingress HTTP handlers locked to a `<20ms` response target by executing Lead Upsert + Outbox creation in a single DB transaction.
* **Environment Configuration:** Centralized config standard established in `pkg/config/config.go` handling database credentials, secrets, and telephony tokens.

### Unresolved Risks
* **Webhook SLA:** Risk of response degradation during Exotel payload validation under burst missed-call traffic.
* **Meta Template Rejections:** Automated utility regex check needs strict validation to prevent Meta API template policy flagging.
* **Outbox Failure Handling:** Lack of explicit Dead-Letter Queue (DLQ) strategy for persistently failing WhatsApp API dispatches.

### Focus for Round 4 (Day 2 Execution)
* **SQL Migrations:** Execute migration scripts for `leads`, `outbox_messages`, and `inbound_replies` tables with proper indexing.
* **Ingress Handler:** Implement high-throughput HTTP handler for Exotel missed-call webhooks returning `<20ms`.
* **Outbox Worker:** Build the background polling loop utilizing `SKIP LOCKED` to safely pick up and process pending outbound messages.
* **Meta API Integration:** Develop the Meta WhatsApp Cloud API HTTP client with payload regex sanity checks.
