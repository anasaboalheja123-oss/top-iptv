import requests
import base64
import re
import json

def unpack_js(html):
    """محاكاة لوظيفة unpackJS في الجافاسكريبت"""
    match = re.search(r"""eval\(function\(p,a,c,k,e,[dr]\)\{[\s\S]*?\}\('([\s\S]*?)',\s*(\d+),\s*(\d+),\s*'([\s\S]*?)'\.split\('\|'\)""", html)
    if not match:
        return html
    
    p, a, c, k = match.groups()
    a, c = int(a), int(c)
    words = k.split('|')
    
    def encode(n):
        if n < a: return ""
        res = encode(n // a)
        n = n % a
        res += chr(n + 29) if n > 35 else hex(n)[2:] # تبسيط للتحويل من base36
        return res

    # هذه العملية تقريبية لأن Python يحتاج لـ loop لمحاكاة الـ dict في JS
    # ولكن للتبسيط في الاستخراج، نستخدم هذه الطريقة:
    return p.replace(r'\b\w+\b', lambda m: words[int(m.group(0), 36)] if int(m.group(0), 36) < len(words) else m.group(0))

def extract_video():
    target_url = "https://qesen.net/watch/?post=eyJjb2RlRGFpbHkiOiJ4Nm1wNXIiLCJzZXJ2ZXJzIjpbeyJuYW1lIjoiQXJhYiBIRCIsImlkIjoiOWoxemhnbmhhenRlIn0seyJuYW1lIjoiZXN0cmVhbSIsImlkIjoicXowb3VseWF0N2tqIn0seyJuYW1lIjoiZXhwcmVzcyIsImlkIjoiaHR0cHM6XC9cL2Nsb3VkLm1haWwucnVcL3B1YmxpY1wvRzgzSFwvUGJINDZTWnlGIn0seyJuYW1lIjoib2sCInpkaCI6IjE4MTMyNDAyNzAzMDQwIn0seyJuYW1lIjoiUmVkIEhSInpkaCI6IjVlb3Zset3aTZ0bnYifV0sInBvc3RJRCI6IjYwMzIwIiwidHlwZSI6ImVwaXNvZGVzIiwiYmFja1VybCI6Imh0dHBzOlwvXC9xZXNlaC5uZXRcL2NsYXJ1c1wvdXphay1zZWhpci1lcGlzb2RlLTc2XC8ifQ=="
    
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": target_url
    }

    print(f"Fetching: {target_url}")
    resp = requests.get(target_url, headers=headers)
    html = resp.text

    # 1. استخراج بيانات الـ Post (Base64)
    post_param = target_url.split("?post=")[1] if "?post=" in target_url else ""
    if post_param:
        try:
            data = json.loads(base64.b64decode(post_param).decode('utf-8'))
            print(f"Servers found in Base64: {data.get('servers')}")
            
            # ترتيب السيرفرات حسب الأولوية (estream -> red -> arab)
            priority = ["estream", "red", "arab"]
            servers = data.get('servers', [])
            
            for srv in servers:
                srv_name = srv.get('name', '').lower()
                srv_id = srv.get('id', '')
                
                # بناء رابط الـ Embed (المشغل)
                # نفترض أن الدومين هو arabhd.onl أو حسب core.js
                embed_url = f"https://arabhd.onl/embed-{srv_id}.html"
                
                print(f"Testing Server: {srv_name} -> {embed_url}")
                es_resp = requests.get(embed_url, headers=headers)
                es_html = es_resp.text
                
                # تطبيق unpackJS (تبسيطاً)
                unpacked_html = unpack_js(es_html)
                
                # البحث عن رابط m3u8
                video = re.search(r'(https?://[^"\'\s<>]+\.(?:m3u8|mp4)[^"\'\s<>]*)', unpacked_html)
                if video:
                    print(f"✅ Found Video for {srv_name}: {video.group(1)}")
                    # إذا كنت تريد أول رابط فقط، يمكنك عمل break هنا
        except Exception as e:
            print(f"Error parsing Base64: {e}")

if __name__ == "__main__":
    extract_video()
