import os
import requests

SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_KEY = os.environ["SUPABASE_KEY"]

headers = {
    "apikey": SUPABASE_KEY,
    "Authorization": f"Bearer {SUPABASE_KEY}"
}

response = requests.get(
    f"{SUPABASE_URL}/rest/v1/vod_items?select=*&order=season_number.asc,episode_number.asc",
    headers=headers
)
items = response.json()

with open("vod.m3u", "w", encoding="utf-8") as f:
    f.write("#EXTM3U\n")
    for item in items:
        title = item.get("title") or item.get("name", "Episode")
        season = item.get("season_number")
        episode = item.get("episode_number")
        poster = item.get("poster_url", "")
        group = item.get("category", "Series")
        
        # يأخذ الرابط المباشر من stream_url أو source_url
        stream_link = item.get("stream_url") or item.get("source_url")
        
        if not stream_link:
            continue
            
        ep_label = f" S{int(season):02d}E{int(episode):02d}" if season and episode else ""
        f.write(f'#EXTINF:-1 tvg-logo="{poster}" group-title="{group}",{title}{ep_label}\n')
        f.write(f"{stream_link}\n")
