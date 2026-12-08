import os
import requests
from playwright.sync_api import sync_playwright

URLS = [
    "https://ticket.cineplexbd.com/home",
    "https://starcineplex.com/"
]
KEYWORD = "doomsday"

def send_telegram(message):
    token = os.environ["TELEGRAM_TOKEN"]
    chat_id = os.environ["TELEGRAM_CHAT_ID"]
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    requests.post(url, json={"chat_id": chat_id, "text": message})

def check_site():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        )
        page = context.new_page()
        
        for url in URLS:
            try:
                page.goto(url, timeout=30000, wait_until="networkidle")
                content = page.inner_text("body").lower()
                if KEYWORD in content:
                    send_telegram(f"🚨 AVENGERS: DOOMSDAY টিকিট লাইভ হয়েছে!\nবুক করুন: {url}")
                    browser.close()
                    return
            except Exception as e:
                print(f"Error checking {url}: {e}")
                
        browser.close()
        print("এখনও টিকিট আসেনি।")

if __name__ == "__main__":
    check_site()
