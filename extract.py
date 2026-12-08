import base64
import json
import os
import re
import jsbeautifier
import requests

# 1. جلب بيانات الاتصال بـ Supabase من متغيرات البيئة (Secrets)
SUPABASE_URL = os.environ.get('SUPABASE_URL')
SUPABASE_KEY = os.environ.get('SUPABASE_KEY')

HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
    ),
    'Referer': 'https://qesen.net',
}


def unpack_js(html):
    """فك ضغط أكواد الجافاسكريبت المشفرة."""
    packed_match = re.search(
        r'(eval\(function\(p,a,c,k,e,[dr]\)\{.*?\}\(.*?\)\))',
        html,
        re.DOTALL,
    )
    if packed_match:
        return jsbeautifier.beautify(packed_match.group(1))
    return html


def get_vod_items():
    """جلب البيانات من جدول vod_items في Supabase."""
    if not SUPABASE_URL or not SUPABASE_KEY:
        print('❌ خطأ: لم يتم العثور على SUPABASE_URL أو SUPABASE_KEY')
        return []

    api_url = f'{SUPABASE_URL}/rest/v1/vod_items?select=*'
    sb_headers = {
        'apikey': SUPABASE_KEY,
        'Authorization': f'Bearer {SUPABASE_KEY}',
    }
    resp = requests.get(api_url, headers=sb_headers)
    if resp.status_code == 200:
        return resp.json()
    else:
        print(f'❌ فشل الاتصال بـ Supabase: {resp.status_code} - {resp.text}')
        return []


def extract_direct_link(target_url):
    """استخراج رابط m3u8 أو mp4 من رابط الصفحة."""
    try:
        if '?post=' in target_url:
            post_data = target_url.split('?post=')[1]
            post_data += '=' * ((4 - len(post_data) % 4) % 4)
            decoded_str = base64.b64decode(post_data).decode(
                'utf-8', errors='ignore'
            )
            decoded_data = json.loads(decoded_str)
            servers = decoded_data.get('servers', [])

            for srv in servers:
                srv_id = srv.get('id', '')
                embed_url = (
                    srv_id
                    if srv_id.startswith('http')
                    else f'https://arabhd.onl{srv_id}.html'
                )

                es_resp = requests.get(embed_url, headers=HEADERS, timeout=10)
                unpacked_html = unpack_js(es_resp.text)

                video = re.search(
                    r'(https?://[^"\'\s<>]+\.(?:m3u8|mp4)[^"\'\s<>]*)',
                    unpacked_html,
                )
                if video:
                    return video.group(1)
    except Exception as e:
        print(f'⚠️ خطأ أثناء استخراج الرابط ({target_url}): {e}')
    return None


def main():
    items = get_vod_items()
    print(f'تم جلب {len(items)} عنصر من جدول vod_items.')

    m3u_lines = ['#EXTM3U']

    for item in items:
        # ⚠️ تأكد من تطابق أسماء الأعمدة هنا مع أعمدة جدولك في Supabase
        title = item.get('title') or item.get('name') or 'بدون عنوان'
        logo = item.get('logo') or item.get('poster') or ''
        group = item.get('category') or item.get('group') or 'VOD'
        page_url = item.get('url') or item.get('stream_url') or ''

        if not page_url:
            continue

        print(f'جاري فحص: {title}...')
        direct_url = extract_direct_link(page_url)

        if direct_url:
            print(f'✅ تم العثور على رابط مباشر: {title}')
            m3u_lines.append(
                f'#EXTINF:-1 tvg-logo="{logo}" group-title="{group}",{title}'
            )
            m3u_lines.append(direct_url)
        else:
            print(f'❌ لم يتم العثور على رابط لـ: {title}')

    # حفظ النتيجة في ملف vod.m3u
    with open('vod.m3u', 'w', encoding='utf-8') as f:
        f.write('\n'.join(m3u_lines))
    print('💾 تم تحديث وحفظ ملف vod.m3u بنجاح.')


if __name__ == '__main__':
    main()
