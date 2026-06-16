"""Connection manager: USB / WiFi auto-detect, health checks, fallback."""

import time
from dataclasses import dataclass

from adb_utils import (
    DeviceNotFoundError,
    DeviceUnauthorizedError,
    check_unauthorized,
    connect_wifi,
    enable_tcpip,
    get_authorized_device,
    get_device_ip,
    heartbeat_ok,
    start_server,
)


@dataclass
class ConnectionConfig:
    mode: str = "auto"       # "auto" | "usb" | "wifi"
    wifi_enabled: bool = False
    wifi_host: str = ""
    wifi_port: int = 5555
    fallback_hosts: list[str] | None = None


class ConnectionManager:
    """Manages ADB connection to the device with automatic failover."""

    def __init__(self, config: ConnectionConfig):
        self.config = config
        self.current_mode: str = "unknown"
        self.current_info: str = "未连接"
        self._consecutive_failures: int = 0
        self._heartbeat_counter: int = 0
        self._wifi_attempted: bool = False

    def ensure_connected(self) -> bool:
        """Ensure a device is connected. Try WiFi first, then USB. Return True if ok."""
        self._heartbeat_counter += 1

        # Lightweight heartbeat every 5th cycle
        if self._heartbeat_counter % 5 == 0 and self.current_mode != "unknown":
            if heartbeat_ok():
                self._consecutive_failures = 0
                return True

        # Check for unauthorized device (user needs to tap "Allow")
        if check_unauthorized():
            raise DeviceUnauthorizedError(
                "请在手机上点击「允许 USB 调试」对话框，然后重试。"
            )

        # Try WiFi first if configured (primary host + fallbacks)
        if self.config.wifi_enabled:
            hosts = [self.config.wifi_host] if self.config.wifi_host else []
            if self.config.fallback_hosts:
                hosts.extend(self.config.fallback_hosts)
            for host in hosts:
                if not host:
                    continue
                if connect_wifi(host, self.config.wifi_port):
                    device = get_authorized_device()
                    if device:
                        self.current_mode = "wifi"
                        self.current_info = f"WiFi ({host}:{self.config.wifi_port})"
                        self._consecutive_failures = 0
                        self._wifi_attempted = False
                        return True

        # Fall back to USB
        device = get_authorized_device()
        if device:
            self.current_mode = "usb"
            self.current_info = f"USB ({device})"
            self._consecutive_failures = 0
            return True

        # No device found
        self._consecutive_failures += 1
        self.current_mode = "unknown"
        self.current_info = "未连接"

        if self._consecutive_failures >= 10:
            raise DeviceNotFoundError(
                "连续 10 次未检测到设备。请检查:\n"
                "  - USB 线是否连接好\n"
                "  - 手机 USB 调试是否开启\n"
                "  - WiFi 模式下手机和电脑是否在同一网络"
            )

        return False

    def reset_failures(self):
        self._consecutive_failures = 0

    def setup_wifi(self, port: int = 5555) -> str | None:
        """One-time WiFi setup. Returns device IP or None on failure.

        Prerequisites: USB must be connected and authorized.
        """
        # Check USB connection
        device = get_authorized_device()
        if not device:
            return None

        # Enable TCP/IP on device
        if not enable_tcpip(port):
            return None

        # Allow time for ADB daemon restart
        time.sleep(2)

        # Get device IP
        ip = get_device_ip()
        if not ip:
            return None

        # Test WiFi connection
        if connect_wifi(ip, port):
            self.config.wifi_enabled = True
            self.config.wifi_host = ip
            self.config.wifi_port = port
            self.current_mode = "wifi"
            self.current_info = f"WiFi ({ip}:{port})"
            return ip

        return None
