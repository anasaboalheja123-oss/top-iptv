import asyncio
import os
import re
import subprocess
import sys
from urllib.parse import urljoin, quote
import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()
BRIDGE_URL = "https://top-iptv-bridge.anasaboalheja123.workers.dev"

MAX_EPISODES_PER_RUN = 500

HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"

def ensure_deps():
    try:
        import playwright
        import bs4
    except ImportError:
        try:
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "playwright", "beautifulsoup4"], check=True)
        except Exception:
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--break-system-packages", "playwright", "beautifulsoup4"], check=True)
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)

def is_series_url(url: str) -> bool:
    u = url.lower()
    if any(ep in u for ep in ["episode", "الحلقة", "%d8%ad%d9%84%d9%82%d8%a9"]):
        return False
    return any(k in u for k in ["archive.org/details/", "/tvshows/", "/series/", "/season/", "/مسلسل", "%d9%85%d8%b3%d9%84%d8%b3%d9%84"])

def get_ep_num(text: str, fallback: int) -> int:
    m = re.search(r'(?:الحلقة|حلقة|episode|ep|e)\s*[-:_]?\s*(\d+)', text, re.IGNORECASE)
    if m:
        return int(m.group(1))
    nums = re.findall(r'\d+', text)
    return int(nums[-1]) if nums else fallback

def format_title(series_title: str, ep_num: int) -> str:
    sm = re.search(r'(S\d{1,2})', series_title, re.IGNORECASE)
    season = sm.group(1).upper() if sm else "S01"
    base = re.sub(r'\s*S\d{1,2}\s*', '', series_title, flags=re.IGNORECASE).strip()
    ep_str = f"E{ep_num:03d}" if ep_num >= 100 else f"E{ep_num:02d}"
    return f"{base} {season} {ep_str}"

def build_stream_link(source_url: str) -> str:
    if source_url.lower().endswith((".mp4", ".m3u8")) or "archive.org/download/" in source_url.lower():
        return source_url
    return f"{BRIDGE_URL}/?url={quote(source_url, safe='')}"

def fetch_archive_org(url: str, series_title: str):
    eps = list()
    try:
        item_id = url.rstrip("/").split("/details/")[-1].split("/")[0].split("?")[0]
        res = requests.get(f"https://archive.org{item_id}", timeout=20).json()
        files = res.get("files", list())
        vids = sorted([
            f["name"] for f in files
            if f.get("name", "").lower().endswith((".mp4", ".mkv", ".avi"))
            and "thumb" not in f.get("name", "").lower()
        ])
        for idx, fname in enumerate(vids, 1):
            num = get_ep_num(fname, idx)
            link = f"https://archive.org{item_id}/{quote(fname)}"
            eps.append({"ep_num": num, "title": format_title(series_title, num), "url": link})
        eps.sort(key=lambda x: x["ep_num"])
    except Exception as e:
        print(f"Archive error: {e}")
    return eps

async def fetch_episodes(context, url: str, series_title: str):
    if "archive.org/details/" in url.lower():
        return fetch_archive_org(url, series_title)
    from bs4 import BeautifulSoup
    eps = list()
    page = await context.new_page()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(3000)
        soup = BeautifulSoup(await page.content(), "html.parser")
        seen = set()
        raw = list()
        for a in soup.find_all("a", href=True):
            href = urljoin(url, a["href"].strip())
            txt = re.sub(r'\s+', ' ', a.get_text(" ", strip=True)).strip()
            if not href.startswith("http") or href.rstrip("/") == url.rstrip("/") or href in seen:
                continue
            if any(k in href.lower() for k in ["/episodes/", "/episode/", "%d8%ad%d9%84%d9%82%d8%a9"]) or re.search(r'(?:الحلقة|حلقة|episode)\s*\d+', txt, re.I):
                seen.add(href)
                raw.append({"txt": txt, "url": href})
        if is_series_url(url) or len(raw) >= 3:
            for idx, item in enumerate(raw, 1):
                num = get_ep_num(item["txt"] + " " + item["url"], idx)
                eps.append({"ep_num": num, "title": format_title(series_title, num), "url": item["url"]})
            eps.sort(key=lambda x: x["ep_num"])
    finally:
        await page.close()
    return eps

async def main_async():
    if not SUPABASE_URL or not SUPABASE_KEY:
        return
    ensure_deps()
    from playwright.async_api import async_playwright

    rows = requests.get(f"{SUPABASE_URL}/rest/v1/vod_items?select=*&order=id.asc", headers=HEADERS, timeout=20).json()
    existing = {(r.get("source_url") or "").strip() for r in rows}
    series_ids = set()

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        context = await browser.new_context(user_agent=UA)

        for r in rows:
            src = (r.get("source_url") or "").strip()
            if not src:
                continue
            s_title = (r.get("title") or "مسلسل").strip()
            eps = await fetch_episodes(context, src, s_title)
            if eps:
                series_ids.add(r["id"])
                added = 0
                for ep in eps:
                    if ep["url"] not in existing:
                        stream = build_stream_link(ep["url"])
                        payload = {
                            "title": ep["title"],
                            "group_title": r.get("group_title") or s_title,
                            "logo_url": r.get("logo_url") or "",
                            "source_url": ep["url"],
                            "stream_url": stream
                        }
                        if requests.post(f"{SUPABASE_URL}/rest/v1/vod_items", headers=HEADERS, json=payload, timeout=15).status_code in (200, 201):
                            existing.add(ep["url"])
                            added += 1
                            if added >= MAX_EPISODES_PER_RUN:
                                break
        await browser.close()

    rows = requests.get(f"{SUPABASE_URL}/rest/v1/vod_items?select=*&order=id.asc", headers=HEADERS, timeout=20).json()
    m3u = ["#EXTM3U"]
    for r in rows:
        src = (r.get("source_url") or "").strip()
        if r["id"] in series_ids or not src:
            continue
        link = (r.get("stream_url") or "").strip() or build_stream_link(src)
        if not (r.get("stream_url") or "").strip():
            requests.patch(f"{SUPABASE_URL}/rest/v1/vod_items?id=eq.{r['id']}", headers=HEADERS, json={"stream_url": link}, timeout=15)
        m3u.append(f'#EXTINF:-1 tvg-logo="{r.get("logo_url") or ""}" group-title="{r.get("group_title") or "مسلسلات"}",{r.get("title") or "حلقة"}')
        m3u.append(link)

    with open("vod.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(m3u) + "\n")
    print("Sync complete.")

if __name__ == "__main__":
    asyncio.run(main_async())
