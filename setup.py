#!/usr/bin/env python3
"""SMS Forwarder — 首次配置向导.

Walks the user through:
1. ADB detection / download
2. USB debugging setup
3. WiFi wireless debugging (optional)
4. Notification capture test
5. config.json generation
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

PLATFORM_TOOLS_URL = (
    "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
)
PLATFORM_TOOLS_DIR = Path.home() / "adb-platform-tools"


def print_header(title: str):
    print()
    print("=" * 52)
    print(f"  {title}")
    print("=" * 52)
    print()


def ask_yesno(prompt: str, default: bool = True) -> bool:
    yn = "Y/n" if default else "y/N"
    answer = input(f"{prompt} [{yn}]: ").strip().lower()
    if not answer:
        return default
    return answer in ("y", "yes")


def step1_find_or_download_adb() -> str | None:
    """Find existing ADB or offer to download."""
    print_header("第 1 步: 检查 ADB")

    # Check common locations (including platform-tools subdir from official zip)
    candidates = [
        PLATFORM_TOOLS_DIR / "platform-tools" / "adb.exe",
        PLATFORM_TOOLS_DIR / "adb.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "platform-tools" / "adb.exe",
        Path("C:/") / "platform-tools" / "adb.exe",
    ]

    # Also check PATH
    for path_dir in os.environ.get("PATH", "").split(os.pathsep):
        c = Path(path_dir) / "adb.exe"
        if c.exists():
            print(f"  [OK] 找到 ADB: {c}")
            return str(c)

    for c in candidates:
        if c.exists():
            print(f"  [OK] 找到 ADB: {c}")
            return str(c)

    print("  未找到 ADB。")
    if not ask_yesno("  是否自动下载 Android Platform Tools (~12MB)?"):
        print()
        print("  请手动下载并解压到:")
        print(f"    {PLATFORM_TOOLS_DIR}")
        print("  下载地址: https://developer.android.com/studio/releases/platform-tools")
        return None

    print()
    print(f"  正在下载 Google Platform Tools...")
    print(f"  保存到: {PLATFORM_TOOLS_DIR}")

    try:
        PLATFORM_TOOLS_DIR.mkdir(parents=True, exist_ok=True)

        # Check if adb.exe already exists from a previous install
        adb_exe = PLATFORM_TOOLS_DIR / "platform-tools" / "adb.exe"
        if not adb_exe.exists():
            adb_exe = PLATFORM_TOOLS_DIR / "adb.exe"
        if adb_exe.exists():
            print(f"  [OK] ADB 已存在，跳过下载: {adb_exe}")
            return str(adb_exe)

        # Download with progress
        tmp_path = PLATFORM_TOOLS_DIR / "platform-tools.zip"
        _download_file(PLATFORM_TOOLS_URL, str(tmp_path))

        print("  正在解压...")
        with zipfile.ZipFile(str(tmp_path), "r") as zf:
            # Extract file-by-file to handle existing files gracefully
            for member in zf.infolist():
                target = PLATFORM_TOOLS_DIR / member.filename
                try:
                    if member.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                    else:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with zf.open(member) as src, open(target, "wb") as dst:
                            dst.write(src.read())
                except PermissionError:
                    print(f"  [WARN] 无法写入 {member.filename} (文件可能正在使用)")
                    print(f"  请关闭其他使用 ADB 的程序后重试，或手动解压。")

        tmp_path.unlink(missing_ok=True)

        adb_exe = PLATFORM_TOOLS_DIR / "platform-tools" / "adb.exe"
        if adb_exe.exists():
            print(f"  [OK] ADB 安装成功: {adb_exe}")
            return str(adb_exe)
        else:
            adb_exe = PLATFORM_TOOLS_DIR / "adb.exe"
            if adb_exe.exists():
                print(f"  [OK] ADB 安装成功: {adb_exe}")
                return str(adb_exe)
            print("  [ERROR] 解压后未找到 adb.exe，请手动安装。")
            return None

    except Exception as e:
        print(f"  [ERROR] 下载失败: {e}")
        print("  请手动下载并解压到:", PLATFORM_TOOLS_DIR)
        return None


def _download_file(url: str, dest: str):
    """Download a file with progress indication."""
    def _progress(block_count, block_size, total_size):
        downloaded = block_count * block_size
        if total_size > 0:
            pct = min(100, downloaded * 100 // total_size)
            bar_len = 30
            filled = bar_len * pct // 100
            bar = "█" * filled + "░" * (bar_len - filled)
            print(f"\r  [{bar}] {pct}%", end="", flush=True)

    urllib.request.urlretrieve(url, dest, _progress)
    print()  # newline after progress bar


def step2_usb_setup(adb_path: str) -> bool:
    """Guide user through USB debugging setup."""
    print_header("第 2 步: USB 连接")

    print("  请确保手机已完成以下设置:")
    print()
    print("  1. 进入「设置」→「关于手机」")
    print("  2. 连续点击「版本号」7 次，开启开发者选项")
    print("  3. 进入「设置」→「开发者选项」")
    print("  4. 开启「USB 调试」")
    print("  5. 用 USB 线连接手机到电脑")
    print()
    input("  完成后按 Enter 继续...")

    print()
    print("  正在检测设备...")

    # Start ADB server
    _adb(adb_path, ["start-server"])

    for attempt in range(3):
        result = _adb(adb_path, ["devices"])
        lines = result.stdout.strip().split("\n")[1:]
        authorized = [l for l in lines if l.strip() and "\tdevice" in l]
        unauthorized = [l for l in lines if "unauthorized" in l]

        if authorized:
            print(f"  [OK] 检测到设备: {authorized[0].split()[0]}")
            return True
        elif unauthorized:
            print("  请在手机上点击「允许 USB 调试」对话框...")
            time.sleep(3)
        else:
            if attempt < 2:
                print(f"  未检测到设备，重试 ({attempt + 2}/3)...")
                time.sleep(2)

    print("  [ERROR] 未检测到设备。请检查:")
    print("    - USB 线是否插好（换一根线试试）")
    print("    - USB 调试是否开启")
    print("    - 手机解锁后重试")
    return False


def step3_wifi_setup(adb_path: str) -> tuple[bool, str, int]:
    """Optional WiFi debugging setup."""
    print_header("第 3 步: WiFi 无线连接 (可选)")

    print("  WiFi 模式让你可以拔掉 USB 线，通过局域网接收验证码。")
    print("  注意: 手机重启后需要重新插 USB 开启 WiFi 模式。")
    print()

    if not ask_yesno("  是否启用 WiFi 无线连接?", default=True):
        print("  已跳过 WiFi 设置。以后可以重新运行 setup.py 配置。")
        return False, "", 5555

    print()
    print("  请确保手机和电脑连接到同一 WiFi 网络。")
    input("  确认后按 Enter...")

    port = 5555

    # Enable TCP/IP
    print("  正在开启 WiFi 调试...")
    result = _adb(adb_path, ["tcpip", str(port)])
    if "restarting" not in result.stdout.lower() and result.returncode != 0:
        print("  [WARN] TCP/IP 模式开启可能失败，继续尝试...")

    time.sleep(3)

    # Get device IP
    print("  正在获取手机 IP...")
    ip = None
    for cmd in [
        ["shell", "ip", "route", "show", "default"],
        ["shell", "ip", "-4", "addr", "show", "wlan0"],
        ["shell", "ifconfig", "wlan0"],
    ]:
        result = _adb(adb_path, cmd)
        for line in result.stdout.split("\n"):
            if "src " in line:
                parts = line.strip().split()
                for i, p in enumerate(parts):
                    if p == "src" and i + 1 < len(parts):
                        ip = parts[i + 1]
                        break
            if "inet " in line and "addr:" in line:
                ip = line.split("addr:")[1].split()[0]
                break
            if "inet " in line:
                parts = line.strip().split()
                for i, p in enumerate(parts):
                    if p == "inet" and i + 1 < len(parts):
                        ip = parts[i + 1].split("/")[0]
                        break
        if ip:
            break

    if not ip:
        print("  [WARN] 无法获取手机 IP，WiFi 功能可能无法使用。")
        print("  你可以以后手动编辑 config.json 填入 IP。")
        return False, "", port

    print(f"  手机 IP: {ip}")

    # Connect over WiFi
    print(f"  正在连接 {ip}:{port}...")
    result = _adb(adb_path, ["connect", f"{ip}:{port}"])
    if "connected" in result.stdout.lower():
        print(f"  [OK] WiFi 连接成功！现在可以拔掉 USB 线了。")
        return True, ip, port
    else:
        print(f"  [WARN] WiFi 连接失败，将使用 USB 模式。")
        return False, ip, port


def step4_test_notifications(adb_path: str) -> bool:
    """Test notification capture."""
    print_header("第 4 步: 测试通知捕获")

    print("  正在读取手机通知...")
    try:
        result = _adb(adb_path, ["shell", "dumpsys", "notification", "--noredact"], timeout=30)
        out = (result.stdout or "").strip()
        if result.returncode != 0:
            err = (result.stderr or "")[:200]
            print(f"  [ERROR] ADB 命令失败 (code={result.returncode}): {err}")
            return False
        if not out:
            print("  [WARN] 通知输出为空。")
            print("  可能原因:")
            print("    - 手机 ROM 限制了通知内容的 ADB 读取")
            print("    - 请在「通知设置」中关闭「通知内容隐藏」")
            return False

        # Count NotificationRecords
        count = out.count("NotificationRecord(")
        print(f"  [OK] 成功读取到 {count} 条通知记录。")

        # Check for hidden notification content
        if count > 0 and "android.title" not in out:
            print("  [WARN] 通知中未检测到内容字段。")
            print("  请检查手机「锁屏通知」和「通知管理」设置，")
            print("  确保通知内容可被读取。")
        else:
            print("  通知内容可正常读取。")

        return True
    except Exception as e:
        print(f"  [ERROR] 通知读取失败: {e}")
        return False


def step5_save_config(adb_path: str, wifi_enabled: bool, wifi_host: str, wifi_port: int):
    """Generate and save config.json."""
    print_header("第 5 步: 保存配置")

    config = {
        "adb_path": adb_path,
        "connection": {
            "mode": "auto",
            "wifi": {
                "enabled": wifi_enabled and bool(wifi_host),
                "host": wifi_host,
                "port": wifi_port,
            },
        },
        "poll_interval_seconds": 5,
        "notifications": {
            "toast": True,
            "clipboard": True,
            "console": True,
        },
        "filters": {
            "ignored_packages": [
                "com.android.systemui",
                "com.android.settings",
            ],
            "min_code_length": 4,
            "max_code_length": 8,
            "skip_order_tracking": True,
        },
        "advanced": {
            "adb_timeout": 20,
        },
    }

    config_path = Path(__file__).resolve().parent / "config.json"
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(config, f, ensure_ascii=False, indent=2)

    print(f"  [OK] 配置已保存到: {config_path}")
    print()
    print("  如有需要，可以手动编辑此文件修改设置。")


def _adb(adb_path: str, args: list[str], timeout: int = 15):
    """Run ADB command."""
    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NO_WINDOW
    return subprocess.run(
        [adb_path] + args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=creationflags,
    )


def main():
    print()
    print("╔══════════════════════════════════════════════════╗")
    print("║     SMS Forwarder — 首次配置向导                ║")
    print("║     手机验证码自动转发到电脑                    ║")
    print("╚══════════════════════════════════════════════════╝")

    # Step 1: ADB
    adb_path = step1_find_or_download_adb()
    if not adb_path:
        print("\n配置中断: 未找到 ADB。请安装后重新运行。")
        sys.exit(1)

    # Step 2: USB
    if not step2_usb_setup(adb_path):
        print("\n配置中断: USB 连接失败。请解决后重新运行。")
        sys.exit(1)

    # Step 3: WiFi (optional)
    wifi_ok, wifi_host, wifi_port = step3_wifi_setup(adb_path)

    # Step 4: Test
    step4_test_notifications(adb_path)

    # Step 5: Save
    step5_save_config(adb_path, wifi_ok, wifi_host, wifi_port)

    # Done
    print_header("配置完成！")
    print("  启动转发服务:")
    print("    python sms_forward.py")
    print()
    print("  提示:")
    print("  - 保持终端窗口打开以持续运行")
    print("  - 按 Ctrl+C 停止服务")
    print("  - 重新运行 setup.py 可修改配置")
    print("  - 确保手机通知栏权限中允许读取通知内容")
    print()


if __name__ == "__main__":
    main()
