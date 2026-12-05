import asyncio
import os
import re
import subprocess
import sys
import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()

MAX_EPISODES_PER_RUN = 3
CONCURRENT_TABS = 3

HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"

def ensure_dependencies():
    try:
        import playwright
        import bs4
    except ImportError:
        try:
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "playwright", "beautifulsoup4"], check=True)
        except Exception:
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--break-system-packages", "playwright", "beautifulsoup4"], check=True)
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)

def is_series_page(url: str) -> bool:
    return "/tvshows/" in url.lower() or "/series/" in url.lower()

def format_episode_title(series_title: str, raw_text: str, fallback_num: int) -> str:
    match = re.search(r'(?:الحلقة|حلقة|episode|ep)\s*(\d+)', raw_text, re.IGNORECASE)
    if match:
        ep_num = int(match.group(1))
    else:
        nums = re.findall(r'\d+', raw_text)
        ep_num = int(nums[-1]) if nums else fallback_num
    return f"{series_title} S01 E{ep_num:02d}"

async def new_stealth_page(context):
    page = await context.new_page()
    await page.add_init_script("""
        Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
    """)
    return page

async def get_episodes_from_series(context, series_url: str, series_title: str):
    from bs4 import BeautifulSoup
    episodes = []
    page = await new_stealth_page(context)
    try:
        await page.goto(series_url, wait_until="domcontentloaded", timeout=60000)
        # الانتظار حتى تتجاوز الصفحة فحص الحماية وتظهر روابط الحلقات
        try:
            await page.wait_for_selector("a[href*='/episodes/']", timeout=15000)
        except Exception:
            await page.wait_for_timeout(8000)

        html = await page.content()
        soup = BeautifulSoup(html, "html.parser")
        seen_urls = set()
        raw_list = []
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            text = a.get_text(" ", strip=True)
            if ("/episodes/" in href or "حلقة" in text or "الحلقة" in text) and href.startswith("http"):
                if href != series_url and href not in seen_urls:
                    seen_urls.add(href)
                    raw_list.append({"raw_text": text, "url": href})

        raw_list.reverse()
        for idx, item in enumerate(raw_list, start=1):
            clean_title = format_episode_title(series_title, item["raw_text"], idx)
            episodes.append({"title": clean_title, "url": item["url"]})
    except Exception as e:
        print(f"Error fetching series page {series_url}: {e}")
    finally:
        await page.close()
    return episodes

async def extract_single_episode(semaphore, context, row):
    async with semaphore:
        item_id = row["id"]
        title = (row.get("title") or "بدون عنوان").strip()
        source_url = (row.get("source_url") or "").strip()

        found_urls = []
        page = await new_stealth_page(context)
        try:
            def handle_request(request):
                url = request.url
                if (".m3u8" in url.lower() or ".mp4" in url.lower()) and "google" not in url.lower():
                    if url not in found_urls:
                        found_urls.append(url)

            page.on("request", handle_request)
            await page.goto(source_url, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(5000)

            watch_url = await page.evaluate("""() => {
                const links = Array.from(document.querySelectorAll('a'));
                for (const a of links) {
                    const txt = (a.innerText || '').trim();
                    const href = a.href || '';
                    if (href.includes('?post=') || txt.includes('مشاهدة') || txt.includes('شاهد')) {
                        if (href.startsWith('http') && !href.includes('#')) {
                            return href;
                        }
                    }
                }
                return null;
            }""")

            if watch_url and watch_url != source_url:
                await page.goto(watch_url, wait_until="domcontentloaded", timeout=60000)
                await page.wait_for_timeout(4000)
            else:
                try:
                    btn = page.locator("text=مشاهدة").first
                    if await btn.count() > 0:
                        await btn.click(timeout=3000)
                        await page.wait_for_timeout(4000)
                except Exception:
                    pass

            try:
                await page.mouse.click(640, 360)
                await page.wait_for_timeout(2500)
            except Exception:
                pass

            if not found_urls:
                for frame in page.frames:
                    try:
                        await frame.click("body", timeout=1500)
                    except Exception:
                        pass
                await page.wait_for_timeout(4000)

        except Exception as e:
            print(f"Failed for {title}: {e}")
        finally:
            await page.close()

        extracted = ""
        for u in found_urls:
            if ".m3u8" in u.lower():
                extracted = u
                break
        if not extracted and found_urls:
            extracted = found_urls[0]

        if extracted:
            patch_resp = requests.patch(
                f"{SUPABASE_URL}/rest/v1/vod_items?id=eq.{item_id}",
                headers=HEADERS,
                json={"stream_url": extracted},
                timeout=15
            )
            if patch_resp.status_code in (200, 204):
                print(f"Done: {title} -> {extracted[:50]}...")
                return item_id, extracted
        else:
            print(f"No stream found for: {title}")
        return item_id, ""

async def main_async():
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Missing SUPABASE_URL or SUPABASE_KEY")
        return

    ensure_dependencies()
    from playwright.async_api import async_playwright

    resp = requests.get(f"{SUPABASE_URL}/rest/v1/vod_items?select=*&order=id.asc", headers=HEADERS, timeout=20)
    resp.raise_for_status()
    rows = resp.json()

    existing_map = {(r.get("source_url") or "").strip(): r for r in rows}

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled"
            ]
        )
        context = await browser.new_context(
            user_agent=USER_AGENT,
            viewport={"width": 1280, "height": 720},
            locale="ar-SA"
        )

        for row in rows:
            source_url = (row.get("source_url") or "").strip()
            if source_url and is_series_page(source_url):
                series_title = (row.get("title") or "مسلسل").strip()
                group_title = (row.get("group_title") or series_title).strip()
                logo_url = (row.get("logo_url") or "").strip()

                print(f"Fetching episodes for series: {series_title}")
                episodes = await get_episodes_from_series(context, source_url, series_title)
                print(f"Found {len(episodes)} episodes.")

                added_count = 0
                for ep in episodes:
                    if ep["url"] not in existing_map:
                        new_row = {
                            "title": ep["title"],
                            "group_title": group_title,
                            "logo_url": logo_url,
                            "source_url": ep["url"],
                            "stream_url": ""
                        }
                        ins = requests.post(f"{SUPABASE_URL}/rest/v1/vod_items", headers=HEADERS, json=new_row, timeout=15)
                        if ins.status_code in (200, 201):
                            existing_map[ep["url"]] = new_row
                            added_count += 1
                            if added_count >= MAX_EPISODES_PER_RUN:
                                break

        resp = requests.get(f"{SUPABASE_URL}/rest/v1/vod_items?select=*&order=id.asc", headers=HEADERS, timeout=20)
        rows = resp.json()

        pending_rows = [
            r for r in rows
            if (r.get("source_url") or "").strip()
            and not is_series_page((r.get("source_url") or "").strip())
            and not (r.get("source_url") or "").strip().lower().endswith((".mp4", ".m3u8"))
            and not (r.get("stream_url") or "").strip()
        ]

        print(f"Extracting {len(pending_rows)} pending episodes...")
        semaphore = asyncio.Semaphore(CONCURRENT_TABS)
        tasks = [extract_single_episode(semaphore, context, r) for r in pending_rows]
        if tasks:
            await asyncio.gather(*tasks)

        await browser.close()

    resp = requests.get(f"{SUPABASE_URL}/rest/v1/vod_items?select=*&order=id.asc", headers=HEADERS, timeout=20)
    rows = resp.json()
    m3u_lines = ["#EXTM3U"]

    for row in rows:
        title = (row.get("title") or "بدون عنوان").strip()
        group_title = (row.get("group_title") or "مسلسلات").strip()
        logo_url = (row.get("logo_url") or "").strip()
        source_url = (row.get("source_url") or "").strip()
        stream_url = (row.get("stream_url") or "").strip()

