import os
import sys
import requests
from playwright.sync_api import sync_playwright

URLS = [
    "https://starcineplex.com/movies/avengers-doomsday",
    "https://starcineplex.com/movies?status=now-showing",
    "https://ticket.cineplexbd.com/home",
]
REQUIRED_PHRASES = [
    "pick a showtime",
    "avengers doomsday",
]


def send_telegram(message):
    token = os.environ["TELEGRAM_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    requests.post(url, json={"chat_id": chat_id, "text": message})


def check_site():
    blocked_count = 0

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--disable-dev-shm-usage",
            ],
        )
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1366, "height": 768},
            locale="en-US",
            timezone_id="Asia/Dhaka",
            extra_http_headers={
                "Accept-Language": "en-US,en;q=0.9",
                "Upgrade-Insecure-Requests": "1",
            },
        )
        # Hide the webdriver flag from firewall checks
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )

        page = context.new_page()

        for url in URLS:
            try:
                print(f"Checking {url}")
                response = page.goto(url, timeout=45000, wait_until="domcontentloaded")
                page.wait_for_timeout(4000)  # Give JS/challenges time to settle

                status = response.status if response else 0
                print(f"HTTP status: {status} | final URL: {page.url}")

                if status == 403:
                    blocked_count += 1
                    continue

                raw_text = (page.inner_text("body") or "").lower().replace(":", " ")
                content = " ".join(raw_text.split())

                if all(phrase in content for phrase in REQUIRED_PHRASES):
                    send_telegram(
                        "🚨 AVENGERS: DOOMSDAY টিকিট লাইভ হয়েছে!\n"
                        f"বুক করুন: {url}"
                    )
                    browser.close()
                    return
            except Exception as e:
                print(f"Error checking {url}: {e}")

        browser.close()

    if blocked_count == len(URLS):
        print("ERROR: All URLs returned HTTP 403.")
        sys.exit(1)

    print("এখনও টিকিট আসেনি।")


if __name__ == "__main__":
    check_site()
