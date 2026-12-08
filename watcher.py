import os
import sys
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

# ---------------------------------------------------------------- config ---
DEFAULT_MOVIE_URL = "https://starcineplex.com/movies/avengers-doomsday"
MOVIE_URL = os.environ.get("MOVIE_URL") or DEFAULT_MOVIE_URL
MOVIE_SLUG = MOVIE_URL.rstrip("/").split("/")[-1]
TITLE_PHRASE = os.environ.get("TITLE_PHRASE") or MOVIE_SLUG.replace("-", " ")

# Any ONE of these (plus the title) means booking is open.
# Verify against a real bookable page and adjust if needed.
BOOKING_SIGNALS = ["pick a showtime"]

TEST_MODE = os.environ.get("TEST_MODE") == "1"  # send [TEST] alert, keep no state
STATE_FILE = Path(".notified")
DEBUG_DIR = Path("debug")

ATTEMPTS = 3
NAV_TIMEOUT_MS = 45_000
SETTLE_MS = 5_000
BLOCKED_STATUSES = {403, 429, 503}
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)


# -------------------------------------------------------------- helpers ----
def normalize(text: str) -> str:
    return " ".join((text or "").lower().replace(":", " ").split())


def send_telegram(message: str) -> None:
    token = os.environ["TELEGRAM_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    resp = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": message},
        timeout=15,
    )
    resp.raise_for_status()


def load_page(page):
    """Load the movie page, retrying on timeouts. Raises if it never loads."""
    last_error = None
    for attempt in range(1, ATTEMPTS + 1):
        try:
            resp = page.goto(
                MOVIE_URL, timeout=NAV_TIMEOUT_MS, wait_until="domcontentloaded"
            )
            page.wait_for_timeout(SETTLE_MS)  # let JS render
            return resp
        except Exception as e:  # timeout, DNS, connection reset, ...
            last_error = e
            print(f"Attempt {attempt}/{ATTEMPTS} failed: {e}", file=sys.stderr)
            page.wait_for_timeout(5_000)
    raise RuntimeError(f"Could not load {MOVIE_URL}: {last_error}")


def save_debug(page, text: str) -> None:
    """Keep what the script saw, so detection can be checked afterwards."""
    DEBUG_DIR.mkdir(exist_ok=True)
    (DEBUG_DIR / "page_text.txt").write_text(text, encoding="utf-8")
    try:
        page.screenshot(path=str(DEBUG_DIR / "page.png"))
    except Exception:
        pass


def is_live(page) -> bool:
    resp = load_page(page)
    status = resp.status if resp is not None else None
    print(f"HTTP status: {status} | final URL: {page.url}")

    if status in BLOCKED_STATUSES:
        raise RuntimeError(f"Blocked or unavailable (HTTP {status}).")
    if status in (404, 410):
        print("Movie page does not exist yet.")
        return False
    if status is not None and status >= 400:
        raise RuntimeError(f"Unexpected HTTP status {status}.")

    # Many sites redirect unknown movies to the home page.
    if MOVIE_SLUG not in page.url:
        print("Redirected away from the movie page; not published yet.")
        return False

    text = normalize(page.inner_text("body"))
    save_debug(page, text)
    if len(text) < 50:
        raise RuntimeError("Page body is empty or blocked.")

    has_title = normalize(TITLE_PHRASE) in text
    has_signal = any(normalize(s) in text for s in BOOKING_SIGNALS)
    print(f"Title found: {has_title} | booking signal found: {has_signal}")
    return has_title and has_signal


# ----------------------------------------------------------------- main ----
def main() -> int:
    missing = [k for k in ("TELEGRAM_TOKEN", "TELEGRAM_CHAT_ID") if not os.environ.get(k)]
    if missing:
        print(f"Missing environment variables: {', '.join(missing)}", file=sys.stderr)
        return 1

    if STATE_FILE.exists() and not TEST_MODE:
        print("Already notified; skipping.")
        return 0

    print(f"Checking {MOVIE_URL}" + (" [TEST MODE]" if TEST_MODE else ""))

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                context = browser.new_context(user_agent=USER_AGENT)
                page = context.new_page()
                live = is_live(page)
            finally:
                browser.close()
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1  # run shows red, so a blind check is never reported as "no tickets"

    if not live:
        print("এখনও টিকিট আসেনি।")
        return 0

    prefix = "[TEST] " if TEST_MODE else ""
    try:
        send_telegram(
            f"{prefix}🚨 AVENGERS: DOOMSDAY টিকিট লাইভ হয়েছে!\n"
            f"বুক করুন: {MOVIE_URL}"
        )
    except Exception as e:
        print(f"ERROR: Telegram send failed: {e}", file=sys.stderr)
        return 1  # state not saved, so the next run tries again

    if not TEST_MODE:
        STATE_FILE.write_text("sent", encoding="utf-8")
    print("Notified.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
