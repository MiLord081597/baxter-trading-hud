import io
import json
import time
import urllib.error
from pathlib import Path

import pytest

import license_guard


class _FakeHTTPResponse:
    def __init__(self, payload: dict):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_unenforced_local_passes_without_key(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("BAXTER_GUMROAD_LICENSE_KEY", raising=False)
    monkeypatch.delenv("BAXTER_OWNER_MODE", raising=False)
    monkeypatch.setenv("BAXTER_LICENSE_ENFORCE", "0")

    res = license_guard.check_license(cache_path=tmp_path / "cache.json")
    assert res["active"] is True
    assert res["source"] == "unenforced_local"


def test_enforced_rejects_missing_key(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("BAXTER_GUMROAD_LICENSE_KEY", raising=False)
    monkeypatch.delenv("BAXTER_OWNER_MODE", raising=False)
    monkeypatch.setenv("BAXTER_LICENSE_ENFORCE", "1")

    res = license_guard.check_license(cache_path=tmp_path / "cache.json")
    assert res["active"] is False
    assert res["reason"] == "missing_license_key"

    with pytest.raises(RuntimeError, match="missing_license_key"):
        license_guard.require_license()


def test_owner_bypass_overrides_enforce(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("BAXTER_GUMROAD_LICENSE_KEY", raising=False)
    monkeypatch.setenv("BAXTER_LICENSE_ENFORCE", "1")
    monkeypatch.setenv("BAXTER_OWNER_MODE", "1")

    res = license_guard.check_license(cache_path=tmp_path / "cache.json")
    assert res["active"] is True
    assert res["source"] == "owner_bypass"


def test_online_verify_writes_cache_and_rejects_refunded(monkeypatch, tmp_path: Path):
    cache_file = tmp_path / "license_cache.json"
    monkeypatch.delenv("BAXTER_OWNER_MODE", raising=False)

    def fake_urlopen_ok(req, timeout=8.0):
        return _FakeHTTPResponse({"success": True, "purchase": {"sale_id": "sale_hud_1", "refunded": False}})

    monkeypatch.setattr(license_guard.urllib.request, "urlopen", fake_urlopen_ok)
    ok = license_guard.check_license("HUD-KEY-VALID", enforce=True, cache_path=cache_file)
    assert ok["active"] is True
    assert ok["source"] == "gumroad_online"
    assert cache_file.exists()

    def fake_urlopen_refunded(req, timeout=8.0):
        return _FakeHTTPResponse({"success": True, "purchase": {"sale_id": "sale_hud_1", "refunded": True}})

    monkeypatch.setattr(license_guard.urllib.request, "urlopen", fake_urlopen_refunded)
    bad = license_guard.check_license("HUD-KEY-VALID", enforce=True, cache_path=cache_file)
    assert bad["active"] is False
    assert bad["reason"] == "refunded_or_disputed"


def test_offline_grace_cache_valid_and_expired(monkeypatch, tmp_path: Path):
    cache_file = tmp_path / "license_cache.json"
    monkeypatch.delenv("BAXTER_OWNER_MODE", raising=False)

    def fake_urlopen_offline(req, timeout=8.0):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(license_guard.urllib.request, "urlopen", fake_urlopen_offline)

    fresh_payload = {
        "key_hash": license_guard._key_hash("OFFLINE-KEY"),
        "product_id": license_guard.DEFAULT_PRODUCT_IDS[0],
        "sale_id": "sale_offline",
        "verified_at": time.time() - 3600,
    }
    cache_file.write_text(json.dumps(fresh_payload), encoding="utf-8")

    within_grace = license_guard.check_license("OFFLINE-KEY", enforce=True, cache_path=cache_file, grace_hours=72)
    assert within_grace["active"] is True
    assert within_grace["source"] == "offline_grace_cache"

    expired_payload = {**fresh_payload, "verified_at": time.time() - (73 * 3600)}
    cache_file.write_text(json.dumps(expired_payload), encoding="utf-8")

    expired = license_guard.check_license("OFFLINE-KEY", enforce=True, cache_path=cache_file, grace_hours=72)
    assert expired["active"] is False
    assert expired["reason"] == "offline_no_valid_cache"
