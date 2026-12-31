import hashlib
import json
import os
import re
import time
from pathlib import Path
import requests
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

FB_GROUP_URL = os.environ["FB_GROUP_URL"].strip()
TG_BOT_TOKEN = os.environ["TG_BOT_TOKEN"].strip()
TG_CHAT_ID = os.environ["TG_CHAT_ID"].strip()

HEADLESS = os.environ.get("HEADLESS", "1").strip().lower() not in ("0", "false", "no")
SEEN_FILE = Path("seen_posts.json")
CANDIDATE_LIMIT = 5
MAX_WORDS = 10
MAX_SEEN = 1000

COOKIE_BUTTON_PATTERNS = [
    r"decline optional cookies",
    r"decline unnecessary cookies",
    r"allow essential and optional cookies",
    r"only allow essential cookies",
    r"отклонить необязательные",
    r"declina",
]

CLOSE_BUTTON_PATTERNS = [
    r"close",
    r"закрыть",
    r"dismiss",
]


def load_seen() -> list[str]:
    if not SEEN_FILE.exists():
        return []
    try:
        data = json.loads(SEEN_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []
    return [str(x) for x in data] if isinstance(data, list) else []


def save_seen(seen: list[str]) -> None:
    SEEN_FILE.write_text(
        json.dumps(seen[-MAX_SEEN:], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def clean_text(raw: str) -> str:
    text = re.sub(r"https?://\S+", "", raw)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def normalize_for_hash(text: str) -> str:
    return re.sub(r"[^\w\s]+", "", text.lower()).strip()


def count_words(text: str) -> int:
    return len(re.findall(r"[A-Za-zА-Яа-яЁё0-9]+", text))


def click_first_matching(page, patterns: list[str], timeout_ms: int = 1500) -> bool:
    for pat in patterns:
        regex = re.compile(pat, re.I)
        for role in ("button", "link"):
            loc = page.get_by_role(role, name=regex)
            try:
                if loc.count() > 0:
                    loc.first.click(timeout=timeout_ms)
                    return True
            except PlaywrightTimeoutError:
                continue
            except Exception:
                continue
    return False


def dismiss_popups(page) -> None:
    click_first_matching(page, COOKIE_BUTTON_PATTERNS)
    page.wait_for_timeout(500)
    click_first_matching(page, CLOSE_BUTTON_PATTERNS)
    page.keyboard.press("Escape")


def extract_article_texts(page, limit: int) -> list[str]:
    articles = page.locator('div[role="article"]')
    count = articles.count()
    posts: list[str] = []
    seen_batch: set[str] = set()

    for i in range(count):
        art = articles.nth(i)
        try:
            # Берём текстовые блоки внутри поста, отсекая короткий UI-шум
            blocks = art.locator('div[dir="auto"]').all_inner_texts()
        except Exception:
            continue

        # Выбираем самый длинный осмысленный блок текста в карточке поста
        candidates = []
        for b in blocks:
            cleaned = clean_text(b)
            if len(cleaned) < 3:
                continue
            low = cleaned.lower()
            if low in {"like", "comment", "share", "нравится", "комментировать", "поделиться"}:
                continue
            candidates.append(cleaned)

        if not candidates:
            continue

        best = max(candidates, key=len)
        norm = normalize_for_hash(best)
        if not norm or norm in seen_batch:
            continue

        seen_batch.add(norm)
        posts.append(best)
        if len(posts) >= limit:
            break

    return posts


def fetch_posts(url: str, limit: int = CANDIDATE_LIMIT) -> list[str]:
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=HEADLESS,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
            ],
        )
        context = browser.new_context(
            locale="en-US",
            viewport={"width": 1366, "height": 900},
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
        )
        context.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
        )

        page = context.new_page()
        page.set_default_timeout(25000)

        try:
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
            dismiss_popups(page)

            # Пробуем дождаться постов и чуть проскроллить
            for _ in range(3):
                if page.locator('div[role="article"]').count() >= limit:
                    break
                page.mouse.wheel(0, 900)
                page.wait_for_timeout(2000)
                dismiss_popups(page)

            posts = extract_article_texts(page, limit=limit)

            # Фолбэк, если FB не навесил role="article"
            if not posts:
                raw_items = page.locator('div[dir="auto"]').all_inner_texts()
                seen_batch: set[str] = set()
                for raw in raw_items:
                    txt = clean_text(raw)
                    norm = normalize_for_hash(txt)
                    if len(txt) < 3 or not norm or norm in seen_batch:
                        continue
                    seen_batch.add(norm)
                    posts.append(txt)
                    if len(posts) >= limit:
                        break

            return posts
        finally:
            context.close()
            browser.close()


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

    posts = fetch_posts(FB_GROUP_URL, limit=CANDIDATE_LIMIT)
    posted = 0

    for text in reversed(posts):
        norm = normalize_for_hash(text)
        post_hash = hashlib.sha256(norm.encode("utf-8")).hexdigest()

        if post_hash in seen_set:
            continue

        seen_set.add(post_hash)
        seen_list.append(post_hash)

        if 0 < count_words(text) <= MAX_WORDS:
            send_telegram(text)
            posted += 1
            time.sleep(0.5)

    save_seen(seen_list)
    print(f"Checked: {len(posts)}, Posted: {posted}")


if __name__ == "__main__":
    main()
