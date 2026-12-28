# Round 2: Principal Architect (challenged by DevOps/Cost Lead)
**Project:** `m2c`  
**Generated (UTC):** 2026-12-28 06:53 UTC

---

# Round 2: Technical Architecture & System Specs (02_ARCHITECTURE_AND_DESIGN.md)

**Project:** `m2c` (Missed Call to WhatsApp Engine)  
**Target Deployment:** Delhi NCR Clinics & Local Services (Solo Operator Maintainable)  
**Stack:** Go 1.22+ (Backend & Rule Scorer), PostgreSQL 16+ (State & Outbox Queue), Next.js 14 (Mobile-First Operator Dashboard)

---

## 1. ARCHITECTURE DEBATE & DESIGN CONVERGENCE

### Debate: Architectural Complexity vs. Operational Reality

**Principal Backend Architect:**
> "We need high system elasticity. Incoming webhooks from telephony providers can burst during clinic non-operational hours (e.g., lunch breaks 1:00 PM – 3:00 PM or evening 7:00 PM – 9:00 PM). If we hit Meta rate limits or external API latency spikes, we could lose events. I propose decoupling ingestion from processing using RabbitMQ or AWS SQS, running a dedicated Go worker pool, and placing an Envoy proxy in front for rate-limiting and TLS termination."

**Cost/DevOps Lead:**
> "Stop right there. This system is operated by a solo founder working 2–3 hours a day for clinics in Delhi NCR handling 50 to 500 missed calls per day per clinic. Managing a RabbitMQ cluster or cloud message queues adds $50–$150/month and introduces 3 unnecessary failure points. Postgres with a `FOR UPDATE SKIP LOCKED` transactional outbox handles 5,000+ jobs/sec effortlessly on a $7/mo VPS. We stick to a single Go binary deployable via Docker Compose or Systemd, and one Postgres instance."

**Principal Backend Architect:**
> "What about single points of failure and WhatsApp Meta API compliance? If Meta reclassifies our automated template from **Utility** (₹0.115) to **Marketing** (₹0.86) because a clinic dynamically injects promotional copy into variable fields, our profit margin drops by 85%. Furthermore, webhooks from Exotel, Knowlarity, and basic SIM-forwarding HTTP calls vary wildly in header signatures and JSON payloads. If one payload panics the Go process, all incoming webhooks fail."

**Cost/DevOps Lead:**
> "We mitigate template reclassification with strict runtime validation: template payloads are locked to pure transactional variables (`{{1}}` = Patient Name / General Greeting, `{{2}}` = Clinic Name) and checked by regex before sending. If a message contains words like 'discount', 'offer', 'free', or 'limited time', the outbox worker rejects it before calling Meta. As for webhook fragmentation, we isolate each provider behind a pure Go `TelephonyAdapter` interface. Webhook ingress parses the payload, writes to the Outbox within a DB transaction, and returns `200 OK` in under 15ms. If processing fails, only the worker retries the outbox record—the ingress HTTP endpoint never blocks or crashes."

```
+-----------------------------------------------------------------------------------+
|                            CONVERGED ARCHITECTURE ENGINE                          |
+-----------------------------------------------------------------------------------+
|                                                                                   |
|  [ Inbound Webhook ] (Exotel / Knowlarity / Generic SIP / Meta WhatsApp Inbound)  |
|          |                                                                        |
|          v                                                                        |
|  +-----------------------------------------------------------------------------+  |
|  | Go HTTP Server (Single Binary - Lightweight Fiber/Chi)                      |  |
|  | - Verify Webhook HMAC / Signature                                           |  |
|  | - TelephonyAdapter.ParsePayload() -> Normalized CallEvent                   |  |
|  | - Latency Guarantee: < 20ms response time                                   |  |
|  +-----------------------------------------------------------------------------+  |
|          |                                                                        |
|          v  (DB Transaction)                                                      |
|  +-----------------------------------------------------------------------------+  |
|  | PostgreSQL 16 DB Engine                                                       |  |
|  | 1. INSERT / UPSERT Lead ( caller_phone + tenant_id )                       |  |
|  | 2. INSERT into `outbox_messages` ( status = 'PENDING', execute_at = NOW() )  |  |
|  +-----------------------------------------------------------------------------+  |
|          |                                                                        |
|          | (Async Poll via SELECT ... FOR UPDATE SKIP LOCKED)                     |  |
|          v                                                                        |
|  +-----------------------------------------------------------------------------+  |
|  | Go Outbox Processing Engine (Internal Goroutines)                          |  |
|  | - Meta Compliance Validator (Rejects non-utility words)                    |  |
|  | - Meta Cloud API Client (Sends WhatsApp Template via HTTP)                  |  |
|  | - In-Memory Go Rule Engine (Scores WhatsApp replies to HOT/WARM/COLD)         |  |
|  +-----------------------------------------------------------------------------+  |
|          |                                                                        |
|          v                                                                        |
|  [ Meta WhatsApp Cloud API ] / [ Next.js Operator PWA Dashboard ]                 |
+-----------------------------------------------------------------------------------+
```

---

## 2. DIRECTORY STRUCTURE & DATABASE SCHEMA (SQL DDL)

### 2.1 Project Directory Structure

```
m2c/
├── README.md
├── docker-compose.yml
├── Makefile
├── .env.example
├── go.mod
├── go.sum
├── sql/
│   └── migrations/
│       ├── 000001_init_
