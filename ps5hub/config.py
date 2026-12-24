"""Load and validate config.toml.

Validation enforces the project's safety rules at startup, so a typo cannot expose the app
to the internet:
- ps5.ip and pkg_server.allowed_ips must be LAN/loopback addresses.
- ui.host must be loopback (the management UI/API is never reachable from the LAN).
- pkg_server.bind_host must be "auto" or a LAN/loopback address (never 0.0.0.0 or public).
"""

from __future__ import annotations

import ipaddress
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ps5hub.netutil import is_lan_address, resolve_lan_ip

DEFAULT_CONFIG_NAME = "config.toml"
CONFIG_ENV_VAR = "PS5HUB_CONFIG"
DPI_MODES = ("v1", "v2")


class ConfigError(Exception):
    """Config is missing or violates a rule. The message is shown to the user as-is."""


@dataclass(frozen=True)
class Ps5Config:
    ip: str
    dpi_mode: str
    dpi_v1_port: int
    dpi_v2_port: int
    dpi_timeout: float
    dpi_v2_submit: DpiV2Submit
    # Read-only FTP on the PS5 (etaHEN/Elf Arsenal ftpsrv) used to see which games are installed.
    ftp_port: int = 2121
    library_check: bool = True


@dataclass(frozen=True)
class DpiV2Submit:
    """How to submit an install URL to etaHEN DPI v2. Copied by the user from the real request
    (T0: browser DevTools → Network while installing from the DPI web UI). Empty path = not configured.
    `{url}` in path/body is replaced by the download URL (escaped for the content type)."""

    path: str
    method: str
    body: str
    content_type: str

    @property
    def configured(self) -> bool:
        return bool(self.path)


@dataclass(frozen=True)
class UiConfig:
    host: str
    port: int


@dataclass(frozen=True)
class PkgServerConfig:
    bind_host: str  # "auto" or a LAN/loopback IP
    port: int
    allowed_ips: tuple[str, ...]  # always contains ps5.ip; 127.0.0.1 is implicit (see is_allowed)

    def is_allowed(self, client_ip: str) -> bool:
        try:
            addr = ipaddress.ip_address(client_ip)
        except ValueError:
            return False
        return _canonical_ip(client_ip) in self.allowed_ips or addr.is_loopback


@dataclass(frozen=True)
class InstallConfig:
    min_gap_seconds: float
    auto_install: bool


@dataclass(frozen=True)
class PathsConfig:
    inbox_dir: Path
    data_dir: Path

    @property
    def icons_dir(self) -> Path:
        return self.data_dir / "icons"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "ps5hub.sqlite3"


@dataclass(frozen=True)
class WatcherConfig:
    stable_seconds: float


@dataclass(frozen=True)
class Config:
    ps5: Ps5Config
    ui: UiConfig
    pkg_server: PkgServerConfig
    install: InstallConfig
    paths: PathsConfig
    watcher: WatcherConfig

    def pkg_server_host(self) -> str:
        """Concrete IP the pkg server binds to and puts into download URLs."""
        if self.pkg_server.bind_host == "auto":
            return resolve_lan_ip(self.ps5.ip)
        return self.pkg_server.bind_host

    def ensure_dirs(self) -> None:
        for d in (self.paths.inbox_dir, self.paths.data_dir, self.paths.icons_dir):
            d.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------- loading


def default_config_path() -> Path:
    return Path(os.environ.get(CONFIG_ENV_VAR, DEFAULT_CONFIG_NAME))


def load_config(path: Path | None = None) -> Config:
    path = Path(path) if path is not None else default_config_path()
    if not path.is_file():
        raise ConfigError(
            f"Không tìm thấy file cấu hình {path}. "
            "Copy config.example.toml thành config.toml rồi sửa IP PS5."
        )
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8-sig"))  # NOSONAR - config path is chosen by the local user (--config), not by remote input
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: lỗi cú pháp TOML: {exc}") from exc
    return parse_config(raw, base_dir=path.resolve().parent)


def _canonical_ip(value: str) -> str:
    """One spelling per address ("fd00::0001" → "fd00::1"), so whitelist lookups compare equal."""
    return str(ipaddress.ip_address(value.strip()))


def parse_config(raw: dict[str, Any], base_dir: Path) -> Config:
    ps5_raw = _section(raw, "ps5")
    ps5_ip = _str(ps5_raw, "ps5.ip", required=True)
    if not is_lan_address(ps5_ip):
        raise ConfigError(f"ps5.ip = {ps5_ip!r} phải là IP LAN (vd 192.168.x.x) — không dùng IP public.")
    ps5_ip = _canonical_ip(ps5_ip)
    dpi_mode = _str(ps5_raw, "ps5.dpi_mode", default="v2")
    if dpi_mode not in DPI_MODES:
        raise ConfigError(f"ps5.dpi_mode = {dpi_mode!r} không hợp lệ, chỉ nhận {DPI_MODES}.")
    ps5 = Ps5Config(
        ip=ps5_ip,
        dpi_mode=dpi_mode,
        dpi_v1_port=_port(ps5_raw, "ps5.dpi_v1_port", 9090),
        dpi_v2_port=_port(ps5_raw, "ps5.dpi_v2_port", 12800),
        dpi_timeout=_positive(ps5_raw, "ps5.dpi_timeout", 10.0),
        dpi_v2_submit=_dpi_v2_submit(ps5_raw),
        ftp_port=_port(ps5_raw, "ps5.ftp_port", 2121),
        library_check=_bool(ps5_raw, "ps5.library_check", True),
    )

    ui_raw = _section(raw, "ui")
    ui_host = _str(ui_raw, "ui.host", default="127.0.0.1")
    if not _is_loopback(ui_host):
        raise ConfigError(
            f"ui.host = {ui_host!r}: giao diện quản lý chỉ được chạy trên 127.0.0.1 "
            "để máy khác trong LAN không điều khiển được tool."
        )
    ui = UiConfig(host=ui_host, port=_port(ui_raw, "ui.port", 8000))

    pkg_raw = _section(raw, "pkg_server")
    bind_host = _str(pkg_raw, "pkg_server.bind_host", default="auto")
    if bind_host != "auto" and not is_lan_address(bind_host):
        raise ConfigError(
            f"pkg_server.bind_host = {bind_host!r}: chỉ nhận \"auto\" hoặc IP LAN của PC "
            "(không dùng 0.0.0.0 hay IP public)."
        )
    allowed = pkg_raw.get("allowed_ips", [])
    if not isinstance(allowed, list) or not all(isinstance(x, str) for x in allowed):
        raise ConfigError("pkg_server.allowed_ips phải là danh sách chuỗi IP.")
    for ip in allowed:
        if not is_lan_address(ip):
            raise ConfigError(f"pkg_server.allowed_ips chứa {ip!r} không phải IP LAN.")
    if bind_host != "auto":
        bind_host = _canonical_ip(bind_host)
    allowed_ips = tuple(dict.fromkeys([ps5_ip, *(_canonical_ip(ip) for ip in allowed)]))
    pkg_server = PkgServerConfig(
        bind_host=bind_host,
        port=_port(pkg_raw, "pkg_server.port", 8800),
        allowed_ips=allowed_ips,
    )
    if pkg_server.port == ui.port:
        raise ConfigError("pkg_server.port phải khác ui.port.")

    install_raw = _section(raw, "install")
    install = InstallConfig(
        min_gap_seconds=_non_negative(install_raw, "install.min_gap_seconds", 5.0),
        auto_install=_bool(install_raw, "install.auto_install", False),
    )

    paths_raw = _section(raw, "paths")
    paths = PathsConfig(
        inbox_dir=_path(paths_raw, "inbox_dir", "inbox", base_dir),
        data_dir=_path(paths_raw, "data_dir", "data", base_dir),
    )

    watcher_raw = _section(raw, "watcher")
    watcher = WatcherConfig(stable_seconds=_positive(watcher_raw, "watcher.stable_seconds", 5.0))

    return Config(ps5=ps5, ui=ui, pkg_server=pkg_server, install=install, paths=paths, watcher=watcher)


def _dpi_v2_submit(sec: dict[str, Any]) -> DpiV2Submit:
    path = sec.get("dpi_v2_submit_path", "")
    method = sec.get("dpi_v2_submit_method", "POST")
    body = sec.get("dpi_v2_submit_body", '{"url": "{url}"}')
    content_type = sec.get("dpi_v2_submit_content_type", "application/json")
    for key, value in (("path", path), ("method", method), ("body", body), ("content_type", content_type)):
        if not isinstance(value, str):
            raise ConfigError(f"ps5.dpi_v2_submit_{key} phải là chuỗi.")
    method = method.strip().upper()
    if method not in ("GET", "POST"):
        raise ConfigError("ps5.dpi_v2_submit_method chỉ nhận GET hoặc POST.")
    path = path.strip()
    if path:
        if not path.startswith("/") or "://" in path or any(c.isspace() for c in path):
            raise ConfigError("ps5.dpi_v2_submit_path phải là đường dẫn bắt đầu bằng '/', ví dụ \"/install\".")
        if "{url}" not in path and (method == "GET" or "{url}" not in body):
            raise ConfigError("ps5.dpi_v2_submit_path / _body phải chứa {url} để chèn URL tải gói.")
    return DpiV2Submit(path=path, method=method, body=body, content_type=content_type.strip())


# ---------------------------------------------------------------- field helpers


def _section(raw: dict[str, Any], name: str) -> dict[str, Any]:
    value = raw.get(name, {})
    if not isinstance(value, dict):
        raise ConfigError(f"[{name}] phải là một bảng TOML.")
    return value


def _key(dotted: str) -> str:
    return dotted.rsplit(".", 1)[-1]


def _str(sec: dict[str, Any], dotted: str, default: str | None = None, required: bool = False) -> str:
    key = _key(dotted)
    if key not in sec:
        if required or default is None:
            raise ConfigError(f"Thiếu {dotted} trong config.")
        return default
    value = sec[key]
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{dotted} phải là chuỗi không rỗng.")
    return value.strip()


def _port(sec: dict[str, Any], dotted: str, default: int) -> int:
    value = sec.get(_key(dotted), default)
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 65535:
        raise ConfigError(f"{dotted} = {value!r} phải là cổng 1–65535.")
    return value


def _number(sec: dict[str, Any], dotted: str, default: float) -> float:
    value = sec.get(_key(dotted), default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{dotted} = {value!r} phải là số.")
    return float(value)


def _positive(sec: dict[str, Any], dotted: str, default: float) -> float:
    value = _number(sec, dotted, default)
    if value <= 0:
        raise ConfigError(f"{dotted} phải > 0.")
    return value


def _non_negative(sec: dict[str, Any], dotted: str, default: float) -> float:
    value = _number(sec, dotted, default)
    if value < 0:
        raise ConfigError(f"{dotted} phải >= 0.")
    return value


def _bool(sec: dict[str, Any], dotted: str, default: bool) -> bool:
    value = sec.get(_key(dotted), default)
    if not isinstance(value, bool):
        raise ConfigError(f"{dotted} phải là true/false.")
    return value


def _path(sec: dict[str, Any], key: str, default: str, base_dir: Path) -> Path:
    value = sec.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"paths.{key} phải là đường dẫn.")
    p = Path(value)
    return (p if p.is_absolute() else base_dir / p).resolve()


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False
