"""ADB interaction layer — thin wrapper around adb.exe shell commands."""

import subprocess
import os
import sys
from pathlib import Path


class AdbNotFoundError(Exception):
    """adb.exe not found on the system."""


class AdbTimeoutError(Exception):
    """ADB command timed out."""


class DeviceNotFoundError(Exception):
    """No device connected / authorized."""


class DeviceUnauthorizedError(DeviceNotFoundError):
    """Device connected but not authorized (user needs to allow USB debugging)."""


def find_adb_binary(configured_path: str = "") -> str | None:
    """Locate adb.exe on the system.

    Search order:
    1. ADB_PATH environment variable
    2. Configured path from config.json
    3. PATH environment variable
    4. Common SDK locations
    """
    # Check env var first
    env_path = os.environ.get("ADB_PATH", "")
    if env_path:
        p = Path(env_path)
        if p.exists() and p.is_file():
            return str(p.resolve())

    if configured_path:
        p = Path(configured_path)
        if p.exists() and p.is_file():
            return str(p.resolve())

    # Check PATH
    for path_dir in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(path_dir) / "adb.exe"
        if candidate.exists():
            return str(candidate)

    # Common locations
    candidates = [
        Path.home() / "adb-platform-tools" / "adb.exe",
        Path.home() / "adb" / "adb.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "platform-tools" / "adb.exe",
        Path("C:/") / "platform-tools" / "adb.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)

    return None


def _run_adb_raw(args: list[str], timeout: int = 15) -> subprocess.CompletedProcess:
    """Run an adb command. Raises AdbNotFoundError on failure to find adb."""
    adb = find_adb_binary()
    if not adb:
        raise AdbNotFoundError(
            "未找到 adb.exe。请运行 python setup.py 下载并配置 ADB。"
        )

    cmd = [adb] + args

    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NO_WINDOW  # type: ignore

    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=creationflags,
    )


def list_devices() -> list[tuple[str, str]]:
    """Return list of (serial, status) for connected devices.

    Status is one of: 'device', 'offline', 'unauthorized', 'unknown'.
    """
    try:
        result = _run_adb_raw(["devices", "-l"], timeout=10)
    except (AdbNotFoundError, subprocess.TimeoutExpired):
        return []

    devices: list[tuple[str, str]] = []
    for line in result.stdout.strip().split("\n")[1:]:
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) >= 2:
            serial = parts[0]
            status = parts[1]
            devices.append((serial, status))
    return devices


def get_authorized_device() -> str | None:
    """Return the serial of the first authorized device, or None."""
    for serial, status in list_devices():
        if status == "device":
            return serial
    return None


def check_unauthorized() -> bool:
    """Return True if any device is in 'unauthorized' state."""
    for _, status in list_devices():
        if status == "unauthorized":
            return True
    return False


def get_notifications(timeout: int = 20) -> str:
    """Run 'adb shell dumpsys notification' and return the raw text."""
    try:
        result = _run_adb_raw(
            ["shell", "dumpsys", "notification", "--noredact"], timeout=timeout
        )
        out_len = len(result.stdout) if result.stdout else 0
        if out_len < 50:
            err = (result.stderr or "").strip()
            raise DeviceNotFoundError(
                f"通知数据为空 (rc={result.returncode}, len={out_len}): {err}"
                if err else
                f"通知数据为空 (rc={result.returncode}, len={out_len})"
            )
        return result.stdout
    except subprocess.TimeoutExpired:
        raise DeviceNotFoundError("ADB 命令超时")


def get_device_ip() -> str | None:
    """Get the device's WiFi IP address via ADB."""
    # Method 1: ip route
    try:
        result = _run_adb_raw(
            ["shell", "ip", "route", "show", "default"], timeout=10
        )
        if result.returncode == 0:
            for line in result.stdout.strip().split("\n"):
                line = line.strip()
                if "wlan" in line.lower() or "via" in line:
                    # "default via 192.168.1.1 dev wlan0"
                    parts = line.split()
                    for i, p in enumerate(parts):
                        if p == "src":
                            return parts[i + 1]
    except (AdbNotFoundError, subprocess.TimeoutExpired):
        pass

    # Method 2: ip addr show wlan0
    try:
        result = _run_adb_raw(
            ["shell", "ip", "-4", "addr", "show", "wlan0"], timeout=10
        )
        if result.returncode == 0:
            for line in result.stdout.strip().split("\n"):
                line = line.strip()
                if "inet " in line:
                    # "inet 192.168.1.100/24 ..."
                    parts = line.split()
                    ip = parts[1].split("/")[0] if len(parts) > 1 else ""
                    if ip:
                        return ip
    except (AdbNotFoundError, subprocess.TimeoutExpired):
        pass

    return None


def enable_tcpip(port: int = 5555, timeout: int = 10) -> bool:
    """Enable ADB over TCP/IP on the device. Requires USB connection first."""
    try:
        result = _run_adb_raw(["tcpip", str(port)], timeout=timeout)
        return "restarting" in result.stdout.lower() or result.returncode == 0
    except (AdbNotFoundError, subprocess.TimeoutExpired):
        return False


def connect_wifi(host: str, port: int = 5555, timeout: int = 10) -> bool:
    """Connect to device over WiFi: adb connect <host>:<port>."""
    try:
        target = f"{host}:{port}"
        result = _run_adb_raw(["connect", target], timeout=timeout)
        return "connected" in result.stdout.lower() or "already" in result.stdout.lower()
    except (AdbNotFoundError, subprocess.TimeoutExpired):
        return False


def start_server() -> bool:
    """Start the ADB server."""
    try:
        _run_adb_raw(["start-server"], timeout=10)
        return True
    except (AdbNotFoundError, subprocess.TimeoutExpired):
        return False


def heartbeat_ok(timeout: int = 5) -> bool:
    """Lightweight connectivity check."""
    try:
        result = _run_adb_raw(["shell", "echo", "ok"], timeout=timeout)
        return result.stdout.strip() == "ok"
    except (AdbNotFoundError, subprocess.TimeoutExpired):
        return False
