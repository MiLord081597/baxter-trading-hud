from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_PRODUCT_IDS = (
    "L-Hrnp5muR8LQDTTizhPMA==",  # Baxter Trading HUD & Execution Suite
    "xCiSWzeyWJS7D9xLA1XADA==",  # Sovereign Node & Baxter Trading Starter Kit (v1)
)
GUMROAD_VERIFY_URL = "https://api.gumroad.com/v2/licenses/verify"
DEFAULT_CACHE_PATH = Path.home() / ".baxter" / "license_cache.json"
DEFAULT_GRACE_HOURS = 72


def _configured_product_ids() -> list[str]:
    raw = os.getenv("BAXTER_GUMROAD_PRODUCT_IDS", "").strip()
    if not raw:
        return list(DEFAULT_PRODUCT_IDS)
    return [item.split(":", 1)[0].strip() for item in raw.split(",") if item.strip()]


def _key_hash(license_key: str) -> str:
    return hashlib.sha256(license_key.strip().encode("utf-8")).hexdigest()


def _load_cache(cache_path: Path) -> dict[str, Any]:
    if not cache_path.exists():
        return {}
    try:
        return json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {}


def _save_cache(cache_path: Path, payload: dict[str, Any]) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _verify_online(license_key: str, product_ids: list[str], timeout: float = 8.0) -> dict[str, Any] | None:
    for pid in product_ids:
        body = urllib.parse.urlencode(
            {"license_key": license_key, "product_id": pid, "increment_uses_count": "false"}
        ).encode("utf-8")
        req = urllib.request.Request(
            GUMROAD_VERIFY_URL,
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError:
            continue
        if data.get("success"):
            purchase = data.get("purchase") or {}
            if purchase.get("refunded") or purchase.get("disputed") or purchase.get("chargebacked"):
                return {"valid": False, "reason": "refunded_or_disputed", "product_id": pid}
            return {
                "valid": True,
                "product_id": pid,
                "sale_id": purchase.get("sale_id") or purchase.get("id"),
                "verified_at": time.time(),
            }
    return {"valid": False, "reason": "invalid_key"}


def check_license(
    license_key: str | None = None,
    *,
    enforce: bool | None = None,
    cache_path: Path = DEFAULT_CACHE_PATH,
    grace_hours: int = DEFAULT_GRACE_HOURS,
) -> dict[str, Any]:
    if enforce is None:
        enforce = os.getenv("BAXTER_LICENSE_ENFORCE", "0").strip().lower() in ("1", "true", "yes")

    if os.getenv("BAXTER_OWNER_MODE", "0").strip().lower() in ("1", "true", "yes"):
        return {"active": True, "source": "owner_bypass", "enforced": enforce}

    key = (license_key or os.getenv("BAXTER_GUMROAD_LICENSE_KEY", "")).strip()
    if not key:
        if not enforce:
            return {"active": True, "source": "unenforced_local", "enforced": False}
        return {"active": False, "reason": "missing_license_key", "enforced": True}

    key_digest = _key_hash(key)
    grace_seconds = max(1, grace_hours) * 3600
    product_ids = _configured_product_ids()

    try:
        result = _verify_online(key, product_ids)
    except (urllib.error.URLError, TimeoutError, OSError):
        cached = _load_cache(cache_path)
        if cached.get("key_hash") == key_digest and (time.time() - float(cached.get("verified_at", 0))) <= grace_seconds:
            return {
                "active": True,
                "source": "offline_grace_cache",
                "product_id": cached.get("product_id"),
                "enforced": enforce,
            }
        return {"active": not enforce, "reason": "offline_no_valid_cache", "enforced": enforce}

    if result and result.get("valid"):
        _save_cache(
            cache_path,
            {
                "key_hash": key_digest,
                "product_id": result.get("product_id"),
                "sale_id": result.get("sale_id"),
                "verified_at": result.get("verified_at"),
            },
        )
        return {
            "active": True,
            "source": "gumroad_online",
            "product_id": result.get("product_id"),
            "enforced": enforce,
        }

    return {
        "active": False,
        "reason": (result or {}).get("reason", "invalid_key"),
        "enforced": enforce,
    }


def require_license() -> dict[str, Any]:
    status = check_license()
    if not status.get("active"):
        raise RuntimeError(f"Baxter license check failed: {status.get('reason', 'unauthorized')}")
    return status


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify Baxter Gumroad license with offline grace cache.")
    parser.add_argument("--key", default=None, help="Gumroad license key (or set BAXTER_GUMROAD_LICENSE_KEY)")
    parser.add_argument("--enforce", action="store_true", help="Fail closed if key is missing or invalid")
    args = parser.parse_args()

    res = check_license(args.key, enforce=args.enforce)
    print(json.dumps(res, indent=2))
    sys.exit(0 if res.get("active") else 1)
