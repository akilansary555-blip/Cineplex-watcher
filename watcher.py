import os
import sys
import requests
from pathlib import Path
from playwright.sync_api import sync_playwright

MOVIE_URL = "https://starcineplex.com/movies/the-hunger-games-sunrise-on-the-reaping"
STATE_FILE = Path(".notified")

# TODO: replace with a signal you've verified on a real bookable page
REQUIRED_PHRASES = ["pick a showtime"]


def send_telegram(message: str) -> None:
    token = os.environ["TELEGRAM_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    resp = requests.post(
        f"https://api.telegram.org/bot{token}/sendMessage",
        json={"chat_id": chat_id, "text": message},
        timeout=15,
    )
    resp.raise_for_status()


def normalize(text: str) -> str:
    return " ".join((text or "").lower().replace(":", " ").split())


def page_has_phrases(page, url: str) -> bool:
    resp = page.goto(url, timeout=30000, wait_until="networkidle")
    if resp is not None and resp.status >= 400:
        return False  # page not published yet
    content = normalize(page.inner_text("body"))
    if len(content) < 50:
        return False
    return all(p in content for p in REQUIRED_PHRASES)


def main() -> int:
    if STATE_FILE.exists():
        print("Already notified; skipping.")
        return 0

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            context = browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                )
            )
            page = context.new_page()
            live = page_has_phrases(page, MOVIE_URL)
        except Exception as e:
            print(f"Error checking site: {e}", file=sys.stderr)
            return 1
        finally:
            browser.close()

    if live:
        send_telegram(
            "🚨 AVENGERS: DOOMSDAY টিকিট লাইভ হয়েছে!\n"
            f"বুক করুন: {MOVIE_URL}"
        )
        STATE_FILE.write_text("sent")
        print("Notified.")
    else:
        print("এখনও টিকিট আসেনি।")
    return 0


if __name__ == "__main__":
    sys.exit(main())
