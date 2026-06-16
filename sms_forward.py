#!/usr/bin/env python3
"""SMS Forwarder — 手机验证码自动转发到电脑.

Monitors Android notifications via ADB and displays verification codes
as Windows toasts, copies them to clipboard, and logs to terminal.

Usage:
    python sms_forward.py              # Start with config.json
    python sms_forward.py --config my_config.json
"""

import json
import os
import signal
import sys
import time
from pathlib import Path

from adb_utils import (
    AdbNotFoundError,
    DeviceNotFoundError,
    DeviceUnauthorizedError,
    find_adb_binary,
    get_notifications,
    start_server,
)
from connection import ConnectionConfig, ConnectionManager
from notification_parser import (
    NotificationRecord,
    extract_verification_code,
    parse_notifications,
)
from windows_ui import WindowsUI


def load_config(config_path: str) -> dict:
    """Load and validate config.json."""
    path = Path(config_path)
    if not path.exists():
        print(f"配置文件不存在: {config_path}")
        print("请先运行: python setup.py")
        sys.exit(1)

    with open(path, encoding="utf-8") as f:
        return json.load(f)


def build_connection_config(cfg: dict) -> ConnectionConfig:
    """Build ConnectionConfig from config dict."""
    conn = cfg.get("connection", {})
    wifi = conn.get("wifi", {})
    return ConnectionConfig(
        mode=conn.get("mode", "auto"),
        wifi_enabled=wifi.get("enabled", False),
        wifi_host=wifi.get("host", ""),
        wifi_port=wifi.get("port", 5555),
        fallback_hosts=wifi.get("fallback_hosts", []),
    )


def main():
    # Config path from CLI or default
    config_path = "config.json"
    if len(sys.argv) > 1:
        if sys.argv[1] in ("--config", "-c") and len(sys.argv) > 2:
            config_path = sys.argv[2]

    # Change to script directory so config.json resolves
    script_dir = Path(__file__).resolve().parent
    os.chdir(script_dir)
    config_path = str(Path(config_path).resolve())

    cfg = load_config(config_path)

    # Set ADB path from config
    adb_path = cfg.get("adb_path", "")
    if adb_path:
        os.environ["ADB_PATH"] = adb_path

    # Verify ADB
    adb = find_adb_binary(adb_path)
    if not adb:
        print("未找到 adb.exe。请运行: python setup.py")
        sys.exit(1)

    start_server()

    # Init modules
    conn_cfg = build_connection_config(cfg)
    conn_mgr = ConnectionManager(conn_cfg)

    notif_cfg = cfg.get("notifications", {})
    ui = WindowsUI(
        toast_enabled=notif_cfg.get("toast", True),
        clipboard_enabled=notif_cfg.get("clipboard", True),
        console_enabled=notif_cfg.get("console", True),
    )

    filters = cfg.get("filters", {})
    ignored_packages = set(filters.get("ignored_packages", []))
    min_len = filters.get("min_code_length", 4)
    max_len = filters.get("max_code_length", 8)
    skip_order = filters.get("skip_order_tracking", True)

    poll_interval = max(3, cfg.get("poll_interval_seconds", 5))
    adb_timeout = cfg.get("advanced", {}).get("adb_timeout", 20)

    # Print banner
    ui.print_banner(conn_mgr.current_info, poll_interval)
    ui.log_success(f"ADB: {adb}")

    # Main loop
    seen_keys: set[str] = set()
    start_time = time.time()
    code_count = 0
    cycle_count = 0
    running = True
    last_mode = ""

    def handle_shutdown(signum, frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, handle_shutdown)
    signal.signal(signal.SIGTERM, handle_shutdown)

    while running:
        try:
            # Ensure connection
            try:
                if not conn_mgr.ensure_connected():
                    if conn_mgr.current_mode != last_mode:
                        ui.log_warn(f"等待设备连接...")
                        last_mode = conn_mgr.current_mode
                    time.sleep(poll_interval)
                    continue
                if conn_mgr.current_mode != last_mode:
                    ui.log_success(f"已连接: {conn_mgr.current_info}")
                    last_mode = conn_mgr.current_mode
            except DeviceUnauthorizedError as e:
                ui.log_error(str(e))
                time.sleep(5)
                continue
            except DeviceNotFoundError as e:
                ui.log_error(str(e))
                break

            # Get notifications
            try:
                raw = get_notifications(timeout=adb_timeout)
            except DeviceNotFoundError:
                ui.log_warn("无法读取通知，重试中...")
                time.sleep(poll_interval)
                continue

            records = parse_notifications(raw)
            if not records:
                if cycle_count == 1:
                    ui.log_warn("通知列表为空，可能是 ROM 隐藏了通知内容。")
                    ui.log_warn("请在手机「通知设置」中关闭通知内容隐藏。")
            elif cycle_count % 12 == 0:
                ui.log_info(f"监听中 ({conn_mgr.current_info})，已运行 {int(time.time() - start_time)}s")

            for rec in records:
                if rec.key in seen_keys:
                    continue
                seen_keys.add(rec.key)

                code_result = extract_verification_code(
                    rec,
                    ignored_packages=ignored_packages,
                    min_length=min_len,
                    max_length=max_len,
                    skip_order_tracking=skip_order,
                )
                if code_result:
                    app_name = rec.app_name or rec.package_name or "未知"
                    ui.notify(app_name, code_result)
                    code_count += 1

            # Cap seen_keys to prevent unbounded growth
            if len(seen_keys) > 2000:
                seen_keys = set(list(seen_keys)[-1000:])

            cycle_count += 1
            time.sleep(poll_interval)

        except KeyboardInterrupt:
            running = False
            break
        except Exception as e:
            ui.log_error(f"意外错误: {e}")
            conn_mgr.reset_failures()
            time.sleep(poll_interval)

    # Shutdown
    runtime = int(time.time() - start_time)
    ui.print_shutdown({"runtime": runtime, "code_count": code_count})


if __name__ == "__main__":
    main()
