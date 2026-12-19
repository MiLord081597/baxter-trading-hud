from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

TELEMETRY_ENABLED_ENV = "BAXTER_TOPSTEPX_TELEMETRY_ENABLED"
ORDER_ENTRY_ENABLED_ENV = "BAXTER_TOPSTEPX_ORDER_ENTRY_ENABLED"
DEFAULT_RUNTIME_ROOT = Path.home() / "projects" / "baxter_trading"


class ProjectXReadClient(Protocol):
    def authenticate(self) -> Any: ...

    def search_accounts(self, only_active: bool = True) -> list[dict[str, Any]]: ...

    def get_open_positions(self, account_id: int | None = None) -> list[dict[str, Any]]: ...

    def get_open_orders(self, account_id: int | None = None) -> list[dict[str, Any]]: ...

    def get_latest_price(self, contract_id: str, live: bool = False) -> float | None: ...


@dataclass(frozen=True)
class TopstepXSnapshot:
    account_id: int
    account_name: str
    position_count: int
    order_count: int
    market_prices: tuple[tuple[str, float | None], ...]


class TopstepXIntegrationError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(f"TopstepX telemetry failed ({code})")


class TopstepXOrderEntryError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(
            f"ProjectX order dispatch failed ({code}); reconcile order state before retrying"
        )


def _enabled(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def topstepx_telemetry_enabled(environ: Mapping[str, str] | None = None) -> bool:
    env = os.environ if environ is None else environ
    return _enabled(env.get(TELEMETRY_ENABLED_ENV))


def _positive_account_id(raw: str, variable_name: str) -> int:
    value = raw.strip()
    if not value.isascii() or not value.isdigit() or int(value) <= 0:
        raise ValueError(f"{variable_name} must be a positive numeric account ID")
    return int(value)


def configured_account_id(environ: Mapping[str, str] | None = None) -> int:
    env = os.environ if environ is None else environ
    values = [
        (name, env[name].strip())
        for name in ("TOPSTEPX_ACCOUNT_ID", "PROP_ACCOUNT_ID")
        if env.get(name, "").strip()
    ]
    if not values:
        raise ValueError("Set TOPSTEPX_ACCOUNT_ID or PROP_ACCOUNT_ID explicitly")
    account_ids = {
        _positive_account_id(value, name)
        for name, value in values
    }
    if len(account_ids) != 1:
        raise ValueError("TOPSTEPX_ACCOUNT_ID and PROP_ACCOUNT_ID must match")
    return account_ids.pop()


def configured_contract_ids(environ: Mapping[str, str] | None = None) -> tuple[str, ...]:
    env = os.environ if environ is None else environ
    raw = env.get("BAXTER_TOPSTEPX_CONTRACT_IDS", "")
    return tuple(dict.fromkeys(item.strip() for item in raw.split(",") if item.strip()))


def read_only_snapshot(
    client: ProjectXReadClient,
    account_id: int,
    contract_ids: tuple[str, ...] = (),
) -> TopstepXSnapshot:
    if account_id <= 0:
        raise ValueError("A positive account ID is required")

    client.authenticate()
    accounts = client.search_accounts()
    account = next(
        (
            candidate
            for candidate in accounts
            if str(candidate.get("id", "")).isdigit()
            and int(candidate["id"]) == account_id
        ),
        None,
    )
    if account is None:
        raise ValueError("Configured account is not present in the active TopstepX accounts")

    positions = client.get_open_positions(account_id=account_id)
    orders = client.get_open_orders(account_id=account_id)
    requested_contracts = set(contract_ids)
    requested_contracts.update(
        str(position["contractId"])
        for position in positions
        if position.get("contractId")
    )
    prices = tuple(
        (contract_id, client.get_latest_price(contract_id, live=True))
        for contract_id in sorted(requested_contracts)
    )

    return TopstepXSnapshot(
        account_id=account_id,
        account_name=str(account.get("name") or account_id),
        position_count=len(positions),
        order_count=len(orders),
        market_prices=prices,
    )


def _runtime_root(environ: Mapping[str, str]) -> Path:
    return Path(environ.get("BAXTER_TRADING_ROOT", str(DEFAULT_RUNTIME_ROOT))).expanduser()


def _add_runtime_to_path(runtime_root: Path) -> None:
    if not (runtime_root / "topstep_projectx_client.py").is_file():
        raise RuntimeError(
            "The local ProjectX client was not found. Set BAXTER_TRADING_ROOT "
            "to the repository containing topstep_projectx_client.py."
        )
    root = str(runtime_root)
    if root not in sys.path:
        sys.path.insert(0, root)


class TopstepXTelemetrySource:
    def __init__(
        self,
        client: ProjectXReadClient,
        account_id: int,
        contract_ids: tuple[str, ...] = (),
    ):
        self.client = client
        self.account_id = account_id
        self.contract_ids = contract_ids

    @classmethod
    def from_environment(
        cls, environ: Mapping[str, str] | None = None
    ) -> TopstepXTelemetrySource:
        env = os.environ if environ is None else environ
        account_id = configured_account_id(env)
        runtime_root = _runtime_root(env)
        _add_runtime_to_path(runtime_root)
        try:
            from baxter_guardrails import PropAccountConfig
            from topstep_projectx_client import TopstepProjectXClient
        except ImportError as exc:
            raise RuntimeError(
                "The local ProjectX client dependencies are unavailable in this Python environment"
            ) from exc

        broker = env.get("PROP_BROKER", "webull").strip().lower() or "webull"
        if broker != "topstep_projectx":
            raise ValueError("Set PROP_BROKER=topstep_projectx for ProjectX telemetry")
        configured_id = env.get("PROP_ACCOUNT_ID", "").strip()
        if configured_id and _positive_account_id(configured_id, "PROP_ACCOUNT_ID") != account_id:
            raise ValueError("Configured ProjectX account IDs do not match")
        config = PropAccountConfig(
            enabled=_enabled(env.get("PROP_ENABLED")),
            broker=broker,
            account_id=str(account_id),
            vault_path=env.get("PROP_VAULT_PATH", "topstep_prop").strip() or "topstep_prop",
        )
        client = TopstepProjectXClient(config=config, live_trading=False)
        return cls(client, account_id, configured_contract_ids(env))

    def snapshot(self) -> TopstepXSnapshot:
        import hvac
        import requests

        try:
            return read_only_snapshot(self.client, self.account_id, self.contract_ids)
        except (
            hvac.exceptions.VaultError,
            requests.RequestException,
            ImportError,
            KeyError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as exc:
            raise TopstepXIntegrationError(type(exc).__name__) from None


def _file_is_active(path: Path) -> bool:
    try:
        path.stat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def guarded_order_entry(
    signal: dict[str, Any],
    *,
    client: Any = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    env = os.environ if environ is None else environ
    if not _enabled(env.get(ORDER_ENTRY_ENABLED_ENV)):
        return {"ok": False, "skipped": True, "reason": "topstepx_order_entry_disabled"}
    if not _enabled(env.get("BAXTER_LIVE_TRADING")):
        return {"ok": False, "skipped": True, "reason": "live_trading_disabled"}
    if not _enabled(env.get("PROP_ENABLED")):
        return {"ok": False, "skipped": True, "reason": "prop_trading_disabled"}
    if env.get("PROP_BROKER", "").strip().lower() != "topstep_projectx":
        return {"ok": False, "skipped": True, "reason": "projectx_broker_not_selected"}
    if client is None:
        return {"ok": False, "skipped": True, "reason": "projectx_client_not_provided"}

    try:
        account_id = configured_account_id(env)
    except ValueError:
        return {"ok": False, "skipped": True, "reason": "explicit_account_id_required"}

    config = getattr(client, "config", None)
    if (
        not getattr(config, "enabled", False)
        or getattr(config, "broker", "") != "topstep_projectx"
        or str(getattr(config, "account_id", "")) != str(account_id)
        or getattr(client, "live_trading", False) is not True
    ):
        return {"ok": False, "skipped": True, "reason": "projectx_client_not_armed"}

    signal_account_id = signal.get("account_id")
    if signal_account_id is not None and str(signal_account_id) != str(account_id):
        return {"ok": False, "skipped": True, "reason": "signal_account_mismatch"}

    runtime_root = _runtime_root(env)
    kill_switch_file = Path(
        env.get("BAXTER_KILL_SWITCH_FILE", str(runtime_root / "KILL_SWITCH"))
    ).expanduser()
    if _file_is_active(kill_switch_file):
        return {"ok": False, "skipped": True, "reason": "kill_switch_active"}

    try:
        import hvac
    except ImportError:
        return {"ok": False, "skipped": True, "reason": "vault_dependency_unavailable"}
    try:
        accounts = client.search_accounts()
    except (hvac.exceptions.VaultError, OSError, RuntimeError, TypeError, ValueError):
        return {"ok": False, "skipped": True, "reason": "account_check_failed"}
    account = next(
        (
            candidate
            for candidate in accounts
            if str(candidate.get("id", "")).isdigit()
            and int(candidate["id"]) == account_id
        ),
        None,
    )
    if account is None or account.get("canTrade") is not True:
        return {"ok": False, "skipped": True, "reason": "account_not_tradeable"}

    _add_runtime_to_path(runtime_root)
    from topstep_projectx_client import dispatch_prop_order

    try:
        return dispatch_prop_order(signal, client=client)
    except (hvac.exceptions.VaultError, OSError, RuntimeError, TypeError, ValueError) as exc:
        raise TopstepXOrderEntryError(type(exc).__name__) from None
