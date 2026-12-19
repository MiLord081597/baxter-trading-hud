from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from topstepx_integration import (
    TopstepXOrderEntryError,
    TopstepXTelemetrySource,
    configured_account_id,
    guarded_order_entry,
    read_only_snapshot,
)


class FakeProjectXClient:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def authenticate(self) -> None:
        self.calls.append(("authenticate",))

    def search_accounts(self, only_active: bool = True) -> list[dict[str, Any]]:
        self.calls.append(("search_accounts", only_active))
        return [{"id": 42, "name": "Test account"}]

    def get_open_positions(self, account_id: int | None = None) -> list[dict[str, Any]]:
        self.calls.append(("get_open_positions", account_id))
        return [{"contractId": "CON.F.US.MNQ.H27", "size": 1}]

    def get_open_orders(self, account_id: int | None = None) -> list[dict[str, Any]]:
        self.calls.append(("get_open_orders", account_id))
        return [{"id": 7, "contractId": "CON.F.US.MNQ.H27"}]

    def get_latest_price(self, contract_id: str, live: bool = False) -> float | None:
        self.calls.append(("get_latest_price", contract_id, live))
        return 20000.25


def test_read_only_snapshot_uses_explicit_account_and_local_client_fields():
    client = FakeProjectXClient()

    snapshot = read_only_snapshot(
        client,
        account_id=42,
        contract_ids=("CON.F.US.MES.H27",),
    )

    assert snapshot.account_id == 42
    assert snapshot.account_name == "Test account"
    assert snapshot.position_count == 1
    assert snapshot.order_count == 1
    assert snapshot.market_prices == (
        ("CON.F.US.MES.H27", 20000.25),
        ("CON.F.US.MNQ.H27", 20000.25),
    )
    assert client.calls == [
        ("authenticate",),
        ("search_accounts", True),
        ("get_open_positions", 42),
        ("get_open_orders", 42),
        ("get_latest_price", "CON.F.US.MES.H27", True),
        ("get_latest_price", "CON.F.US.MNQ.H27", True),
    ]


def test_read_only_snapshot_refuses_account_not_found_before_querying_positions():
    client = FakeProjectXClient()
    client.search_accounts = lambda only_active=True: [{"id": 9, "name": "Other"}]  # type: ignore[method-assign]

    with pytest.raises(ValueError, match="not present"):
        read_only_snapshot(client, account_id=42)

    assert client.calls == [("authenticate",)]


def test_configured_account_id_requires_explicit_consistent_ids():
    with pytest.raises(ValueError, match="Set TOPSTEPX_ACCOUNT_ID"):
        configured_account_id({})

    with pytest.raises(ValueError, match="must match"):
        configured_account_id({"TOPSTEPX_ACCOUNT_ID": "42", "PROP_ACCOUNT_ID": "43"})

    assert configured_account_id({"TOPSTEPX_ACCOUNT_ID": "42"}) == 42


def test_telemetry_source_uses_existing_client_in_read_only_mode(monkeypatch, tmp_path):
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    (runtime_root / "topstep_projectx_client.py").touch()

    class FakeConfig:
        def __init__(self, *, enabled, broker, account_id, vault_path):
            self.enabled = enabled
            self.broker = broker
            self.account_id = account_id
            self.vault_path = vault_path

    class FakeClient(FakeProjectXClient):
        def __init__(self, *, config, live_trading):
            super().__init__()
            self.config = config
            self.live_trading = live_trading

    guardrails_module = ModuleType("baxter_guardrails")
    guardrails_module.PropAccountConfig = FakeConfig
    projectx_module = ModuleType("topstep_projectx_client")
    projectx_module.TopstepProjectXClient = FakeClient
    monkeypatch.setitem(sys.modules, "baxter_guardrails", guardrails_module)
    monkeypatch.setitem(sys.modules, "topstep_projectx_client", projectx_module)
    monkeypatch.setattr(sys, "path", sys.path.copy())

    source = TopstepXTelemetrySource.from_environment(
        {
            "BAXTER_TRADING_ROOT": str(runtime_root),
            "TOPSTEPX_ACCOUNT_ID": "42",
            "PROP_BROKER": "topstep_projectx",
            "PROP_ENABLED": "true",
            "PROP_VAULT_PATH": "topstep_prop",
            "BAXTER_TOPSTEPX_CONTRACT_IDS": "CON.F.US.MES.H27",
        }
    )

    assert source.account_id == 42
    assert source.client.live_trading is False
    assert source.client.config.account_id == "42"
    assert source.client.config.vault_path == "topstep_prop"
    assert source.contract_ids == ("CON.F.US.MES.H27",)


def test_order_entry_is_disabled_without_explicit_feature_flag():
    class NoCallClient:
        def search_accounts(self):
            raise AssertionError("disabled order entry must not query the broker")

    result = guarded_order_entry(
        {"contract_id": "CON.F.US.MES.H27", "side": "BUY", "size": 1},
        client=NoCallClient(),
        environ={},
    )

    assert result == {
        "ok": False,
        "skipped": True,
        "reason": "topstepx_order_entry_disabled",
    }


def test_guarded_order_entry_requires_tradeable_selected_account(monkeypatch, tmp_path):
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    (runtime_root / "topstep_projectx_client.py").touch()
    hvac_module = ModuleType("hvac")
    hvac_module.exceptions = SimpleNamespace(VaultError=type("VaultError", (Exception,), {}))
    monkeypatch.setitem(sys.modules, "hvac", hvac_module)
    called: list[dict[str, Any]] = []
    dispatch_module = ModuleType("topstep_projectx_client")
    dispatch_module.dispatch_prop_order = lambda signal, client: (
        called.append(signal) or {"test_dispatch": "called"}
    )
    monkeypatch.setitem(sys.modules, "topstep_projectx_client", dispatch_module)

    class ArmedClient:
        config = SimpleNamespace(
            enabled=True,
            broker="topstep_projectx",
            account_id="42",
        )
        live_trading = True

        def search_accounts(self):
            return [{"id": 42, "canTrade": True}]

    result = guarded_order_entry(
        {"account_id": 42, "contract_id": "CON.F.US.MES.H27", "side": "BUY", "size": 1},
        client=ArmedClient(),
        environ={
            "BAXTER_TOPSTEPX_ORDER_ENTRY_ENABLED": "true",
            "BAXTER_LIVE_TRADING": "true",
            "PROP_ENABLED": "true",
            "PROP_BROKER": "topstep_projectx",
            "PROP_ACCOUNT_ID": "42",
            "BAXTER_TRADING_ROOT": str(runtime_root),
            "BAXTER_KILL_SWITCH_FILE": str(runtime_root / "KILL_SWITCH"),
        },
    )

    assert result == {"test_dispatch": "called"}
    assert called == [
        {"account_id": 42, "contract_id": "CON.F.US.MES.H27", "side": "BUY", "size": 1}
    ]


def test_guarded_order_entry_blocks_when_kill_switch_is_active(monkeypatch, tmp_path):
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    (runtime_root / "topstep_projectx_client.py").touch()
    kill_switch = runtime_root / "KILL_SWITCH"
    kill_switch.touch()
    hvac_module = ModuleType("hvac")
    hvac_module.exceptions = SimpleNamespace(VaultError=type("VaultError", (Exception,), {}))
    monkeypatch.setitem(sys.modules, "hvac", hvac_module)
    dispatch_module = ModuleType("topstep_projectx_client")
    dispatch_module.dispatch_prop_order = lambda *args, **kwargs: pytest.fail(
        "kill switch must block dispatch"
    )
    monkeypatch.setitem(sys.modules, "topstep_projectx_client", dispatch_module)

    client = SimpleNamespace(
        config=SimpleNamespace(enabled=True, broker="topstep_projectx", account_id="42"),
        live_trading=True,
        search_accounts=lambda: [{"id": 42, "canTrade": True}],
    )
    result = guarded_order_entry(
        {"account_id": 42, "contract_id": "CON.F.US.MES.H27", "side": "BUY", "size": 1},
        client=client,
        environ={
            "BAXTER_TOPSTEPX_ORDER_ENTRY_ENABLED": "true",
            "BAXTER_LIVE_TRADING": "true",
            "PROP_ENABLED": "true",
            "PROP_BROKER": "topstep_projectx",
            "PROP_ACCOUNT_ID": "42",
            "BAXTER_TRADING_ROOT": str(runtime_root),
            "BAXTER_KILL_SWITCH_FILE": str(kill_switch),
        },
    )

    assert result["skipped"] is True
    assert result["reason"] == "kill_switch_active"


def test_dispatch_error_is_sanitized_and_requires_reconciliation(monkeypatch, tmp_path):
    runtime_root = tmp_path / "runtime"
    runtime_root.mkdir()
    (runtime_root / "topstep_projectx_client.py").touch()
    hvac_module = ModuleType("hvac")
    hvac_module.exceptions = SimpleNamespace(VaultError=type("VaultError", (Exception,), {}))
    monkeypatch.setitem(sys.modules, "hvac", hvac_module)
    dispatch_module = ModuleType("topstep_projectx_client")

    def failed_dispatch(signal, client):
        raise RuntimeError("sensitive response text")

    dispatch_module.dispatch_prop_order = failed_dispatch
    monkeypatch.setitem(sys.modules, "topstep_projectx_client", dispatch_module)
    client = SimpleNamespace(
        config=SimpleNamespace(enabled=True, broker="topstep_projectx", account_id="42"),
        live_trading=True,
        search_accounts=lambda: [{"id": 42, "canTrade": True}],
    )

    with pytest.raises(TopstepXOrderEntryError) as exc_info:
        guarded_order_entry(
            {"account_id": 42, "contract_id": "CON.F.US.MES.H27", "side": "BUY", "size": 1},
            client=client,
            environ={
                "BAXTER_TOPSTEPX_ORDER_ENTRY_ENABLED": "true",
                "BAXTER_LIVE_TRADING": "true",
                "PROP_ENABLED": "true",
                "PROP_BROKER": "topstep_projectx",
                "PROP_ACCOUNT_ID": "42",
                "BAXTER_TRADING_ROOT": str(runtime_root),
                "BAXTER_KILL_SWITCH_FILE": str(runtime_root / "KILL_SWITCH"),
            },
        )

    assert "sensitive response text" not in str(exc_info.value)
    assert "reconcile order state before retrying" in str(exc_info.value)
