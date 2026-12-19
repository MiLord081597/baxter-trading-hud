# Baxter Trading HUD

Baxter Trading HUD is a local Python telemetry renderer. It consumes events from
an external Baxter event-bus runtime, optionally reads account telemetry from a
local HTTP endpoint, and writes an SVG dashboard. This repository does **not**
contain the advertised market scanner, pre-trade risk engine, order execution
service, or SQLite journal implementation. Its optional TopstepX bridge imports
the client from the separate Baxter trading runtime.

## What is included

- `hud_bus_adapter.py` — renders event-bus and local API telemetry to SVG.
- `license_guard.py` — optional Gumroad license verification with a 72-hour
  offline cache.
- `watchlist_overrides.example.json` — an example configuration only; no
  scanner in this repository consumes it.

The adapter is read-only. It does not submit, amend, or cancel orders, and it
does not simulate fills. A kill-switch trip from the event stream remains active
until an explicit reset event; the local kill-switch file is an additional
overlay and cannot clear an event-stream trip.

## Runtime requirements

- Python 3.11 or newer.
- The separate Baxter event-bus runtime, providing `journal_bus.py` and its
  dependencies. Set `BAXTER_TRADING_ROOT` to the directory containing that
  module, or make it available on `PYTHONPATH`.
- Optionally, a local telemetry endpoint returning a JSON object at
  `http://127.0.0.1:8000/hud/telemetry`. `settled_cash` and `account_route` are
  the fields currently read by the HUD.

Run the adapter with:

```sh
python hud_bus_adapter.py
```

By default, the event database is
`$BAXTER_TRADING_ROOT/logs/event_bus.db`. The following environment variables
can override local paths or the telemetry endpoint:

| Variable | Default | Purpose |
| --- | --- | --- |
| `BAXTER_TRADING_ROOT` | `~/projects/baxter_trading` | External event-bus runtime and default database root |
| `BAXTER_EVENT_DB` | `$BAXTER_TRADING_ROOT/logs/event_bus.db` | Event-bus SQLite database |
| `BAXTER_HUD_ROOT` | Repository directory | Root for HUD output and cursor files |
| `BAXTER_HUD_CURSOR_FILE` | `$BAXTER_HUD_ROOT/logs/hud_cursor.json` | Event consumer cursor |
| `BAXTER_HUD_SVG_PATH` | `$BAXTER_HUD_ROOT/telemetry_hud.svg` | Rendered dashboard |
| `BAXTER_HUD_API_URL` | `http://127.0.0.1:8000/hud/telemetry` | Read-only local telemetry endpoint |
| `BAXTER_KILL_SWITCH_FILE` | `$BAXTER_TRADING_ROOT/KILL_SWITCH` | Additional local kill-switch signal |

License enforcement is off by default. To enable it, set
`BAXTER_LICENSE_ENFORCE=1` and provide `BAXTER_GUMROAD_LICENSE_KEY`. Do not
put broker credentials in HUD environment files; the optional bridge uses the
existing local client's Vault integration.

## TopstepX / ProjectX integration

The optional read-only integration uses the existing local
`topstep_projectx_client.py` in `BAXTER_TRADING_ROOT`; it does not install or
use a third-party ProjectX SDK. It reads the selected active account, open
positions and orders, and latest bar closes for the contracts held or listed
in `BAXTER_TOPSTEPX_CONTRACT_IDS`. It polls every 30 seconds; this is not a
streaming/tick feed. The verified client routes are `/api/Account/search`,
`/api/Position/searchOpen`, `/api/Order/searchOpen`, and
`/api/History/retrieveBars`.

Telemetry is off unless `BAXTER_TOPSTEPX_TELEMETRY_ENABLED=true`. Set
`PROP_BROKER=topstep_projectx` and provide an explicit numeric account with
`TOPSTEPX_ACCOUNT_ID` or `PROP_ACCOUNT_ID`; if both are set, they must match.
The client uses `PROP_VAULT_PATH` (default `topstep_prop`) and its existing
Vault configuration (`VAULT_ADDR`, `VAULT_TOKEN`, or `~/.vault-token`). Secret
values are not part of this repository, HUD output, or logs.

The existing local client also supports ProjectX order placement at
`/api/Order/place`. The HUD itself has no order ticket and never calls this
route. The separate `guarded_order_entry` helper is disabled unless
`BAXTER_TOPSTEPX_ORDER_ENTRY_ENABLED=true`; even then it also requires
`BAXTER_LIVE_TRADING=true`, `PROP_ENABLED=true`,
`PROP_BROKER=topstep_projectx`, a matching explicit account, a tradeable
account, an absent kill-switch file, and a live-enabled client. It delegates to
the existing `dispatch_prop_order` guardrails rather than calling the broker
directly. `PROP_PLACE_BRACKETS` remains off by default. Do not enable live order
entry until the account, risk limits, and operational procedures are reviewed.

The audit database is expected at
`$BAXTER_TRADING_ROOT/data/topstepx_audit.sqlite3`. Its current schema contains
trade and guardrail audit columns, not a separate API field-mapping table; no
trade rows were read for this integration.

| Integration variable | Default | Purpose |
| --- | --- | --- |
| `BAXTER_TOPSTEPX_TELEMETRY_ENABLED` | `false` | Enable read-only account/market polling |
| `BAXTER_TOPSTEPX_CONTRACT_IDS` | Empty | Comma-separated explicit contract IDs to quote in addition to held positions |
| `TOPSTEPX_ACCOUNT_ID` / `PROP_ACCOUNT_ID` | Required when enabled | Explicit account selection; values must agree if both are set |
| `PROP_BROKER` | `webull` | Must be `topstep_projectx` |
| `PROP_VAULT_PATH` | `topstep_prop` | Existing client Vault secret path name |
| `VAULT_ADDR` / `VAULT_TOKEN` | Existing Vault client defaults | Vault address and token variable names only; never put their values in HUD config |
| `BAXTER_TOPSTEPX_ORDER_ENTRY_ENABLED` | `false` | Additional order-entry gate; the HUD does not expose order submission |
| `BAXTER_LIVE_TRADING` / `PROP_ENABLED` | `false` by default | Existing live-trading and dispatcher gates, both required for order entry |

## Development

Run the repository checks with:

```sh
python -m compileall -q .
python -m pytest -q
```

This software is for educational and research use, not financial or investment
advice.
