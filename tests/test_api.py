from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ps5hub.config import Config
from ps5hub.install_queue import MissingBase, QueueSnapshot
from ps5hub.main import create_ui_app
from ps5hub.models import PackageStatus
from ps5hub.services import Services, build_services
from tests.pkgbuilder import PkgSpec, build_pkg, default_sfo

S = PackageStatus
LOCAL = "http://127.0.0.1:8000"


class FakeDpi:
    def __init__(self, online: bool = True) -> None:
        self.online = online
        self.pings = 0

    def ping(self) -> bool:
        self.pings += 1
        return self.online


class FakeQueue:
    def __init__(self, services: Services) -> None:
        self.s = services
        self.pending: list[int] = []
        self.paused = False
        self.pause_reason: str | None = None
        self.started = self.stopped = False

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.stopped = True

    def enqueue(self, package_id: int, confirm_missing_base: bool = False) -> None:
        pkg = self.s.catalog.require(package_id)
        if pkg.pkg_kind.value != "base" and not confirm_missing_base and not self.s.catalog.has_base(pkg.title_id):
            raise MissingBase(package_id, pkg.title_id)
        self.s.catalog.set_status(package_id, S.QUEUED)
        self.pending.append(package_id)

    def enqueue_title(self, title_id: str) -> None:
        for p in self.s.catalog.list_title(title_id):
            if p.status is S.PARSED:
                self.enqueue(p.id, confirm_missing_base=True)

    def cancel(self, package_id: int) -> None:
        self.s.catalog.set_status(package_id, S.PARSED)
        self.pending.remove(package_id)

    def pause(self, reason: str | None = None) -> None:
        self.paused, self.pause_reason = True, reason

    def resume(self) -> None:
        self.paused, self.pause_reason = False, None

    def snapshot(self) -> QueueSnapshot:
        return QueueSnapshot(True, self.paused, self.pause_reason, None, list(self.pending))


@pytest.fixture
def services(config: Config) -> Services:
    config.ensure_dirs()
    return build_services(config, pkg_host="192.168.1.10", with_watcher=False)


@pytest.fixture
def with_queue(services: Services) -> Services:
    services.dpi = FakeDpi()
    services.queue = FakeQueue(services)
    services.unavailable_reason = None
    return services


def client_for(services: Services) -> TestClient:
    return TestClient(create_ui_app(services.config, services), base_url=LOCAL)


def add_pkg(services: Services, name: str, data: bytes | None = None) -> int:
    p = services.config.paths.inbox_dir / name
    p.write_bytes(data if data is not None else build_pkg(PkgSpec.game()))
    services.ingestor.handle_ready(p)
    return services.catalog.get_by_path(p).id


# ---------------------------------------------------------------- without T4 (current state)


def test_build_services_v2_not_configured(services: Services) -> None:
    """Default config: DPI v2 without a submit endpoint → can ping, cannot install."""
    assert services.dpi is not None and services.queue is None
    assert "dpi_v2_submit_path" in services.unavailable_reason


def test_status_when_install_unavailable(services: Services) -> None:
    services.dpi = FakeDpi(online=True)  # never touch the network in tests
    body = client_for(services).get("/api/ps5/status").json()
    assert body["dpi_available"] is True and body["online"] is True
    assert body["install_available"] is False
    assert "dpi_v2_submit_path" in body["install_unavailable_reason"]


def test_build_services_v1_has_queue(tmp_path: Path, raw_config) -> None:
    from ps5hub.config import parse_config

    raw_config["ps5"]["dpi_mode"] = "v1"
    cfg = parse_config(raw_config, base_dir=tmp_path)
    cfg.ensure_dirs()
    s = build_services(cfg, "192.168.1.10", with_watcher=False)
    assert s.queue is not None and s.unavailable_reason is None
    assert s.queue.url_for_token("abc") == "http://192.168.1.10:8800/pkg/abc"


def test_install_without_queue_is_503(services: Services) -> None:
    pid = add_pkg(services, "a.pkg")
    resp = client_for(services).post(f"/api/packages/{pid}/install")
    assert resp.status_code == 503
    assert resp.json()["code"] == "dpi_unavailable"


def test_queue_without_queue(services: Services) -> None:
    body = client_for(services).get("/api/queue").json()
    assert body["available"] is False


def test_config_endpoint(services: Services) -> None:
    body = client_for(services).get("/api/config").json()
    assert body["ps5_ip"] == "192.168.1.50"
    assert body["pkg_server"] == "http://192.168.1.10:8800"
    assert body["install_available"] is False


# ---------------------------------------------------------------- catalog views


def test_games_grouped(services: Services) -> None:
    add_pkg(services, "base.pkg")
    add_pkg(services, "upd.pkg", build_pkg(PkgSpec.game(default_sfo(CATEGORY="gp", APP_VER="01.05"))))
    add_pkg(services, "junk.pkg", b"junk" * 500)
    body = client_for(services).get("/api/games").json()
    assert len(body["titles"]) == 1
    t = body["titles"][0]
    assert t["title_id"] == "CUSA12345" and t["has_base"] is True
    assert [p["file_name"] for p in t["packages"]] == ["base.pkg", "upd.pkg"]
    assert t["icon_url"].startswith("/icons/")
    assert [p["file_name"] for p in body["others"]] == ["junk.pkg"]
    assert body["others"][0]["status"] == "invalid"
    assert "token" not in t["packages"][0]


def test_get_package_and_404(services: Services) -> None:
    pid = add_pkg(services, "a.pkg")
    c = client_for(services)
    assert c.get(f"/api/packages/{pid}").json()["title"] == "Test Game ✓"
    resp = c.get("/api/packages/999")
    assert resp.status_code == 404 and resp.json()["code"] == "not_found"


def test_icon(services: Services) -> None:
    pid = add_pkg(services, "a.pkg")
    c = client_for(services)
    resp = c.get(f"/icons/{pid}.png")
    assert resp.status_code == 200 and resp.headers["content-type"] == "image/png"
    assert c.get("/icons/999.png").status_code == 404
    assert c.get("/icons/..%2F..%2Fconfig.png").status_code == 404


def test_delete_keeps_file(services: Services) -> None:
    pid = add_pkg(services, "a.pkg")
    resp = client_for(services).delete(f"/api/packages/{pid}")
    assert resp.status_code == 200
    assert services.catalog.get(pid).hidden  # kept (hidden), so the watcher does not re-add it
    assert (services.config.paths.inbox_dir / "a.pkg").exists()


def test_rescan(services: Services) -> None:
    pid = add_pkg(services, "a.pkg", b"junk" * 500)
    (services.config.paths.inbox_dir / "a.pkg").write_bytes(build_pkg(PkgSpec.game()))
    body = client_for(services).post(f"/api/packages/{pid}/rescan").json()
    assert body["status"] == "parsed"


def test_rescan_missing_file(services: Services) -> None:
    pid = add_pkg(services, "a.pkg")
    (services.config.paths.inbox_dir / "a.pkg").unlink()
    resp = client_for(services).post(f"/api/packages/{pid}/rescan")
    assert resp.status_code == 409 and resp.json()["code"] == "file_missing"


def test_logs(services: Services) -> None:
    add_pkg(services, "a.pkg")
    logs = client_for(services).get("/api/logs?limit=5").json()
    assert logs[0]["action"] == "parse"
    assert client_for(services).get("/api/logs?limit=0").status_code == 422


# ---------------------------------------------------------------- install / queue (fake T4)


def test_install_flow(with_queue: Services) -> None:
    pid = add_pkg(with_queue, "a.pkg")
    c = client_for(with_queue)
    assert c.post(f"/api/packages/{pid}/install").json()["status"] == "queued"
    q = c.get("/api/queue").json()
    assert [p["id"] for p in q["pending"]] == [pid]
    # cannot delete or rescan while queued
    assert c.delete(f"/api/packages/{pid}").status_code == 409
    assert c.post(f"/api/packages/{pid}/rescan").status_code == 409
    # queued twice → invalid transition
    resp = c.post(f"/api/packages/{pid}/install")
    assert resp.status_code == 409 and resp.json()["code"] == "invalid_state"
    assert c.post(f"/api/packages/{pid}/cancel").json()["status"] == "parsed"


def test_install_invalid_package_refused(with_queue: Services) -> None:
    pid = add_pkg(with_queue, "junk.pkg", b"junk" * 500)
    resp = client_for(with_queue).post(f"/api/packages/{pid}/install")
    assert resp.status_code == 409 and resp.json()["code"] == "invalid_state"


def test_install_missing_base_needs_confirmation(with_queue: Services) -> None:
    pid = add_pkg(with_queue, "upd.pkg", build_pkg(PkgSpec.game(default_sfo(CATEGORY="gp"))))
    c = client_for(with_queue)
    resp = c.post(f"/api/packages/{pid}/install")
    assert resp.status_code == 409 and resp.json()["code"] == "missing_base"
    resp = c.post(f"/api/packages/{pid}/install", json={"confirm_missing_base": True})
    assert resp.status_code == 200 and resp.json()["status"] == "queued"


def test_install_file_missing(with_queue: Services) -> None:
    pid = add_pkg(with_queue, "a.pkg")
    (with_queue.config.paths.inbox_dir / "a.pkg").unlink()
    resp = client_for(with_queue).post(f"/api/packages/{pid}/install")
    assert resp.status_code == 409 and resp.json()["code"] == "file_missing"


def test_install_title(with_queue: Services) -> None:
    add_pkg(with_queue, "base.pkg")
    add_pkg(with_queue, "upd.pkg", build_pkg(PkgSpec.game(default_sfo(CATEGORY="gp", APP_VER="01.05"))))
    c = client_for(with_queue)
    body = c.post("/api/titles/CUSA12345/install").json()
    assert [p["status"] for p in body["packages"]] == ["queued", "queued"]
    assert c.post("/api/titles/CUSA00000/install").status_code == 404


def test_pause_resume(with_queue: Services) -> None:
    c = client_for(with_queue)
    assert c.post("/api/queue/pause").json()["paused"] is True
    assert c.post("/api/queue/resume").json()["paused"] is False


def test_ps5_status_cached(with_queue: Services) -> None:
    c = client_for(with_queue)
    assert c.get("/api/ps5/status").json()["online"] is True
    c.get("/api/ps5/status")
    assert with_queue.dpi.pings == 1  # second call served from cache


def test_lifespan_starts_and_stops_services(with_queue: Services) -> None:
    with client_for(with_queue):
        assert with_queue.queue.started
    assert with_queue.queue.stopped


# ---------------------------------------------------------------- pkg server resolver


def test_resolve_token_only_for_valid_packages(services: Services) -> None:
    good = services.catalog.get(add_pkg(services, "a.pkg"))
    bad = services.catalog.get(add_pkg(services, "junk.pkg", b"junk" * 500))
    assert services.resolve_token(good.token) == good.path
    assert services.resolve_token(bad.token) is None  # INVALID never served
    assert services.resolve_token("nope") is None
    assert services.url_for_token(good.token) == f"http://192.168.1.10:8800/pkg/{good.token}/a.pkg"


# ---------------------------------------------------------------- upload


def test_upload_ok(services: Services) -> None:
    data = build_pkg(PkgSpec.game())
    client = client_for(services)
    resp = client.post("/api/upload?name=My Game.pkg", content=data)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"file_name": "My Game.pkg", "size": len(data)}
    inbox = services.config.paths.inbox_dir
    assert (inbox / "My Game.pkg").read_bytes() == data
    assert not (inbox / "My Game.pkg.part").exists()
    # Immediately ingested without waiting for InboxWatcher's stable_seconds delay.
    games = client.get("/api/games").json()
    assert len(games["titles"]) == 1
    assert games["titles"][0]["packages"][0]["status"] == "parsed"


def test_upload_large_streamed(services: Services) -> None:
    data = b"\x7fCNT" + b"\x01" * (9 * 1024 * 1024 + 1)  # PS4 magic first (upload checks it)

    def gen():
        for i in range(0, len(data), 65536):
            yield data[i : i + 65536]

    resp = client_for(services).post("/api/upload?name=big.pkg", content=gen())
    assert resp.status_code == 200
    assert (services.config.paths.inbox_dir / "big.pkg").stat().st_size == len(data)


@pytest.mark.parametrize(
    "name",
    ["../evil.pkg", "..\\evil.pkg", "C:\\x.pkg", "a/b.pkg", "evil.exe", "a.pkg.exe", "con.pkg", "a?.pkg", ".hidden.pkg", "", "x" * 300 + ".pkg"],
)
def test_upload_bad_names(services: Services, name: str) -> None:
    resp = client_for(services).post("/api/upload", params={"name": name}, content=b"x")
    assert resp.status_code in (400, 422), name
    assert list(services.config.paths.inbox_dir.iterdir()) == []
    assert not (services.config.paths.inbox_dir.parent / "evil.pkg").exists()


def test_upload_existing_refused(services: Services) -> None:
    (services.config.paths.inbox_dir / "a.pkg").write_bytes(b"old")
    resp = client_for(services).post("/api/upload?name=a.pkg", content=b"new")
    assert resp.status_code == 409
    assert (services.config.paths.inbox_dir / "a.pkg").read_bytes() == b"old"


def test_upload_incomplete_cleans_part(services: Services) -> None:
    """Client promised 10 bytes, sent 3 (connection dropped): nothing may be left in the inbox."""
    resp = client_for(services).post("/api/upload?name=a.pkg", content=b"\x7fCNTabc", headers={"Content-Length": "10"})
    assert resp.status_code == 400
    assert resp.json()["code"] == "incomplete"
    assert list(services.config.paths.inbox_dir.iterdir()) == []


def test_upload_disk_full(services: Services, monkeypatch: pytest.MonkeyPatch) -> None:
    import shutil

    monkeypatch.setattr(shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(100, 99, 1))
    resp = client_for(services).post("/api/upload?name=a.pkg", content=b"abc")
    assert resp.status_code == 507


# ---------------------------------------------------------------- guard still applies


def test_api_cross_origin_blocked(with_queue: Services) -> None:
    pid = add_pkg(with_queue, "a.pkg")
    resp = client_for(with_queue).post(f"/api/packages/{pid}/install", headers={"Origin": "http://evil.example"})
    assert resp.status_code == 403
    assert with_queue.catalog.get(pid).status is S.PARSED


def test_api_rebinding_blocked(services: Services) -> None:
    c = TestClient(create_ui_app(services.config, services), base_url="http://evil.example:8000")
    assert c.get("/api/games").status_code == 403
