# extract.py
import requests
from bs4 import BeautifulSoup
import json
import os
import urllib.parse
import re
from supabase import create_client, Client

# 1. إعداد الاتصال بـ Supabase
SUPABASE_URL = os.environ.get('SUPABASE_URL')
SUPABASE_KEY = os.environ.get('SUPABASE_KEY')
WORKER_URL = "https://top-iptv-bridge.anasaboalheja123.workers.dev"

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

def get_series_data():
    """جلب جميع المسلسلات من جدول vod_items"""
    try:
        response = supabase.table('vod_items').select('*').execute()
        return response.data
    except Exception as e:
        print(f"Error fetching data from Supabase: {e}")
        return []

def extract_episodes_from_html(html_content, site_name):
    """استخراج روابط الحلقات بناءً على نوع الموقع"""
    
    soup = BeautifulSoup(html_content, 'html.parser')
    episodes_links = []

    # --- منطق الاستخراج لكل موقع ---

    if site_name == "qasat_ishq":
        # مثال: البحث عن روابط في عناصر div معينة أو روابط تحتوي على كلمة episode
        # يجب تعديل هذا الجزء حسب هيكلية صفحة "قصة عشق" الفعلية
        links = soup.find_all('a', href=True)
        for link in links:
            href = link['href']
            if '/episode/' in href or '/h/' in href:
                episodes_links.append(href)

    elif site_name == "cima4u":
        # Cima4U عادة ما يكون لديه روابط مباشرة في جدول أو قائمة
        links = soup.find_all('a', href=True)
        for link in links:
            href = link['href']
            if '.mp4' in href or '.m3u8' in href or '/download/' in href:
                episodes_links.append(href)

    elif site_name == "mycima":
        # MyCima قد يستخدم أزرار تحميل أو روابط مخفية
        links = soup.find_all('a', href=True)
        for link in links:
            href = link['href']
            if 'dl=' in href or 'file' in href:
                episodes_links.append(href)

    elif site_name == "akwam":
        # Akwam قد يكون لديه هيكلية مختلفة
        links = soup.find_all('a', href=True)
        for link in links:
            href = link['href']
            if '/watch/' in href or '/video/' in href:
                episodes_links.append(href)

    elif site_name == "fushaar":
        # Fushaar قد يستخدم iframe أو روابط مباشرة
        links = soup.find_all('a', href=True)
        for link in links:
            href = link['href']
            if 'episode' in href.lower() or 'ep' in href.lower():
                episodes_links.append(href)

    elif site_name == "3sk_onl":
        # 3sk.onl قد يكون لديه هيكلية خاصة
        links = soup.find_all('a', href=True)
        for link in links:
            href = link['href']
            if 'stream' in href.lower() or 'play' in href.lower():
                episodes_links.append(href)

    elif site_name == "egybest":
        # EgyBest معروف باستخدام روابط متعددة
        links = soup.find_all('a', href=True)
        for link in links:
            href = link['href']
            if any(ext in href for ext in ['.mp4', '.m3u8', '.mkv']):
                episodes_links.append(href)

    else:
        # افتراضي: البحث عن أي رابط يحتوي على كلمات شائعة
        links = soup.find_all('a', href=True)
        for link in links:
            href = link['href']
            if any(keyword in href.lower() for keyword in ['episode', 'h', 'e']):
                episodes_links.append(href)

    # إزالة التكرارات
    return list(set(episodes_links))

def get_site_name_from_url(url):
    """تحديد اسم الموقع بناءً على الرابط"""
    if 'qasatishq' in url:
        return "qasat_ishq"
    elif 'cima4u' in url:
        return "cima4u"
    elif 'mycima' in url:
        return "mycima"
    elif 'akwam' in url:
        return "akwam"
    elif 'fushaar' in url:
        return "fushaar"
    elif '3sk.onl' in url:
        return "3sk_onl"
    elif 'egybest' in url:
        return "egybest"
    else:
        return "unknown"

def format_episode_name(series_title, episode_link, index):
    """تنسيق اسم الحلقة بشكل موحد"""
    return f"{series_title} S01 E{index:02d}"

def update_supabase_and_generate_m3u(series_data):
    """تحديث Supabase وتوليد ملف M3U"""
    all_episodes = []
    
    for series in series_data:
        title = series.get('title', 'Unknown')
        logo_url = series.get('logo_url', '')
        group_title = series.get('group_title', 'General')
        source_url = series.get('source_url', '')
        
        # تحديد نوع الموقع
        site_name = get_site_name_from_url(source_url)
        
        # جلب محتوى الصفحة
        try:
            response = requests.get(source_url, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            }, timeout=10)
            response.raise_for_status()
            
            # استخراج الحلقات
            episodes_links = extract_episodes_from_html(response.text, site_name)
            
            for idx, ep_url in enumerate(episodes_links, start=1):
                # تنسيق اسم الحلقة
                formatted_name = format_episode_name(title, ep_url, idx)
                
                # إنشاء رابط الجسر المخفي
                encoded_url = urllib.parse.quote(ep_url)
                bridge_url = f"{WORKER_URL}/?url={encoded_url}"
                
                episode_data = {
                    "title": formatted_name,
                    "group_title": group_title,
                    "logo_url": logo_url,
                    "source_url": source_url,
                    "stream_url": bridge_url,
                    "id": series.get('id')
                }
                
                all_episodes.append(episode_data)
                
                # تحديث Supabase بكل حلقة
                supabase.table('vod_items').insert(episode_data).execute()
                
        except Exception as e:
            print(f"Error processing series {title}: {e}")

    # توليد ملف M3U
    generate_m3u(all_episodes)

def generate_m3u(episodes):
    """توليد ملف vod.m3u"""
    with open('vod.m3u', 'w', encoding='utf-8') as f:
        f.write("#EXTM3U\n")
        for ep in episodes:
            f.write(f"#EXTINF:-1, {ep['title']}\n")
            f.write(f"#EXTVLCOPT:video-title={ep['title']}\n")
            f.write(f"{ep['stream_url']}\n")
    
    print("vod.m3u generated successfully.")

if __name__ == "__main__":
    data = get_series_data()
    update_supabase_and_generate_m3u(data)
