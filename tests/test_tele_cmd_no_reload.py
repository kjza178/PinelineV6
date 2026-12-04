"""Sidecar không importlib.reload module có trạng thái (test_channel: daemon recheck + cooldown robot; hongguo: MainKt)."""
from pathlib import Path


def test_agent_tele_cmd_has_no_importlib_reload():
    src = (Path(__file__).resolve().parents[1] / "agents" / "agent_tele_cmd.py").read_text(encoding="utf-8")
    assert "importlib.reload(" not in src
