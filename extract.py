import os
import subprocess
import sys
import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()

HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}

def ensure_playwright():
    try:
        import playwright
    except ImportError:
        print("Installing playwright automatically...")
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "playwright"], check=True)
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)

def extract_with_browser(source_url: str) -> str:
    ensure_playwright()
    from playwright.sync_api import sync_playwright

    found_urls = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage"]
            )
            context = browser.new_context(
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            )
            page = context.new_page()

            def handle_request(request):
                url = request.url
                if (".m3u8" in url.lower() or ".mp4" in url.lower()) and "google" not in url.lower():
                    if url not in found_urls:
                        found_urls.append(url)

            page.on("request", handle_request)
            page.goto(source_url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(4000)

            # محاولة النقر على مشغل الفيديو أو الـ iframe لتشغيل البث
            try:
                page.mouse.click(640, 360)
                page.wait_for_timeout(3000)
            except Exception:
                pass

            if not found_urls:
                for frame in page.frames:
                    try:
                        frame.click("body", timeout=2000)
                    except Exception:
                        pass
                page.wait_for_timeout(5000)

            browser.close()
    except Exception as e:
        print(f"Browser extraction error for {source_url}: {e}")

    # تفضيل روابط m3u8 إن وجدت
    for u in found_urls:
        if ".m3u8" in u.lower():
            return u
    return found_urls[0] if found_urls else ""

def extract_direct_url(source_url: str) -> str:
    # 1. المحاولة أولاً عبر yt-dlp للمواقع المدعومة مباشرة
    try:
        cmd = [
            "yt-dlp",
            "--no-warnings",
            "--no-playlist",
            "--user-agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "-f", "best[ext=mp4]/best",
            "-g",
            source_url
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=40)
        if result.returncode == 0:
            lines = [line.strip() for line in result.stdout.splitlines() if line.strip().startswith("http")]
            if lines:
                return lines[0]
    except Exception:
        pass

    # 2. إذا فشل yt-dlp (مثل موقع قصة عشق)، استخدم المتصفح المخفي لصيد الرابط
    print(f"Trying headless browser for: {source_url}")
    return extract_with_browser(source_url)

def main():
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Missing SUPABASE_URL or SUPABASE_KEY")
        return

    resp = requests.get(f"{SUPABASE_URL}/rest/v1/vod_items?select=*&order=id.asc", headers=HEADERS, timeout=20)
    if resp.status_code != 200:
        print(f"Supabase GET failed ({resp.status_code}): {resp.text}")
        resp.raise_for_status()

    rows = resp.json()
    print(f"Fetched {len(rows)} rows from vod_items")

    m3u_lines = ["#EXTM3U"]

    for row in rows:
        item_id = row["id"]
        title = (row.get("title") or "بدون عنوان").strip()
        group_title = (row.get("group_title") or "أفلام كلاسيكية").strip()
        logo_url = (row.get("logo_url") or "").strip()
        source_url = (row.get("source_url") or "").strip()
        stream_url = (row.get("stream_url") or "").strip()

        if not source_url:
            continue

        if source_url.lower().endswith((".mp4", ".m3u8")):
            extracted = source_url
        else:
            extracted = extract_direct_url(source_url)

        if extracted and extracted != stream_url:
            patch_resp = requests.patch(
                f"{SUPABASE_URL}/rest/v1/vod_items?id=eq.{item_id}",
                headers=HEADERS,
                json={"stream_url": extracted},
                timeout=15
            )
            if patch_resp.status_code not in (200, 204):
                print(f"Supabase PATCH failed ({patch_resp.status_code}): {patch_resp.text}")
            else:
                stream_url = extracted
                print(f"Updated stream_url for: {title}")

        final_link = stream_url if stream_url else source_url
        if final_link:
            m3u_lines.append(f'#EXTINF:-1 tvg-logo="{logo_url}" group-title="{group_title}",{title}')
            m3u_lines.append(final_link)

    with open("vod.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines) + "\n")
    print(f"Synced {(len(m3u_lines)-1)//2} items to vod.m3u")

if __name__ == "__main__":
    main()
