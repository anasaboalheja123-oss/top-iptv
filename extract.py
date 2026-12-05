import os
import subprocess
import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")

HEADERS = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}",
    "Content-Type": "application/json",
    "Prefer": "return=representation"
}

def extract_direct_url(source_url: str) -> str:
    try:
        cmd = [
            "yt-dlp",
            "--no-warnings",
            "--no-playlist",
            "-f", "best[ext=mp4]/best",
            "-g",
            source_url
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        if result.returncode == 0:
            lines = [line.strip() for line in result.stdout.splitlines() if line.strip().startswith("http")]
            if lines:
                return lines[0]
    except Exception as e:
        print(f"Error extracting {source_url}: {e}")
    return ""

def main():
    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Missing SUPABASE_URL or SUPABASE_KEY")
        return

    resp = requests.get(f"{SUPABASE_URL}/rest/v1/vod_items?select=*&order=id.asc", headers=HEADERS, timeout=20)
    resp.raise_for_status()
    rows = resp.json()

    m3u_lines = ["#EXTM3U"]

    for row in rows:
        item_id = row["id"]
        title = row.get("title", "بدون عنوان")
        group_title = row.get("group_title", "أفلام كلاسيكية")
        logo_url = row.get("logo_url", "")
        source_url = row.get("source_url", "").strip()
        stream_url = row.get("stream_url", "").strip()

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
            patch_resp.raise_for_status()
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
