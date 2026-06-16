"""Parse 'adb shell dumpsys notification' output and extract verification codes."""

import re
from dataclasses import dataclass, field


@dataclass
class NotificationRecord:
    """Parsed notification entry."""

    key: str = ""
    package_name: str = ""
    app_name: str = ""
    title: str = ""
    text: str = ""
    sub_text: str = ""
    verify_code: str = ""  # MIUI extra field


@dataclass
class CodeResult:
    """Extracted verification code."""

    code: str
    pattern_name: str
    source_line: str


# ── Regex patterns (ordered by specificity) ──────────────────────────

_PATTERNS: list[tuple[str, str]] = [
    # 1. "验证码：123456" / "验证码:123456"
    (r"(?:验证码|校验码|安全码|認證碼)[：:\s]*(\d{4,8})", "chinese_code_colon"),
    # 2. "验证码是123456" / "验证码为123456"
    (r"(?:验证码|校验码|安全码|認證碼)[是为為]\s*(\d{4,8})", "chinese_code_is"),
    # 3. "123456（验证码）" / "123456(验证码)"
    (r"(\d{4,8})\s*[（(]\s*(?:验证码|校验码|安全码|验证|code)\s*[）)]", "code_in_parens"),
    # 4. "verification code: 123456" / "code: 123456"
    (r"(?:verification\s+code|security\s+code|auth\s+code|code)[：:\s]+(\d{4,8})", "english_code"),
    # 5. "动态验证码：123456" / "短信验证码: 123456" / "登录验证码 123456"
    (r"(?:动态验证码|短信验证码|登录验证码|支付验证码|注册验证码)[：:\s]*(\d{4,8})", "dynamic_code"),
    # 6. Loose fallback: "验证码" nearby digits
    (r"(?:验证码|code)[^\d]{0,20}(\d{4,8})", "fallback"),
]

# Anti-patterns: these should NOT be treated as verification codes
_ANTI_PATTERNS: list[tuple[str, str]] = [
    # Phone numbers (Chinese mobile)
    (r"1[3-9]\d{9}", "phone_number"),
    # Order / tracking numbers (10+ digits)
    (r"(?:订单|快递|运单|物流|包裹|包裹号)[^\d]{0,10}(\d{10,})", "order_tracking"),
    # Amounts (¥ / 元)
    (r"(?:[¥￥]\s*|[0-9]+\s*元\s*)\d+", "amount"),
]


def parse_notifications(raw: str) -> list[NotificationRecord]:
    """Parse dumpsys notification output into NotificationRecord list."""
    if not raw or len(raw) < 100:
        return []

    records: list[NotificationRecord] = []
    current: NotificationRecord | None = None
    in_extras = False

    for line in raw.split("\n"):
        stripped = line.strip()

        # Detect start of a NotificationRecord
        if "NotificationRecord(" in stripped:
            if current and current.key:
                records.append(current)
            current = NotificationRecord()
            in_extras = False
            # Extract key: "... key=0|com.app|0|null|1000 ..."
            key_match = re.search(r"key=(\S+)", stripped)
            if key_match:
                current.key = key_match.group(1)
            pkg_match = re.search(r"pkg=(\S+)", stripped)
            if pkg_match:
                current.package_name = pkg_match.group(1).rstrip(",")
            continue

        if current is None:
            continue

        # Track extras block (dumpsys uses = separator, not :)
        if "android.title=" in stripped:
            current.title = _extract_field(stripped, "android.title")
        elif "android.text=" in stripped:
            current.text = _extract_field(stripped, "android.text")
        elif "android.subText=" in stripped:
            current.sub_text = _extract_field(stripped, "android.subText")
        elif "android.appName=" in stripped:
            current.app_name = _extract_field(stripped, "android.appName")
        elif "verify_code=" in stripped:
            current.verify_code = _extract_field(stripped, "verify_code")

    # Don't forget the last record
    if current and current.key:
        records.append(current)

    return records


def _extract_field(line: str, field_name: str) -> str:
    """Extract actual value from a dumpsys field line.

    Formats handled:
      field=String (actual text)
      field=SpannableString (actual text)
      field=String [length=4]   (redacted)
      field=null
      field=Boolean (true)
    """
    idx = line.find(f"{field_name}=")
    if idx == -1:
        return ""
    raw = line[idx + len(field_name) + 1 :].strip()
    if raw == "null" or not raw:
        return ""
    # Extract content from Type (content) format
    m = re.match(r"\w+\s*\(\s*(.*)\s*\)", raw)
    if m:
        return m.group(1).strip()
    # Fallback: just return what we have
    return raw


def extract_verification_code(
    notif: NotificationRecord,
    ignored_packages: set[str] | None = None,
    min_length: int = 4,
    max_length: int = 8,
    skip_order_tracking: bool = True,
) -> CodeResult | None:
    """Try to extract a verification code from a notification.

    Returns CodeResult on first match, or None.
    """
    if ignored_packages and notif.package_name in ignored_packages:
        return None

    # MIUI verify_code field — highest priority, ROM extracts the code for us
    if notif.verify_code:
        code = notif.verify_code.strip()
        if min_length <= len(code) <= max_length and code.isdigit():
            return CodeResult(
                code=code,
                pattern_name="miui_verify_code",
                source_line=f"verify_code={code}",
            )

    # Combine title and text for searching
    combined = f"{notif.title} {notif.text} {notif.sub_text}"
    if not combined.strip():
        return None

    # Apply each pattern in order
    for pattern, name in _PATTERNS:
        for m in re.finditer(pattern, combined, re.IGNORECASE):
            code = m.group(1)
            if len(code) < min_length or len(code) > max_length:
                continue
            if _is_anti_match(combined, code, skip_order_tracking):
                continue
            return CodeResult(
                code=code,
                pattern_name=name,
                source_line=combined.strip()[:120],
            )

    return None


def _is_anti_match(combined: str, code: str, skip_order: bool) -> bool:
    """Check if the matched code is a false positive."""
    # Skip phone numbers
    if re.match(r"^1[3-9]\d{9}$", code):
        return True

    # Skip codes found inside order/tracking contexts
    if skip_order:
        order_keywords = r"订单|快递|运单|物流|包裹|物流单|取件|配送|发货"
        if re.search(order_keywords, combined):
            # If the combined text has order context AND digits aren't
            # explicitly marked as verification code, skip
            has_verification = re.search(r"验证码|校验码|安全码|code", combined, re.IGNORECASE)
            if not has_verification:
                return True

    return False
