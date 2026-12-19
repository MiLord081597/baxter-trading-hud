#!/usr/bin/env python3
"""
baxter-trading-hud - Event Bus Telemetry Renderer
Tails event_bus.db, updates state, and atomically renders telemetry_hud.svg
"""
import html
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

from topstepx_integration import (
    TopstepXIntegrationError,
    TopstepXTelemetrySource,
    topstepx_telemetry_enabled,
)

TRADING_ROOT = Path(os.environ.get(
    "BAXTER_TRADING_ROOT", Path.home() / "projects" / "baxter_trading"
)).expanduser()
HUD_ROOT = Path(os.environ.get(
    "BAXTER_HUD_ROOT", Path(__file__).resolve().parent
)).expanduser()
CURSOR_FILE = Path(os.environ.get(
    "BAXTER_HUD_CURSOR_FILE", HUD_ROOT / "logs" / "hud_cursor.json"
)).expanduser()
SVG_TARGET = Path(os.environ.get(
    "BAXTER_HUD_SVG_PATH", HUD_ROOT / "telemetry_hud.svg"
)).expanduser()
DB_PATH = Path(os.environ.get(
    "BAXTER_EVENT_DB", TRADING_ROOT / "logs" / "event_bus.db"
)).expanduser()


def safe(value: object) -> str:
    return html.escape(str(value), quote=True)


class HUDState:
    def __init__(self):
        self.account_id = "UNKNOWN"
        self.last_status = "INITIALIZING"
        self.last_event_type = "NONE"
        self.last_event_time = "N/A"
        self.cash_available = 0.0
        self.kill_switch_active = False
        self.kill_switch_file_active = False
        self.total_events_processed = 0
        self.last_symbol = "--"
        self.topstepx_status = "DISABLED"
        self.topstepx_account = "--"
        self.topstepx_position_count = 0
        self.topstepx_order_count = 0
        self.topstepx_prices = ()

    def apply(self, row_id: int, env):
        self.total_events_processed += 1
        event_type = getattr(env.event_type, "value", env.event_type)
        self.last_event_type = str(event_type)
        self.last_event_time = env.timestamp.split("T")[-1][:8] + " UTC"
        payload = env.payload or {}

        if self.last_event_type == "RISK_DECISION":
            action = payload.get("action", "")
            if payload.get("account_id"):
                self.account_id = payload["account_id"]
            cash_val = payload.get("cash_available", payload.get("available_cash"))
            if cash_val is not None:
                self.cash_available = float(cash_val)
            if action == "HALT_CYCLE":
                self.last_status = f"HALT: {payload.get('reason', 'UNKNOWN')}"
            else:
                self.last_status = f"RISK: {action}"

        elif self.last_event_type == "ORDER_INTENT":
            self.last_symbol = payload.get("symbol", "--")
            self.last_status = f"INTENT: {payload.get('side', 'ORDER')} {self.last_symbol}"

        elif self.last_event_type == "ORDER_ACK":
            self.last_status = f"ACK: {payload.get('order_id', 'FILLED')}"

        elif self.last_event_type == "KILL_SWITCH_TRIP":
            self.kill_switch_active = True
            self.last_status = "CRITICAL: KILL SWITCH TRIPPED"

        elif self.last_event_type == "KILL_SWITCH_RESET":
            self.kill_switch_active = False
            self.last_status = "ARMED: SENTINEL NOMINAL"


def load_cursor() -> int:
    if CURSOR_FILE.exists():
        try:
            return int(json.loads(CURSOR_FILE.read_text(encoding="utf-8")).get("last_id", 0))
        except (OSError, ValueError, TypeError, KeyError):
            return 0
    return 0


def save_cursor(last_id: int) -> None:
    CURSOR_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp_cursor = CURSOR_FILE.with_suffix(".tmp")
    temp_cursor.write_text(json.dumps({"last_id": last_id}), encoding="utf-8")
    os.replace(temp_cursor, CURSOR_FILE)


def sync_kill_switch_file(state: HUDState, kill_switch_file: Path) -> bool:
    file_active = kill_switch_file.exists()
    if state.kill_switch_file_active == file_active:
        return False
    state.kill_switch_file_active = file_active
    return True


def sync_topstepx_overlay(state: HUDState, source: TopstepXTelemetrySource) -> bool:
    try:
        snapshot = source.snapshot()
    except TopstepXIntegrationError as err:
        state.topstepx_status = f"ERROR ({err.code})"
        state.topstepx_account = "--"
        state.topstepx_position_count = 0
        state.topstepx_order_count = 0
        state.topstepx_prices = ()
        print(
            f"[!] TopstepX telemetry failed ({err.code}); credential and response values were not logged.",
            flush=True,
        )
        return True

    state.topstepx_status = "READ-ONLY"
    state.topstepx_account = f"{snapshot.account_name} ({snapshot.account_id})"
    state.topstepx_position_count = snapshot.position_count
    state.topstepx_order_count = snapshot.order_count
    state.topstepx_prices = snapshot.market_prices
    return True


def render_svg(state: HUDState) -> None:
    kill_switch_active = state.kill_switch_active or state.kill_switch_file_active
    topstepx_error = state.topstepx_status.startswith(("ERROR", "CONFIG ERROR"))
    is_alert = kill_switch_active or topstepx_error or "HALT" in state.last_status
    status_color = "#ef4444" if is_alert else "#10b981"
    badge_fill = "#7f1d1d" if kill_switch_active or topstepx_error else "#064e3b"
    if kill_switch_active:
        badge_text = "KILL-SWITCH TRIPPED"
    elif topstepx_error:
        badge_text = "TOPSTEPX TELEMETRY ERROR"
    else:
        badge_text = "SENTINEL ACTIVE / NOMINAL"
    quotes = ", ".join(
        f"{'.'.join(contract_id.split('.')[-2:])}={price:.2f}"
        for contract_id, price in state.topstepx_prices
        if price is not None
    ) or "--"
    topstepx_line = (
        f"TopstepX {state.topstepx_status}: {state.topstepx_account} | "
        f"Positions {state.topstepx_position_count} | Orders {state.topstepx_order_count}"
    )
    market_line = f"Markets: {quotes} | Events: {state.total_events_processed} | Last: {state.last_event_time}"

    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="100%" height="100%" viewBox="0 0 620 260" style="width:100vw;height:100dvh;display:block;background:#030712;">
  <defs>
    <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#090d16" />
      <stop offset="100%" stop-color="#030712" />
    </linearGradient>
  </defs>

  <rect width="620" height="260" rx="10" fill="url(#bg)" stroke="#1e293b" stroke-width="1.5"/>

  <text x="24" y="38" fill="#94a3b8" font-family="-apple-system, BlinkMacSystemFont, monospace" font-size="11" letter-spacing="1.5">BAXTER SOVEREIGN HUD // TELEMETRY</text>
  <rect x="420" y="24" width="176" height="20" rx="4" fill="{badge_fill}"/>
  <text x="508" y="37" fill="{status_color}" font-family="monospace" font-size="9" font-weight="bold" text-anchor="middle">{safe(badge_text)}</text>

  <rect x="24" y="60" width="276" height="74" rx="6" fill="#0f172a" stroke="#1e293b"/>
  <text x="38" y="80" fill="#64748b" font-family="monospace" font-size="10">ACCOUNT ROUTE</text>
  <text x="38" y="104" fill="#f8fafc" font-family="monospace" font-size="12" font-weight="bold">{safe(state.account_id)}</text>
  <text x="38" y="122" fill="#94a3b8" font-family="monospace" font-size="10">Settled Cash: <tspan fill="#38bdf8">${state.cash_available:,.2f}</tspan></text>

  <rect x="320" y="60" width="276" height="74" rx="6" fill="#0f172a" stroke="#1e293b"/>
  <text x="334" y="80" fill="#64748b" font-family="monospace" font-size="10">LAST PIPELINE ACTION</text>
  <text x="334" y="104" fill="{status_color}" font-family="monospace" font-size="12" font-weight="bold">{safe(state.last_status[:28])}</text>
  <text x="334" y="122" fill="#94a3b8" font-family="monospace" font-size="10">Target: <tspan fill="#f8fafc">{safe(state.last_symbol)}</tspan> | Type: <tspan fill="#f8fafc">{safe(state.last_event_type)}</tspan></text>

  <rect x="24" y="146" width="572" height="88" rx="6" fill="#0b0f19" stroke="#1e293b"/>
  <text x="38" y="172" fill="#64748b" font-family="monospace" font-size="10">READ-ONLY TOPSTEPX / EVENT BUS TELEMETRY</text>
  <text x="38" y="196" fill="{status_color}" font-family="monospace" font-size="10">{safe(topstepx_line[:86])}</text>
  <text x="38" y="218" fill="#94a3b8" font-family="monospace" font-size="10">{safe(market_line[:86])}</text>
</svg>"""

    tmp_path = SVG_TARGET.with_suffix(".tmp")
    tmp_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path.write_text(svg, encoding="utf-8")
    os.replace(tmp_path, SVG_TARGET)


def run() -> None:
    from license_guard import require_license
    lic = require_license()
    print(f"[*] License status: active={lic.get('active')} source={lic.get('source')}", flush=True)
    print("[*] Starting baxter-trading-hud event consumer...", flush=True)
    print(f"[*] DB: {DB_PATH}", flush=True)
    print(f"[*] Output: {SVG_TARGET}", flush=True)

    if str(TRADING_ROOT) not in sys.path:
        sys.path.insert(0, str(TRADING_ROOT))
    try:
        from journal_bus import JournalBus
    except ModuleNotFoundError as err:
        if err.name != "journal_bus":
            raise
        raise RuntimeError(
            "The event-bus runtime is not installed. Set BAXTER_TRADING_ROOT "
            "to the directory containing journal_bus.py, or install that runtime "
            "on PYTHONPATH."
        ) from err

    bus = JournalBus(db_path=DB_PATH)
    last_id = load_cursor()
    state = HUDState()
    topstepx_source = None
    if topstepx_telemetry_enabled():
        try:
            topstepx_source = TopstepXTelemetrySource.from_environment()
        except (ImportError, RuntimeError, ValueError) as err:
            state.topstepx_status = f"CONFIG ERROR ({type(err).__name__})"
            print(
                f"[!] TopstepX telemetry configuration failed ({type(err).__name__}); "
                "credential values were not logged.",
                flush=True,
            )

    hud_api_url = os.environ.get("BAXTER_HUD_API_URL", "http://127.0.0.1:8000/hud/telemetry")
    kill_switch_file = Path(os.environ.get(
        "BAXTER_KILL_SWITCH_FILE", TRADING_ROOT / "KILL_SWITCH"
    )).expanduser()

    def sync_live_overlay() -> bool:
        changed = sync_kill_switch_file(state, kill_switch_file)
        try:
            with urllib.request.urlopen(hud_api_url, timeout=1.5) as resp:
                live = json.loads(resp.read().decode("utf-8", errors="replace"))
            if isinstance(live, dict):
                if live.get("settled_cash") is not None:
                    live_cash = float(live["settled_cash"])
                    if abs(state.cash_available - live_cash) >= 0.005:
                        state.cash_available = live_cash
                        changed = True
                if live.get("account_route"):
                    live_acct = str(live["account_route"])
                    if state.account_id != live_acct:
                        state.account_id = live_acct
                        changed = True
        except (OSError, ValueError, TypeError, KeyError) as acct_err:
            print(f"[!] Live account read skipped: {acct_err}", flush=True)
        return changed

    if last_id > 0:
        history = bus.read_tail(last_id=0, limit=last_id)
        for rid, env in history:
            state.apply(rid, env)

    sync_live_overlay()
    if topstepx_source is not None:
        sync_topstepx_overlay(state, topstepx_source)
    render_svg(state)
    last_live_sync = time.monotonic()
    last_topstepx_sync = last_live_sync

    while True:
        try:
            dirty = False
            events = bus.read_tail(last_id=last_id, limit=50)
            if events:
                for rid, env in events:
                    state.apply(rid, env)
                    last_id = rid
                save_cursor(last_id)
                dirty = True
            now_mono = time.monotonic()
            if dirty or (now_mono - last_live_sync) >= 10.0:
                if sync_live_overlay():
                    dirty = True
                last_live_sync = now_mono
            if topstepx_source is not None and (now_mono - last_topstepx_sync) >= 30.0:
                if sync_topstepx_overlay(state, topstepx_source):
                    dirty = True
                last_topstepx_sync = now_mono
            if dirty:
                render_svg(state)
            time.sleep(0.5)
        except KeyboardInterrupt:
            print("\n[!] Shutting down HUD telemetry renderer.", flush=True)
            break
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as err:
            print(f"[-] Error polling event bus: {err}", flush=True)
            time.sleep(1.0)


if __name__ == "__main__":
    run()
