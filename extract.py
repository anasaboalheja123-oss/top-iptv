import asyncio
import os
import re
import subprocess
import sys
from urllib.parse import urlparse, urljoin
import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()
MAX_EPISODES_PER_RUN = 5
CONCURRENT_TABS = 4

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
    return any(k in u for k in ["/tvshows/", "/series/", "/season/", "playlist?list=", "list=", "/مسلسل", "%d9%85%d8%b3%d9%84%d8%b3%d9%84"])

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

async def fetch_episodes(context, url: str, series_title: str):
    if any(d in url.lower() for d in ["youtube.com", "youtu.be", "dailymotion.com"]) and "list=" in url.lower():
        cmd = ["yt-dlp", "--flat-playlist", "--no-warnings", "--print", "%(title)s|||%(webpage_url)s", url]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        eps = []
        if res.returncode == 0:
            for idx, line in enumerate([l.strip() for l in res.stdout.splitlines() if "|||" in l], 1):
                t, u = line.split("|||", 1)
                num = get_ep_num(t, idx)
                eps.append({"ep_num": num, "title": format_title(series_title, num), "url": u.strip()})
        return eps

    from bs4 import BeautifulSoup
    eps = []
    page = await context.new_page()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(3000)
        soup = BeautifulSoup(await page.content(), "html.parser")
        seen, raw = set(), []
        for a in soup.find_all("a", href=True):
            href = urljoin(url, a["href"].strip())
            txt = re.sub(r'\s+', ' ', a.get_text(" ", strip=True)).strip()
            if not href.startswith("http") or href.rstrip("/") == url.rstrip("/") or href in seen:
                continue
            if any(w in txt for w in ["جميع الحلقات", "أحدث الحلقات", "اخر الحلقات"]):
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

async def extract_stream(sem, context, row):
    async with sem:
        item_id = row["id"]
        title = (row.get("title") or "").strip()
        src = (row.get("source_url") or "").strip()

        res = subprocess.run(["yt-dlp", "--no-warnings", "--no-playlist", "--user-agent", UA, "-f", "best[ext=mp4]/best", "-g", src], capture_output=True, text=True, timeout=30)
        if res.returncode == 0:
            lines = [l.strip() for l in res.stdout.splitlines() if l.strip().startswith("http")]
            if lines:
                requests.patch(f"{SUPABASE_URL}/rest/v1/vod_items?id=eq.{item_id}", headers=HEADERS, json={"stream_url": lines[0]}, timeout=15)
                print(f"Done (yt-dlp): {title}")
                return

        found = []
        page = await context.new_page()
        try:
            def on_req(req):
                u = req.url.lower()
                if (".m3u8" in u or ".mp4" in u) and not any(a in u for a in ["google", "ads", "doubleclick", "facebook"]):
                    if req.url not in found:
                        found.append(req.url)
            page.on("request", on_req)
            await page.goto(src, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(2500)
            w_url = await page.evaluate("""() => {
                for (const a of document.querySelectorAll('a')) {
                    const t = (a.innerText || '').toLowerCase(), h = a.href || '';
                    if (h.startsWith('http') && !h.includes('#') && (t.includes('مشاهدة') || t.includes('شاهد') || h.includes('?post='))) return h;
                }
                return null;
            }""")
            if w_url and w_url != src:
                await page.goto(w_url, wait_until="domcontentloaded", timeout=45000)
                await page.wait_for_timeout(3000)
            await page.mouse.click(640, 360)
            await page.wait_for_timeout(2500)
            if not found:
                for f in page.frames:
                    try:
                        await f.click("body", timeout=1500)
                    except Exception:
                        pass
                await page.wait_for_timeout(4000)
        finally:
            await page.close()

        link = next((u for u in found if ".m3u8" in u.lower()), found[0] if found else "")
        if link:
            requests.patch(f"{SUPABASE_URL}/rest/v1/vod_items?id=eq.{item_id}", headers=HEADERS, json={"stream_url": link}, timeout=15)
            print(f"Done (Browser): {title}")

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
            if not src or (r.get("stream_url") or "").strip():
                continue
            s_title = (r.get("title") or "مسلسل").strip()
            eps = await fetch_episodes(context, src, s_title)
            if eps:
                series_ids.add(r["id"])
                added = 0
                for ep in eps:
                    if ep["url"] not in existing:
                        payload = {"title": ep["title"], "group_title": r.get("group_title") or s_title, "logo_url": r.get("logo_url") or "", "source_url": ep["url"], "stream_url": ""}
                        if requests.post(f"{SUPABASE_URL}/rest/v1/vod_items", headers=HEADERS, json=payload, timeout=15).status_code in (200, 201):
                            existing.add(ep["url"])
                            added += 1
                            if added >= MAX_EPISODES_PER_RUN:
                                break

        rows = requests.get(f"{SUPABASE_URL}/rest/v1/vod_items?select=*&order=id.asc", headers=HEADERS, timeout=20).json()
        pending = [r for r in rows if r["id"] not in series_ids and not is_series_url(r.get("source_url") or "") and (r.get("source_url") or "").strip() and not (r.get("stream_url") or "").strip()]
        if pending:
            sem = asyncio.Semaphore(CONCURRENT_TABS)
            await asyncio.gather(*(extract_stream(sem, context, r) for r in pending))
        await browser.close()

    rows = requests.get(f"{SUPABASE_URL}/rest/v1/vod_items?select=*&order=id.asc", headers=HEADERS, timeout=20).json()
    m3u = ["#EXTM3U"]
    for r in rows:
        src = (r.get("source_url") or "").strip()
        if r["id"] in series_ids or not src or is_series_url(src):
            continue
        link = (r.get("stream_url") or "").strip() or src
        dom = f"{urlparse(src).scheme}://{urlparse(src).netloc}/" if urlparse(src).netloc else ""
        m3u.append(f'#EXTINF:-1 tvg-logo="{r.get("logo_url") or ""}" group-title="{r.get("group_title") or "مسلسلات"}",{r.get("title") or "حلقة"}')
        if dom and "youtube" not in dom and "youtu.be" not in dom:
            m3u.append(f"#EXTVLCOPT:http-referrer={dom}")
        m3u.append(link)

    with open("vod.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(m3u) + "\n")
    print("Sync complete.")

if __name__ == "__main__":
    asyncio.run(main_async())
