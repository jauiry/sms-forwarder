"""Windows integration: toast notifications, clipboard, terminal output."""

import sys
from datetime import datetime

from notification_parser import CodeResult


class WindowsUI:
    """Handles all output channels: toast, clipboard, console."""

    def __init__(
        self,
        toast_enabled: bool = True,
        clipboard_enabled: bool = True,
        console_enabled: bool = True,
    ):
        self.toast_enabled = toast_enabled
        self.clipboard_enabled = clipboard_enabled
        self.console_enabled = console_enabled

        self._toast_available = False
        self._clipboard_available = False
        self._console: object = None
        self._init_toast()
        self._init_clipboard()
        self._init_console()

    # ── Initialization ──────────────────────────────────────────────

    def _init_toast(self):
        if not self.toast_enabled:
            return
        try:
            from winotify import Notification  # type: ignore

            self._Notification = Notification
            self._toast_available = True
        except ImportError:
            self._log_warn_console("winotify 未安装，Toast 通知不可用。运行: pip install winotify")
        except Exception as e:
            self._log_warn_console(f"Toast 初始化失败: {e}")

    def _init_clipboard(self):
        if not self.clipboard_enabled:
            return
        try:
            import pyperclip  # type: ignore

            pyperclip.copy("")  # test
            self._pyperclip = pyperclip
            self._clipboard_available = True
        except Exception as e:
            self._log_warn_console(f"剪贴板不可用: {e}")

    def _init_console(self):
        if not self.console_enabled:
            return
        try:
            from rich.console import Console
            from rich.panel import Panel
            from rich.table import Table
            from rich.text import Text

            self._Console = Console
            self._Panel = Panel
            self._Table = Table
            self._Text = Text
            self._console = Console(highlight=False)
        except ImportError:
            self._console = None

    def _log_warn_console(self, msg: str):
        try:
            print(f"[WARN] {msg}", file=sys.stderr)
        except Exception:
            pass

    # ── Public API ───────────────────────────────────────────────────

    def print_banner(self, connection_info: str, poll_interval: int):
        """Print the startup banner."""
        if not self.console_enabled:
            return
        if self._console is None:
            print(f"SMS Forwarder -- {connection_info} -- 轮询间隔: {poll_interval}s")
            print("按 Ctrl+C 退出")
            return

        from rich.panel import Panel
        from rich.text import Text

        text = Text()
        text.append("SMS Forwarder v1.0", style="bold cyan")
        text.append(f"\n连接: {connection_info}")
        text.append(f"\n轮询间隔: {poll_interval}s  |  按 ")
        text.append("Ctrl+C", style="bold yellow")
        text.append(" 退出")

        panel = Panel(text, border_style="cyan", padding=(1, 2))
        self._console.print(panel)

    def notify(self, app_name: str, code_result: CodeResult):
        """Deliver a verification code through all enabled channels."""
        code = code_result.code
        source_line = code_result.source_line

        # 1. Toast
        if self._toast_available:
            self._send_toast(app_name, code)

        # 2. Clipboard
        if self._clipboard_available:
            try:
                self._pyperclip.copy(code)
            except Exception:
                pass

        # 3. Console
        if self.console_enabled:
            self._print_terminal(app_name, code_result)

    def log_info(self, msg: str):
        self._log("INFO", msg, "dim")

    def log_warn(self, msg: str):
        self._log("WARN", msg, "yellow")

    def log_error(self, msg: str):
        self._log("ERROR", msg, "red")

    def log_success(self, msg: str):
        self._log("OK", msg, "green")

    # ── Internal ─────────────────────────────────────────────────────

    def _send_toast(self, app_name: str, code: str):
        try:
            toast = self._Notification(
                app_id="SMS Forwarder",
                title=f"验证码: {code}",
                msg=f"来自 {app_name}\n已复制到剪贴板，直接粘贴即可",
                duration="long",
            )
            toast.show()
        except Exception:
            pass

    def _print_terminal(self, app_name: str, code_result: CodeResult):
        now = datetime.now().strftime("%H:%M:%S")
        code = code_result.code

        if self._console is not None:
            from rich.text import Text

            line = Text()
            line.append(f"[{now}]", style="dim")
            line.append("  验证码: ", style="white")
            line.append(code, style="bold green")
            line.append(f"  来源: {app_name}", style="white")
            line.append(f"  ({code_result.pattern_name})", style="dim")
            self._console.print(line)
        else:
            print(f"[{now}]  验证码: {code}  来源: {app_name}  ({code_result.pattern_name})")

    def _log(self, level: str, msg: str, color: str):
        if not self.console_enabled:
            return
        now = datetime.now().strftime("%H:%M:%S")
        if self._console is not None:
            from rich.text import Text

            t = Text()
            t.append(f"[{now}]", style="dim")
            t.append(f" {level}: ", style=f"bold {color}")
            t.append(msg, style="white")
            self._console.print(t)
        else:
            print(f"[{now}] {level}: {msg}")

    def print_shutdown(self, stats: dict):
        """Print shutdown summary."""
        if not self.console_enabled:
            return
        msg = (
            f"已停止。运行时长: {stats.get('runtime', '?')}s, "
            f"捕获验证码: {stats.get('code_count', 0)} 条"
        )
        self.log_info(msg)
