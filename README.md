# Baxter Trading HUD & Execution Suite

![Baxter Trading Suite](./cover.png)

**Local-first Python 3 market scanner, zero-dependency SVG telemetry HUD, pre-trade risk guardrails, and SQLite execution journal—zero cloud lock-in.**

> **Launch Offer (50% Off):** Use code **`LAUNCH888`** at checkout or grab the pre-applied link:  
> **[Get Baxter Trading HUD & Execution Suite on Gumroad (50% Off)](https://dartangyn.gumroad.com/l/baxter-trading-hud/LAUNCH888)**

---

## Architecture Overview

Baxter Trading Suite runs 100% locally on macOS/Linux (`127.0.0.1:8888`) with zero external SaaS dependencies, third-party telemetry, or cloud API lock-in:

1. **Universe Scanner (`scripts/universe_scanner.py`)** — Evaluates RSI distributions, relative volume ratios, and market regime multipliers across custom watchlists.
2. **SVG Telemetry HUD (`hud/baxter_hud.html`)** — Zero-dependency browser interface rendering real-time scanner depth, regime arcs, and watchlist signals.
3. **Pre-Trade Risk Guardrails (`modules/baxter_guardrails.py`)** — Deterministic position-sizing, drawdown, and order-validation checks prior to execution.
4. **SQLite Execution Journal & Proof-Packs (`modules/baxter_journal.py`, `modules/baxter_proof_pack.py`)** — Local `SQLite3` trade logging and reproducible session audit bundles.

---

## Editions & Pricing

| Edition | Key Modules Included | Standard | With `LAUNCH888` (50% Off) |
| :--- | :--- | :---: | :---: |
| **v1.0 Core** | Universe scanner (`RSI`, relative volume, regime multipliers), watchlist schema, zero-dependency SVG HUD | $39 | **$19.50** |
| **v2.0 Pro** | Pre-trade risk guardrails, SQLite trade journal, session proof-pack generator, multi-tab workspace runner, upgraded SVG HUD | $59 | **$29.50** |
| **v3.0 Complete Suite** | Unified v1.0 Core + v2.0 Pro codebase + all future `v3.x` releases | $89 | **$44.50** |

**[Download & License on Gumroad →](https://dartangyn.gumroad.com/l/baxter-trading-hud/LAUNCH888)**

---

## Sample Watchlist Schema (`watchlist_overrides.example.json`)

Included in this repository as a reference schema for configuring symbol tiers, relative-volume thresholds, and regime multipliers.

## Disclaimer

*Bring-your-own market data and broker API credentials. Provided strictly for educational, research, and software engineering purposes—not financial or investment advice.*
