import base64
import json
import re
import jsbeautifier
import requests


def unpack_js(html):
    """
    استخدام مكتبة jsbeautifier لفك ضغط أكواد Packer (eval(function(p,a,c,k,e,d)...))
    بدقة عالية وبدون أخطاء في التحويل.
    """
    # البحث عن سكريبت eval المضغوط داخل الصفحة
    packed_match = re.search(
        r'(eval\(function\(p,a,c,k,e,[dr]\)\{.*?\}\(.*?\)\))',
        html,
        re.DOTALL,
    )
    if packed_match:
        packed_code = packed_match.group(1)
        return jsbeautifier.beautify(packed_code)
    return html


def extract_video():
    target_url = 'https://qesen.net/watch/?post=eyJjb2RlRGFpbHkiOiJ4Nm1wNXIiLCJzZXJ2ZXJzIjpbeyJuYW1lIjoiQXJhYiBIRCIsImlkIjoiOWoxemhnbmhhenRlIn0seyJuYW1lIjoiZXN0cmVhbSIsImlkIjoicXowb3VseWF0N2tqIn0seyJuYW1lIjoiZXhwcmVzcyIsImlkIjoiaHR0cHM6XC9cL2Nsb3VkLm1haWwucnVcL3B1YmxpY1wvRzgzSFwvUGJINDZTWnlGIn0seyJuYW1lIjoib2sCInpkaCI6IjE4MTMyNDAyNzAzMDQwIn0seyJuYW1lIjoiUmVkIEhSInpkaCI6IjVlb3Zset3aTZ0bnYifV0sInBvc3RJRCI6IjYwMzIwIiwidHlwZSI6ImVwaXNvZGVzIiwiYmFja1VybCI6Imh0dHBzOlwvXC9qZXNlaC5uZXRcL2NsYXJ1c1wvdXphay1zZWhpci1lcGlzb2RlLTc2XC8ifQ=='

    headers = {
        'User-Agent': (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        ),
        'Referer': 'https://qesen.net/',
    }

    print(f'--- Starting Extraction ---')

    try:
        # 1. فحص حالة الموقع الأساسية
        resp = requests.get(target_url, headers=headers, timeout=10)
        if 'الموقع قيد الصيانة' in resp.text:
            print(
                '⚠️ تنبيه: الصفحة الرئيسية للموقع تعيد رسالة (الموقع قيد'
                ' الصيانة).'
            )

        # 2. فك تشفير بيانات Base64 من الرابط مباشرة
        if '?post=' in target_url:
            post_data = target_url.split('?post=')[1]
            # إضافة padding (=) في حال نقصانه لتجنب أخطاء Base64
            post_data += '=' * ((4 - len(post_data) % 4) % 4)

            decoded_str = base64.b64decode(post_data).decode(
                'utf-8', errors='ignore'
            )
            # تنظيف أي رموز تالفة في النص المفكوك
            decoded_data = json.loads(decoded_str)
            servers = decoded_data.get('servers', [])
            print(f'Found {len(servers)} servers in Base64.')

            # 3. فحص كل سيرفر
            for srv in servers:
                srv_name = srv.get('name')
                srv_id = srv.get('id')

                # تحديد رابط المشغل بناءً على نوع السيرفر
                if srv_id.startswith('http'):
                    embed_url = srv_id
                else:
                    embed_url = f'https://arabhd.onl/embed-{srv_id}.html'

                print(f'Checking server: {srv_name} -> {embed_url}')
                es_resp = requests.get(embed_url, headers=headers, timeout=10)

                # فك تشفير كود الجافاسكريبت
                unpacked_html = unpack_js(es_resp.text)

                # البحث عن روابط الفيديو المباشرة
                video = re.search(
                    r'(https?://[^"\'\s<>]+\.(?:m3u8|mp4)[^"\'\s<>]*)',
                    unpacked_html,
                )
                if video:
                    print(f'✅ SUCCESS! {srv_name} video link: {video.group(1)}')
                else:
                    print(f'❌ No direct video link found on {srv_name}')

    except json.JSONDecodeError:
        print(
            '❌ خطأ: بيانات Base64 في الرابط تالفة ولا يمكن تحويلها إلى JSON'
            ' صالح.'
        )
    except Exception as e:
        print(f'Error occurred: {e}')


if __name__ == '__main__':
    extract_video()
