import json
import random

def make_12_digit_code():
    first_digit = str(random.randint(1, 9))
    rest_digits = ''.join(str(random.randint(0, 9)) for _ in range(11))
    return first_digit + rest_digits

data = {
    "app_message": "أهلاً بك في تطبيق Top IPTV! البث يعمل 24 ساعة بأعلى جودة.",
    "codes": {}
}

# توليد 1000 كود (12 رقم) بصلاحية 365 يوم من لحظة التفعيل
while len(data["codes"]) < 1000:
    code = make_12_digit_code()
    data["codes"][code] = {
        "active": True,
        "duration_days": 365,
        "activated_at": None,
        "device_id": None,
        "playlist_url": "https://githubusercontent.com",
        "category_name": "اشتراك VIP - سنة كاملة (365 يوم)"
    }

# توليد 1000 كود (12 رقم) بصلاحية 1825 يوم (5 سنوات) من لحظة التفعيل
while len(data["codes"]) < 2000:
    code = make_12_digit_code()
    if code not in data["codes"]:
        data["codes"][code] = {
            "active": True,
            "duration_days": 1825,
            "activated_at": None,
            "device_id": None,
            "playlist_url": "https://githubusercontent.com",
            "category_name": "اشتراك VIP - 5 سنوات (1825 يوم)"
        }

with open("codes.json", "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

with open("my_generated_codes.txt", "w", encoding="utf-8") as f:
    for c, info in data["codes"].items():
        f.write(f"{c} | {info['category_name']}\n")

print("تم توليد 2000 كود ذكي يبدأ حسابه من لحظة التفعيل!")
