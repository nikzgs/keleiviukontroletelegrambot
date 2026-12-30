import hashlib
import json
import os
import re
from pathlib import Path
from bs4 import BeautifulSoup
import requests

FB_GROUP_URL = os.environ["FB_GROUP_URL"].strip()
TG_BOT_TOKEN = os.environ["TG_BOT_TOKEN"].strip()
TG_CHAT_ID = os.environ["TG_CHAT_ID"].strip()
SEEN_FILE = Path("seen_posts.json")
MAX_WORDS = 10


def load_seen() -> set[str]:
    if not SEEN_FILE.exists():
        return set()
    return set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))


def save_seen(seen: set[str]) -> None:
    SEEN_FILE.write_text(
        json.dumps(list(seen)[-1000:], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def clean_text(raw: str) -> str:
    text = re.sub(r"https?://\S+", "", raw)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def count_words(text: str) -> int:
    words = re.findall(r"[A-Za-zА-Яа-яЁё0-9]+", clean_text(text))
    return len(words)


def fetch_candidate_texts(url: str) -> list[str]:
    # Заглушка источника: публичный FB часто отдаёт редирект/логин/капчу с GitHub IP.
    # При необходимости подмени этот блок на свой источник (прокси/скрапер/фид).
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    resp = requests.get(url, headers=headers, timeout=25)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    items: list[str] = []
    for el in soup.select('div[dir="auto"]'):
        txt = clean_text(el.get_text(" ", strip=True))
        if len(txt) >= 3:
            items.append(txt)
    return items[:30]


def send_telegram(text: str) -> None:
    resp = requests.post(
        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
        data={"chat_id": TG_CHAT_ID, "text": text[:4096]},
        timeout=20,
    )
    resp.raise_for_status()


def main() -> None:
    seen = load_seen()
    candidates = fetch_candidate_texts(FB_GROUP_URL)
    posted = 0

    for raw in candidates:
        post_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
        if post_hash in seen:
            continue

        # Фиксируем просмотренный пост сразу, чтобы не гонять по кругу
        seen.add(post_hash)

        if 0 < count_words(raw) <= MAX_WORDS:
            send_telegram(raw)
            posted += 1

    save_seen(seen)
    print(f"Checked: {len(candidates)}, Posted: {posted}")


if __name__ == "__main__":
    main()
