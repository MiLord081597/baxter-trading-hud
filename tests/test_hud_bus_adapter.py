from pathlib import Path
from types import SimpleNamespace

import hud_bus_adapter


def _event(event_type: str):
    return SimpleNamespace(
        event_type=event_type,
        timestamp="2026-12-19T10:00:00Z",
        payload={},
    )


def test_kill_switch_event_stays_active_when_file_is_absent(tmp_path: Path):
    state = hud_bus_adapter.HUDState()
    state.apply(1, _event("KILL_SWITCH_TRIP"))

    changed = hud_bus_adapter.sync_kill_switch_file(
        state, tmp_path / "missing" / "KILL_SWITCH"
    )

    assert changed is False
    assert state.kill_switch_active is True
    assert state.kill_switch_file_active is False


def test_kill_switch_file_overlays_event_state_and_can_be_removed(monkeypatch, tmp_path: Path):
    state = hud_bus_adapter.HUDState()
    switch_file = tmp_path / "KILL_SWITCH"
    switch_file.touch()
    monkeypatch.setattr(hud_bus_adapter, "SVG_TARGET", tmp_path / "hud.svg")

    assert hud_bus_adapter.sync_kill_switch_file(state, switch_file) is True
    hud_bus_adapter.render_svg(state)
    assert "KILL-SWITCH TRIPPED" in (tmp_path / "hud.svg").read_text(encoding="utf-8")

    switch_file.unlink()
    assert hud_bus_adapter.sync_kill_switch_file(state, switch_file) is True
    assert state.kill_switch_file_active is False


def test_topstepx_configuration_error_is_visible(monkeypatch, tmp_path: Path):
    state = hud_bus_adapter.HUDState()
    state.topstepx_status = "CONFIG ERROR (ValueError)"
    monkeypatch.setattr(hud_bus_adapter, "SVG_TARGET", tmp_path / "hud.svg")

    hud_bus_adapter.render_svg(state)

    svg = (tmp_path / "hud.svg").read_text(encoding="utf-8")
    assert "TOPSTEPX TELEMETRY ERROR" in svg
    assert 'fill="#7f1d1d"' in svg
