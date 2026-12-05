import os
import re
import subprocess
import sys
import requests
from bs4 import BeautifulSoup

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()

# الحد الأقصى لعدد الحلقات الجديدة التي يتم سحبها في كل تشغيل (لتجنب انتهاء وقت السيرفر)
MAX_EPISODES_PER_RUN = 25

HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}

WEB_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}

def ensure_dependencies():
    try:
        import playwright
        import bs4
    except ImportError:
        print("Installing required libraries...")
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "playwright", "beautifulsoup4"], check=True)
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)

def is_series_page(url: str) -> bool:
    return "/tvshows/" in url.lower() or "/series/" in url.lower()

def get_episodes_from_series(series_url: str):
    """استخراج قائمة الحلقات من صفحة المسلسل الرئيسية"""
    episodes = []
    try:
        resp = requests.get(series_url, headers=WEB_HEADERS, timeout=25)
        soup = BeautifulSoup(resp.text, "html.parser")
        
        seen_urls = set()
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            text = a.get_text(" ", strip=True)
            # البحث عن روابط الحلقات داخل صفحة المسلسل
            if ("/episodes/" in href or "حلقة" in text or "الحلقة" in text) and href.startswith("http"):
                if href != series_url and href not in seen_urls:
                    seen_urls.add(href)
                    # تنظيف عنوان الحلقة
                    clean_title = re.sub(r'\s+', ' ', text).strip()
                    if not clean_title:
                        clean_title = href.split("/")[-2]
                    episodes.append({"title": clean_title, "url": href})
        
        # عكس الترتيب لتبدأ من الحلقة 1 صعوداً (لأن المواقع تعرض الأحدث أولاً)
        episodes.reverse()
    except Exception as e:
        print(f"Error fetching series page {series_url}: {e}")
    return episodes

def extract_with_browser(source_url: str) -> str:
    ensure_dependencies()
    from playwright.sync_api import sync_playwright

    found_urls = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"]
            )
            context = browser.new_context(user_agent=WEB_HEADERS["User-Agent"])
            page = context.new_page()

            def handle_request(request):
                url = request.url
                if (".m3u8" in url.lower() or ".mp4" in url.lower()) and "google" not in url.lower():
                    if url not in found_urls:
                        found_urls.append(url)

            page.on("request", handle_request)
            page.goto(source_url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(3500)

            try:
                page.mouse.click(640, 360)
                page.wait_for_timeout(2500)
            except Exception:
                pass

            if not found_urls:
                for frame in page.frames:
                    try:
                        frame.click("body", timeout=1500)
                    except Exception:
                        pass
                page.wait_for_timeout(4000)

            browser.close()
    except Exception as e:
        print(f"Browser extraction error for {source_url}: {e}")

    for u in found_urls:
        if ".m3u8" in u.lower():
            return u
    return found_urls[0] if found_urls else ""

def extract_direct_url(source_url: str) -> str:
    try:
        cmd = [
            "yt-dlp", "--no-warnings", "--no-playlist",
            "--user-agent", WEB_HEADERS["User-Agent"],
            "-f", "best[ext=mp4]/best", "-g", source_url
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        if result.returncode == 0:
            lines = [line.strip() for line in result.stdout.splitlines() if line.strip().startswith("http")]
            if lines:
                return lines[0]
    except Exception:
        pass

    print(f"Extracting via browser: {source_url}")
    return extract_with_browser(source_url)

def main():
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Missing SUPABASE_URL or SUPABASE_KEY")
        return

    ensure_dependencies()

    resp = requests.get(f"{SUPABASE_URL}/rest/v1/vod_items?select=*&order=id.asc", headers=HEADERS, timeout=20)
    resp.raise_for_status()
    rows = resp.json()

    existing_sources = {(r.get("source_url") or "").strip() for r in rows}

    # 1. فحص إذا كان هناك رابط مسلسل كامل لإضافة حلقاته إلى الجدول
    for row in rows:
        source_url = (row.get("source_url") or "").strip()
        if source_url and is_series_page(source_url):
            series_title = (row.get("title") or "مسلسل").strip()
            group_title = (row.get("group_title") or series_title).strip()
            logo_url = (row.get("logo_url") or "").strip()

            print(f"Found series page: {series_title} -> Fetching episodes...")
            episodes = get_episodes_from_series(source_url)
            print(f"Total episodes found on page: {len(episodes)}")

            added_count = 0
            for ep in episodes:
                if ep["url"] not in existing_sources:
                    ep_full_title = f"{series_title} - {ep['title']}" if series_title not in ep['title'] else ep['title']
                    new_row = {
                        "title": ep_full_title,
                        "group_title": group_title,
                        "logo_url": logo_url,
                        "source_url": ep["url"],
                        "stream_url": ""
                    }
                    ins = requests.post(f"{SUPABASE_URL}/rest/v1/vod_items", headers=HEADERS, json=new_row, timeout=15)
                    if ins.status_code in (200, 201):
                        existing_sources.add(ep["url"])
                        added_count += 1
                        if added_count >= MAX_EPISODES_PER_RUN:
                            print(f"Reached limit of {MAX_EPISODES_PER_RUN} new episodes for this run.")
                            break

    # 2. إعادة جلب الجدول المحدث واستخراج روابط الفيديو المباشرة للحلقات التي لم تُستخرج بعد
    resp = requests.get(f"{SUPABASE_URL}/rest/v1/vod_items?select=*&order=id.asc", headers=HEADERS, timeout=20)
    rows = resp.json()
    m3u_lines = ["#EXTM3U"]

    for row in rows:
        item_id = row["id"]
        title = (row.get("title") or "بدون عنوان").strip()
        group_title = (row.get("group_title") or "مسلسلات").strip()
        logo_url = (row.get("logo_url") or "").strip()
        source_url = (row.get("source_url") or "").strip()
        stream_url = (row.get("stream_url") or "").strip()

        # تخطي صف صفحة المسلسل الرئيسية من ملف التشغيل حتى لا يظهر كحلقة معطلة
        if not source_url or is_series_page(source_url):
            continue

        if source_url.lower().endswith((".mp4", ".m3u8")):
            extracted = source_url
        elif not stream_url:
            # استخراج الرابط فقط إذا كان عمود stream_url فارغاً لتسريع العملية
            extracted = extract_direct_url(source_url)
        else:
            extracted = stream_url

        if extracted and extracted != stream_url:
            patch_resp = requests.patch(
                f"{SUPABASE_URL}/rest/v1/vod_items?id=eq.{item_id}",
                headers=HEADERS,
                json={"stream_url": extracted},
                timeout=15
            )
            if patch_resp.status_code in (200, 204):
                stream_url = extracted
                print(f"Updated stream_url for: {title}")

        final_link = stream_url if stream_url else source_url
        if final_link:
            m3u_lines.append(f'#EXTINF:-1 tvg-logo="{logo_url}" group-title="{group_title}",{title}')
            m3u_lines.append(final_link)

    with open("vod.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines) + "\n")
    print(f"Synced {(len(m3u_lines)-1)//2} episodes to vod.m3u")

if __name__ == "__main__":
    main()
