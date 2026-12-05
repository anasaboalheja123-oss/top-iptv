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


def is_series_url_by_pattern(url: str) -> bool:
    u = url.lower()
    keywords = ["/tvshows/", "/series/", "/season/", "playlist?list=", "/مسلسل", "%d9%85%d8%b3%d9%84%d8%b3%d9%84"]
    return any(k in u for k in keywords)


def extract_episode_number(text: str, fallback: int) -> int:
    match = re.search(r'(?:الحلقة|حلقة|episode|ep|e)\s*[-:_]?\s*(\d+)', text, re.IGNORECASE)
    if match:
        return int(match.group(1))
    nums = re.findall(r'\d+', text)
    return int(nums[-1]) if nums else fallback


def format_episode_title(series_title: str, ep_num: int) -> str:
    season_match = re.search(r'(S\d{1,2})', series_title, re.IGNORECASE)
    if season_match:
        season_tag = season_match.group(1).upper()
        base_name = re.sub(r'\s*S\d{1,2}\s*', '', series_title, flags=re.IGNORECASE).strip()
    else:
        season_tag = "S01"
        base_name = series_title.strip()

    ep_str = f"E{ep_num:03d}" if ep_num >= 100 else f"E{ep_num:02d}"
    return f"{base_name} {season_tag} {ep_str}"


def get_ytdlp_playlist(series_url: str, series_title: str):
    episodes = []
    try:
        cmd = [
            "yt-dlp", "--flat-playlist", "--no-warnings",
            "--print", "%(title)s|||%(webpage_url)s",
            series_url
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        if res.returncode == 0:
            lines = [l.strip() for l in res.stdout.splitlines() if "|||" in l]
            for idx, line in enumerate(lines, start=1):
                raw_title, ep_url = line.split("|||", 1)
                ep_num = extract_episode_number(raw_title, idx)
                episodes.append({
                    "ep_num": ep_num,
                    "title": format_episode_title(series_title, ep_num),
                    "url": ep_url.strip()
                })
    except Exception as e:
        print(f"yt-dlp playlist error: {e}")
    return episodes


async def detect_and_fetch_episodes(context, page_url: str, series_title: str):
    if any(d in page_url.lower() for d in ["youtube.com", "youtu.be", "dailymotion.com"]) and "list=" in page_url.lower():
        eps = get_ytdlp_playlist(page_url, series_title)
        if eps:
            return eps

    from bs4 import BeautifulSoup
    episodes = []
    page = await context.new_page()
    try:
        await page.goto(page_url, wait_until="domcontentloaded", timeout=45000)
        await page.wait_for_timeout(3000)
        html = await page.content()

        soup = BeautifulSoup(html, "html.parser")
        seen_urls = set()
        raw_items = []
        ignore_words = ["جميع الحلقات", "أحدث الحلقات", "اخر الحلقات", "حلقات اليوم", "المزيد"]

        for a in soup.find_all("a", href=True):
            href = urljoin(page_url, a["href"].strip())
            text = re.sub(r'\s+', ' ', a.get_text(" ", strip=True)).strip()

            if not href.startswith("http") or href.rstrip("/") == page_url.rstrip("/"):
                continue
            if any(w in text for w in ignore_words):
                continue

            is_ep_link = (
                "/episodes/" in href.lower()
                or "/episode/" in href.lower()
                or "%d8%ad%d9%84%d9%82%d8%a9" in href.lower()
                or bool(re.search(r'(?:الحلقة|حلقة|episode)\s*\d+', text, re.IGNORECASE))
            )

            if is_ep_link and href not in seen_urls:
                seen_urls.add(href)
                raw_items.append({"text": text, "url": href})

        if is_series_url_by_pattern(page_url) or len(raw_items) >= 3:
            for idx, item in enumerate(raw_items, start=1):
                ep_num = extract_episode_number(item["text"] + " " + item["url"], idx)
                episodes.append({
                    "ep_num": ep_num,
                    "title": format_episode_title(series_title, ep_num),
                    "url": item["url"]
                })
            episodes.sort(key=lambda x: x["ep_num"])

    except Exception as e:
        print(f"Error scanning page {page_url}: {e}")
    finally:
        await page.close()

    return episodes


def is_valid_video_url(url: str) -> bool:
    u = url.lower()
    ad_domains = ["google", "doubleclick", "facebook", "analytics", "adsystem", "ads", "popads", "exoclick"]
    if any(ad in u for ad in ad_domains):
        return False
    return any(ext in u for ext in [".m3u8", ".mp4", "master.txt", "/manifest"])


async def extract_single_episode(semaphore, context, row):
    async with semaphore:
        item_id = row["id"]
        title = (row.get("title") or "بدون عنوان").strip()
        source_url = (row.get("source_url") or "").strip()

        try:
            cmd = [
                "yt-dlp", "--no-warnings", "--no-playlist",
                "--user-agent", USER_AGENT,
                "-f", "best[ext=mp4]/best", "-g", source_url
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                lines = [line.strip() for line in result.stdout.splitlines() if line.strip().startswith("http")]
                if lines:
                    extracted = lines[0]
                    requests.patch(
                        f"{SUPABASE_URL}/rest/v1/vod_items?id=eq.{item_id}",
                        headers=HEADERS,
                        json={"stream_url": extracted},
                        timeout=15
                    )
                    print(f"Done (yt-dlp): {title}")
                    return item_id, extracted
        except Exception:
            pass

        found_urls = []
        page = await context.new_page()
        try:
            def handle_request(request):
                if is_valid_video_url(request.url) and request.url not in found_urls:
                    found_urls.append(request.url)

            page.on("request", handle_request)
            await page.goto(source_url, wait_until="domcontentloaded", timeout=45000)
            await page.wait_for_timeout(2500)

            watch_url = await page.evaluate("""() => {
                const keywords = ['مشاهدة', 'شاهد', 'سيرفر', 'watch', '?post='];
                const links = Array.from(document.querySelectorAll('a'));
                for (const a of links) {
                    const txt = (a.innerText || '').trim().toLowerCase();
                    const href = (a.href || '').trim();
                    if (!href.startsWith('http') || href.includes('#')) continue;
                    for (const kw of keywords) {
                        if (txt.includes(kw) || href.toLowerCase().includes(kw)) {
                            return href;
                        }
                    }
                }
                return null;
            }""")

            if watch_url and watch_url.rstrip("/") != source_url.rstrip("/"):
                await page.goto(watch_url, wait_until="domcontentloaded", timeout=45000)
                await page.wait_for_timeout(3000)
            else:
                for kw in ["مشاهدة", "شاهد", "Watch"]:
                    try:
                        btn = page.locator(f"text={kw}").first
                        if await btn.count() > 0:
                            await btn.click(timeout=2000)
                            await page.wait_for_timeout(3000)
                            break
                    except Exception:
                        pass

            try:
                await page.mouse.click(640, 360)
                await page.wait_for_timeout(2000)
            except Exception:
                pass

            if not found_urls:
                for frame in page.frames:
                    try:
                        await frame.click("body", timeout=1500)
                    except Exception:
                        pass
                await page.wait_for_timeout(4500)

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
                print(f"Done (Browser): {title}")
                return item_id, extracted
        else:
            print(f"No stream found for: {title}")
        return item_id, ""


async def main_async():
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Missing SUPABASE_URL or SUPABASE_KEY")
        return

    ensure_dependencies()
