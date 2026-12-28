# Round 1: Product Manager & Domain Lead
**Project:** `m2c`  
**Generated (UTC):** 2026-12-28 06:43 UTC

---

# Product Requirement Document (PRD): Project `m2c` (Missed Call to WhatsApp Engine)

**Author:** Product Manager  
**Target Market Wedge:** Clinics in Delhi NCR, India  
**Architecture Principle:** 95% Shared Engine (Go + Postgres + Next.js) | 5% Vertical Wrapper | **0% Hardcoded Rules/Strings**

---

## 0. Hard Truths & Strategic Assumptions (Challenged Directly)

1. **The Telephony Trap:** Clinics in Delhi NCR use fragmented legacy PBXs, Airtel/Jio landlines, or personal SIMs with basic forwarding (`*61*` / `*67*`).  
   *Correction:* We **cannot** rely on uniform provider APIs. All incoming telephony payloads must pass through a strict `TelephonyAdapter` interface. Webhook handlers must respond `HTTP 200 OK` in `< 100ms` and enqueue asynchronously.
2. **Meta Template Reclassification Risk:** If our first contact contains promotional pitch text ("Book now for 20% off!"), Meta will reclassify it from **Utility (~₹0.115)** to **Marketing (~₹0.86)**, destroying our unit economics (7.5x cost multiplier).  
   *Correction:* First contact templates **must be strictly transactional** ("We missed your call to {{1}}. Reply 1 for Doctor Availability, 2 for Clinic Location, or reply with your query.").
3. **Owner Behavioral Friction:** Clinic owners in Delhi NCR spend 2–3 hours total on management daily. They will not sit in front of a desktop CRM.  
   *Correction:* The dashboard is **mobile-first (PWA style)** with zero multi-click flows. Action items are reduced to two core buttons: **`[Call Back (tel:)]`** and **`[Open WhatsApp (wa.me/)]`**.

---

## 1. Scope Allocations (P0 vs. Deferred)

### P0 Scope (Mandatory Revenue Engine)
* **Multi-tenant Backend (Go):** Core engine handling tenant isolation, webhook ingestion, rule matching, outbox processing.
* **Telephony Adapter Layer:** Standardized interface for webhooks (`Exotel`, `Knowlarity`, `GenericSIP`).
* **Postgres Transactional Outbox:** Reliable messaging pattern to ensure no missed call is lost even if Meta APIs drop requests.
* **Meta WhatsApp Cloud API Client:** Direct integration using Utility templates.
* **Go Rule-Based Lead Scorer:** Scoring engine using DB-driven regex/keyword lists (`HOT`, `WARM`, `COLD`) to prioritize leads.
* **Mobile-First Next.js Dashboard:** 
  * "Today at a Glance" summary cards (Missed Calls, WhatsApp Reached, Hot Leads).
  * Direct action links (`tel:+91...`, `https://wa.me/91...`).
  * Manual status override toggle.
* **Automated Evening Summary:** Scheduled cron triggering an Outbox job to send daily stats to the clinic owner via WhatsApp/Email.

### Deferred (Explicitly Excluded from P0)
* ❌ **P1:** Python FastAPI microservice for LLM/NLP lead extraction (Rule-engine handles P0 baseline).
* ❌ **P1:** Interactive multi-agent AI auto-reply conversational loops (Requires Meta Service Conversations approval cycle).
* ❌ **P1:** Automated appointment slot booking integration (Practo / Eka Care integrations).
* ❌ **P2:** Native mobile iOS/Android apps (Next.js responsive web UI serves mobile MVP).
* ❌ **P2:** Payment gateway links in WhatsApp chats.

---

## 2. Architecture & System Flow

```
[ Caller ] ---> (Missed/Busy Call) ---> [ Clinic Telephony ]
                                              |
                                     (Forward Webhook)
                                              v
                                   [ Go Webhook Ingress ]
                                              |
                          (Normalized event + Deduplication)
                                              v
                              [ DB Tx: Upsert Lead + Outbox ]
                                              |
                                      (Async Processing)
                                              v
