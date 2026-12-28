# Round 3: Technical Manager
**Project:** `m2c`  
**Generated (UTC):** 2026-12-28 06:56 UTC

---

# 7-Day Sprint Execution Plan: Project `m2c`

**Role:** Technical Manager  
**Target Delivery:** 7 Days (2–3 hours/day solo owner velocity)  
**Stack:** Go 1.22+ | PostgreSQL 16 | Next.js 14 App Router | Meta WhatsApp Cloud API  

---

## Architecture Flow Overview

```
[ Caller ] -> (Missed Call) -> [ Telephony Webhook ]
                                       |
                                       v
                           [ Go Ingress Handler ] (<20ms response)
                                       |
                            (Postgres DB Tx)
                            /              \
                     [ Upsert Lead ]    [ Outbox Msg ]
                                             |
                                  (Worker: SKIP LOCKED)
                                             |
                                  [ Utility Regex Check ]
                                             |
                                  [ Meta Cloud API ] -> [ Patient WhatsApp ]
                                                               |
                                                        (Patient Replies)
                                                               |
                                                               v
                                                  [ Inbound WA Webhook ]
                                                               |
                                                    [ Dynamic Rule Scorer ]
                                                               |
                                                  [ Next.js Operator UI ]
```

---

## Day 1: Foundation — Database Schema, Config & Storage Layer

### Focus & Scope
Setup environment configuration, PostgreSQL 16 docker container, database migrations, and DB connection pooling in Go.

### Tasks & File Paths

#### Task 1.1: Project Root Setup & Environment Config
Create root structure and safe environment loader using standard Go environment getters.

*File: `.env.example`*
```env
PORT=8080
DATABASE_URL=postgres://m2c_user:m2c_pass@localhost:5432/m2c_db?sslmode=disable
META_WA_TOKEN=EAAG...
META_PHONE_NUMBER_ID=100600...
META_WABA_ID=109200...
EXOTEL_WEBHOOK_SECRET=secret_exotel_token
SUMMARY_RECIPIENT_PHONE=+919876543210
```

*File: `pkg/config/config.go`*
```go
package config

import (
	"fmt"
	"os"
)

type Config struct {
	Port                string
	DatabaseURL         string
	MetaWAToken         string
	MetaPhoneNumberID   string
	MetaWABAID          string
	ExotelWebhookSecret string
	SummaryPhone        string
}

func LoadConfig() (*Config, error) {
	cfg := &Config{
		Port:                getEnv("PORT", "8080"),
		DatabaseURL:         getEnv("DATABASE_URL", ""),
		MetaWAToken:         getEnv("META_WA_TOKEN", ""),
		MetaPhoneNumberID:   getEnv("META_PHONE_NUMBER_ID", ""),
		MetaWABAID:          getEnv("META_WABA_ID", ""),
		ExotelWebhookSecret: getEnv("EXOTEL_WEBHOOK_SECRET",
