import pandas as pd
import requests

# --- الإعدادات (قم بتغييرها حسب بياناتك) ---
SUPABASE_URL = "https://cltghqavyofkdg7ccvub.supabase.co/rest/v1/vod_items?select=*"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImNsdGdicWF2eW9ma2RnemNjdndiIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTYyOTQ5MzMsImV4cCI6MjExMTg3MDkzM30.hOOYb4lwRv-K1Czoy2ZO-yhIJck68-JCjxFPgve7j4Q"
WORKER_URL = "https://top-iptv-bridge.anasaboalheja123.workers.dev/"
OUTPUT_FILE = "vod.m3u"

def extract_vod():
    # 1. جلب البيانات من Supabase
    headers = {
        "apikey": SUPABASE_KEY, 
        "Authorization": f"Bearer {SUPABASE_KEY}"
    }
    
    try:
        response = requests.get(SUPABASE_URL, headers=headers)
        response.raise_for_status()
        data = response.json()
    except Exception as e:
        print(f"Error fetching data: {e}")
        return

    df = pd.DataFrame(data)
    
    # 2. منطق "التصفية" (Formatting)
    # الهدف: تحويل (group_title) إلى اسم المسلسل و (title) إلى رقم الحلقة
    m3u_lines = []
    m3u_lines.append("#EXTM3U")
    m3u_lines.append("#EXT-X-TVG- lable=VOD System")

    for index, row in df.iterrows():
        # اسم المجموعة (مثلاً: مسلسل حب أعمى)
        group = row['group_title'] if row['group_title'] else "General"
        
        # اسم الحلقة (مثلاً: الحلقة 1)
        title = row['title'] if row['title'] else f"Episode {index+1}"
        
        # الرابط الخام من الموقع (مثلاً: رابط قصة عشق)
        source_url = row['source_url']
        
        # دمج رابط المصدر مع رابط الـ Worker (الجسر المخفي)
        # هذا هو السر في "تصفية" الحلقات
        final_url = f"{WORKER_URL}?url={source_url}"
        
        # تنسيق الاسم ليظهر في التطبيق: (اسم المسلسل S01 E01)
        # إذا كنت تستخدم نظام S01 E01 في الـ title، ستكون النتيجة رائعة
        display_name = f"{group} {title}"
        
        m3u_lines.append(f"#EXTINF:-1, {display_name}")
        m3u_lines.append(final_url)

    # 3. حفظ الملف النهائي
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(m3u_lines))
    
    print(f"Done! {OUTPUT_FILE} generated with {len(df)} items.")

if __name__ == "__main__":
    extract_vod()
