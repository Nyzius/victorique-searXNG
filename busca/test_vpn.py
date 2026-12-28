import asyncio
import json
from unittest.mock import AsyncMock
from fastapi.testclient import TestClient
import server
import vpn_panel as vpn
import pytest


@pytest.fixture(autouse=True)
def private(monkeypatch, tmp_path):
    monkeypatch.setattr(vpn, "BASE", tmp_path)
    monkeypatch.setattr(vpn, "AUTH", tmp_path / "config.toml")
    monkeypatch.setattr(vpn, "ENDPOINT", tmp_path / "peer")
    monkeypatch.setattr(vpn, "PENDING", tmp_path / "pending")
    monkeypatch.setattr(vpn, "LAST", tmp_path / "last")
    monkeypatch.setattr(vpn, "message", "")
    monkeypatch.setattr(vpn, "job", None)
    monkeypatch.setattr(vpn, "next_poll", 0)


def test_iptables(tmp_path):
    (tmp_path / "servers").mkdir()
    data = [
        dict(server_name=n, ips=[ip], vpn="wireguard", free=True)
        for n, ip in (("NL-FREE#1", "192.0.2.1"), ("CA-FREE#2", "192.0.2.2"))
    ]
    (tmp_path / "servers/protonvpn.json").write_text(json.dumps({"servers": data}))
    rule = "-A OUTPUT -d 192.0.2.1/32 -o eth0 -p udp -m udp --dport 51820 -j ACCEPT\n"
    vpn.ENDPOINT.write_text(rule)
    assert vpn.current()[0] == "NL-FREE#1"
    vpn.ENDPOINT.write_text(rule + rule.replace("192.0.2.1", "192.0.2.2"))
    assert vpn.current()[0] is None


def test_guard():
    with TestClient(server.app, base_url=server.BASE) as c:
        assert c.post("/vpn/trocar", json={}).status_code == 403
        assert c.post("/vpn/trocar", headers={"Origin": "https://example.com"}, json={}).status_code == 403
        assert c.post("/vpn/trocar", headers={"Origin": server.BASE}, json={}).status_code == 503


@pytest.mark.parametrize("other", ["NL-FREE#1", "US-FREE#7"])
def test_change(monkeypatch, other):
    async def run():
        ctl = AsyncMock(return_value=None)
        monkeypatch.setattr(vpn, "control", ctl)
        monkeypatch.setattr(
            vpn, "state", AsyncMock(side_effect=["running", "stopped", "running", "running", "running"])
        )
        peers = iter([("NL-FREE#1", 8), (other, 10)])
        monkeypatch.setattr(vpn, "current", lambda: next(peers))
        assert (await vpn.change())["ok"]
        assert vpn.busy()
        await vpn.job
        assert vpn.LAST.exists() and not vpn.PENDING.exists()
        assert [x.args[0] for x in ctl.await_args_list] == ["stopped", "running"]
        assert ("mesmo servidor" if other == "NL-FREE#1" else other) in vpn.message
        with pytest.raises(server.HTTPException) as exc:
            await vpn.change()
        assert exc.value.status_code == 429

    asyncio.run(run())


def test_restart_after_interruption(monkeypatch):
    async def run():
        vpn.PENDING.touch()
        vpn.AUTH.touch()
        monkeypatch.setattr(vpn, "state", AsyncMock(side_effect=["stopped", "running"]))
        ctl = AsyncMock()
        monkeypatch.setattr(vpn, "control", ctl)
        await vpn.recover()
        await vpn.job
        ctl.assert_awaited_once_with("running")
        assert not vpn.PENDING.exists()

    asyncio.run(run())


def test_attempt_reconnect_even_on_timeout(monkeypatch):
    ctl = AsyncMock(side_effect=[TimeoutError(), None])
    monkeypatch.setattr(vpn, "state", AsyncMock(side_effect=["stopped", "running"]))
    monkeypatch.setattr(vpn, "control", ctl)
    asyncio.run(vpn.switch())
    assert [x.args[0] for x in ctl.await_args_list] == ["stopped", "running"]
    assert not vpn.PENDING.exists()


def test_old_metrics_not_displayed(monkeypatch):
    monkeypatch.setattr(vpn, "samples", [{"name": "exemplo", "load": 10}])
    monkeypatch.setattr(vpn, "load_samples", AsyncMock())
    monkeypatch.setattr(vpn, "last_success", vpn.time.time() - 425)
    assert not asyncio.run(vpn.report())["servers"]
