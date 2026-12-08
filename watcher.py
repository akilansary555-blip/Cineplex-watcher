import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
from playwright.sync_api import sync_playwright

# ---------------------------------------------------------------- config ---
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_MOVIE_URL = "https://starcineplex.com/movies/avengers-doomsday"
MOVIE_URL = (os.environ.get("MOVIE_URL") or DEFAULT_MOVIE_URL).strip()

parsed_url = urlparse(MOVIE_URL)
MOVIE_SLUG = parsed_url.path.strip("/").split("/")[-1].lower()
TITLE_PHRASE = (
    os.environ.get("TITLE_PHRASE") or MOVIE_SLUG.replace("-", " ")
).strip()
DISPLAY_TITLE = TITLE_PHRASE.upper()

# Phrases indicating active ticketing or showtime selection.
BOOKING_SIGNALS = [
    "pick a showtime",
    "select showtime",
    "buy tickets",
    "get tickets",
    "book now",
    "showtimes",
]

# Matches "10:30 am", "10 30 am", or "2:15pm" with word boundaries.
SHOWTIME_PATTERN = re.compile(
    r"\b(?:1[0-2]|0?[1-9])[:\s][0-5][0-9]\s*(?:am|pm)\b"
)

TEST_MODE = os.environ.get("TEST_MODE") == "1"
STATE_FILE = BASE_DIR / ".notified"
DEBUG_DIR = BASE_DIR / "debug"

ATTEMPTS = 3
NAV_TIMEOUT_MS = 45_000
SETTLE_MS = 5_000
BLOCKED_STATUSES = {403, 429, 503}
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


# -------------------------------------------------------------- helpers ----
def normalize_text(text: str, *, strip_colons: bool = False) -> str:
    cleaned = (text or "").lower()
    if strip_colons:
        cleaned = cleaned.replace(":", " ")
    return " ".join(cleaned.split())


def path_matches_slug(url: str, slug: str) -> bool:
    if not slug:
        return False
    segments = [seg.lower() for seg in urlparse(url).path.split("/") if seg]
    return bool(segments) and segments[-1] == slug


def has_booking_signal(raw_text: str) -> tuple[bool, list[str]]:
    """Return (matched, reasons) using normalized text and showtime patterns."""
    plain = normalize_text(raw_text, strip_colons=False)
    colonless = normalize_text(raw_text, strip_colons=True)
    reasons: list[str] = []

    for phrase in BOOKING_SIGNALS:
        if normalize_text(phrase, strip_colons=True) in colonless:
            reasons.append(f"phrase:{phrase}")

    showtimes = SHOWTIME_PATTERN.findall(plain)
    if showtimes:
        reasons.append(f"showtimes:{', '.join(showtimes[:5])}")

    return bool(reasons), reasons


def send_telegram(message: str) -> None:
    token = os.environ["TELEGRAM_TOKEN"].strip()
    chat_id = os.environ["TELEGRAM_CHAT_ID"].strip()
    resp = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": message},
        timeout=15,
    )
    resp.raise_for_status()
    payload = resp.json()
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram API error: {payload.get('description', payload)}")


def load_page(page):
    """Load target URL with retries on transient navigation or network errors."""
    last_error = None
    for attempt in range(1, ATTEMPTS + 1):
        try:
            resp = page.goto(
                MOVIE_URL, timeout=NAV_TIMEOUT_MS, wait_until="domcontentloaded"
            )
            try:
                page.wait_for_load_state("networkidle", timeout=10_000)
            except Exception:
                pass
            page.wait_for_timeout(SETTLE_MS)
            return resp
        except Exception as exc:
            last_error = exc
            print(f"Attempt {attempt}/{ATTEMPTS} failed: {exc}", file=sys.stderr)
            if attempt < ATTEMPTS:
                time.sleep(2 * attempt)
    raise RuntimeError(f"Could not load {MOVIE_URL}: {last_error}")


def save_debug(page, text: str) -> None:
    """Save page text, HTML snapshot, and screenshot for post-run inspection."""
    DEBUG_DIR.mkdir(exist_ok=True)
    (DEBUG_DIR / "page_text.txt").write_text(text or "", encoding="utf-8")
    try:
        (DEBUG_DIR / "page.html").write_text(page.content(), encoding="utf-8")
    except Exception:
        pass
    try:
        page.screenshot(path=str(DEBUG_DIR / "page.png"), full_page=True)
    except Exception:
        pass


def safe_body_text(page) -> str:
    try:
        return page.inner_text("body")
    except Exception:
        return ""


def is_live(page) -> bool:
    resp = load_page(page)
    status = resp.status if resp is not None else None
    print(f"HTTP status: {status} | final URL: {page.url}")

    raw_text = safe_body_text(page)

    if status in BLOCKED_STATUSES:
        save_debug(page, raw_text)
        raise RuntimeError(f"Blocked or unavailable (HTTP {status}).")
    if status in (404, 410):
        save_debug(page, raw_text)
        print("Movie page does not exist yet.")
        return False
    if status is not None and status >= 400:
        save_debug(page, raw_text)
        raise RuntimeError(f"Unexpected HTTP status {status}.")

    if not path_matches_slug(page.url, MOVIE_SLUG):
        save_debug(page, raw_text)
        print("Redirected away from the movie page; not published yet.")
        return False

    save_debug(page, raw_text)
    normalized = normalize_text(raw_text, strip_colons=True)
    if len(normalized) < 50:
        raise RuntimeError("Page body is empty or blocked.")

    has_title = normalize_text(TITLE_PHRASE, strip_colons=True) in normalized
    has_signal, reasons = has_booking_signal(raw_text)
    print(
        f"Title found: {has_title} | booking signal found: {has_signal}"
        + (f" ({', '.join(reasons)})" if reasons else "")
    )
    return has_title and has_signal


def run_check() -> bool:
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        try:
            context = browser.new_context(
                user_agent=USER_AGENT,
                locale="en-US",
                timezone_id="Asia/Dhaka",
                viewport={"width": 1366, "height": 768},
                extra_http_headers={
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                    "Upgrade-Insecure-Requests": "1",
                },
            )
            try:
                context.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
                )
                page = context.new_page()
                page.set_default_timeout(NAV_TIMEOUT_MS)
                return is_live(page)
            finally:
                context.close()
        finally:
            browser.close()


# ----------------------------------------------------------------- main ----
def main() -> int:
    missing = [
        k for k in ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID") if not (os.environ.get(k) or "").strip()
    ]
    if missing:
        print(f"Missing environment variables: {', '.join(missing)}", file=sys.stderr)
        return 1

    if STATE_FILE.exists() and not TEST_MODE:
        print("Already notified; skipping.")
        return 0

    print(f"Checking {MOVIE_URL}" + (" [TEST MODE]" if TEST_MODE else ""))

    try:
        live = run_check()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if not live:
        print("এখনও টিকিট আসেনি।")
        return 0

    prefix = "[TEST] " if TEST_MODE else ""
    try:
        send_telegram(
            f"{prefix}🚨 {DISPLAY_TITLE} টিকিট লাইভ হয়েছে!\n"
            f"বুক করুন: {MOVIE_URL}"
        )
    except Exception as exc:
        print(f"ERROR: Telegram send failed: {exc}", file=sys.stderr)
        return 1

    if not TEST_MODE:
        STATE_FILE.write_text("sent", encoding="utf-8")
    print("Notified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
