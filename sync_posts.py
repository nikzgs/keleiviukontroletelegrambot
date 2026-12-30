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
CANDIDATE_LIMIT = 5
MAX_WORDS = 10
MAX_SEEN = 1000


def load_seen() -> list[str]:
    if not SEEN_FILE.exists():
        return []
    data = json.loads(SEEN_FILE.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return [str(x) for x in data]
    return []


def save_seen(seen: list[str]) -> None:
    trimmed = seen[-MAX_SEEN:]
    SEEN_FILE.write_text(
        json.dumps(trimmed, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def clean_text(raw: str) -> str:
    text = re.sub(r"https?://\S+", "", raw)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def normalize_for_hash(text: str) -> str:
    # Мягкая нормализация, чтобы пробелы/регистр не плодили дубликаты
    return re.sub(r"[^\w\s]+", "", text.lower()).strip()


def count_words(text: str) -> int:
    words = re.findall(r"[A-Za-zА-Яа-яЁё0-9]+", text)
    return len(words)


def fetch_candidate_texts(url: str, limit: int = CANDIDATE_LIMIT) -> list[str]:
    headers = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    resp = requests.get(url, headers=headers, timeout=25)
    resp.raise_for_status()

    soup = BeautifulSoup(resp.text, "html.parser")
    items: list[str] = []
    batch_seen: set[str] = set()

    for el in soup.select('div[dir="auto"]'):
        txt = clean_text(el.get_text(" ", strip=True))
        if len(txt) < 3:
            continue
        norm = normalize_for_hash(txt)
        if not norm or norm in batch_seen:
            continue
        batch_seen.add(norm)
        items.append(txt)
        if len(items) >= limit:
            break

    return items


def send_telegram(text: str) -> None:
    resp = requests.post(
        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
        data={"chat_id": TG_CHAT_ID, "text": text[:4096]},
        timeout=20,
    )
    resp.raise_for_status()


def main() -> None:
    seen_list = load_seen()
    seen_set = set(seen_list)

    candidates = fetch_candidate_texts(FB_GROUP_URL, limit=CANDIDATE_LIMIT)
    posted = 0

    for text in reversed(candidates):
        norm = normalize_for_hash(text)
        post_hash = hashlib.sha256(norm.encode("utf-8")).hexdigest()

        if post_hash in seen_set:
            continue

        seen_set.add(post_hash)
        seen_list.append(post_hash)

        if 0 < count_words(text) <= MAX_WORDS:
            send_telegram(text)
            posted += 1

    save_seen(seen_list)
    print(f"Checked: {len(candidates)}, Posted: {posted}")


if __name__ == "__main__":
    main()
