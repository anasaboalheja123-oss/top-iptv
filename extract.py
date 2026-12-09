#!/usr/bin/env python3
"""تحميل سجلات JSON جاهزة إلى جدول public.vod_items في Supabase."""

import json
import os
import re
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class LoadError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get_setting(name):
    value = os.environ.get(name, "").strip()
    if not value:
        raise LoadError(f"المتغير {name} غير مضبوط في بيئة التشغيل.")
    return value


def load_rows(path):
    try:
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise LoadError(f"تعذّر قراءة ملف JSON: {path.name} ({type(exc).__name__}).") from exc
    if not isinstance(rows, list) or not rows:
        raise LoadError("المصدر لازم يكون قائمة JSON فيها صف واحد على الأقل.")
    if not isinstance(rows[0], dict) or not rows[0]:
        raise LoadError("الصف 1 ليس كائن JSON غير فارغ.")
    keys = rows[0].keys()
    for index, row in enumerate(rows, 1):
        if not isinstance(row, dict) or row.keys() != keys:
            raise LoadError(f"الصف {index} ليس كائن JSON بنفس الأعمدة الموجودة في الصف الأول.")
    return rows


def save_rows(rows, project_url, api_key, conflict):
    try:
        project = urlsplit(project_url)
        valid_url = (
            project.scheme == "https" and project.hostname and not project.username
            and project.password is None and project.path in ("", "/")
            and not project.query and not project.fragment
        )
    except ValueError:
        valid_url = False
    if not valid_url:
        raise LoadError("اضبط SUPABASE_URL على رابط HTTPS الأساسي لمشروع Supabase.")

    endpoint = f"https://{project.netloc}/rest/v1/vod_items"
    prefer = "return=representation"
    if conflict:
        columns = [part.strip() for part in conflict.split(",")]
        if len(set(columns)) != len(columns) or not all(
            re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", col) for col in columns
        ):
            raise LoadError("VOD_CONFLICT_COLUMNS لازم يحتوي أسماء أعمدة مفصولة بفواصل من دون تكرار.")
        for index, row in enumerate(rows, 1):
            if any(row.get(col) is None for col in columns):
                raise LoadError(f"الصف {index} فيه عمود مفقود أو قيمة null ضمن مفتاح التحديث.")
        endpoint += "?" + urlencode({"on_conflict": ",".join(columns)})
        prefer += ",resolution=merge-duplicates"

    headers = {"apikey": api_key, "Content-Type": "application/json", "Prefer": prefer}
    if not api_key.startswith(("sb_secret_", "sb_publishable_")):
        headers["Authorization"] = f"Bearer {api_key}"
    try:
        payload = json.dumps(rows, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (ValueError, UnicodeError) as exc:
        raise LoadError("الملف يحتوي على قيمة لا يمكن إرسالها بصيغة JSON صالحة.") from exc
    request = Request(endpoint, data=payload, headers=headers, method="POST")
    try:
        with build_opener(NoRedirect()).open(request, timeout=60) as response:
            body = response.read()
    except HTTPError as exc:
        status = exc.code
        try:
            with exc:
                error = json.loads(exc.read(8192))
            code = error.get("code") if isinstance(error, dict) else None
        except (OSError, ValueError):
            code = None
        suffix = f"، الرمز {code}" if isinstance(code, str) and re.fullmatch(r"[A-Z0-9]{5,9}", code) else ""
        raise LoadError(f"Supabase رجّع HTTP {status}{suffix}.") from exc
    except (URLError, OSError) as exc:
        raise LoadError(f"تعذّر تأكيد نتيجة طلب Supabase ({type(exc).__name__}). افحص الجدول قبل إعادة التشغيل.") from exc

    try:
        confirmed = json.loads(body)
    except (UnicodeError, ValueError) as exc:
        raise LoadError("Supabase لم يُرجع صفوفًا قابلة للتحقق؛ افحص الجدول قبل إعادة التشغيل.") from exc
    if not isinstance(confirmed, list) or not all(isinstance(row, dict) for row in confirmed):
        raise LoadError("استجابة Supabase ليست قائمة صفوف؛ افحص الجدول قبل إعادة التشغيل.")
    if len(confirmed) != len(rows):
        raise LoadError(f"أُرسل {len(rows)} صف، لكن Supabase رجّع {len(confirmed)}؛ افحص الجدول قبل إعادة التشغيل.")
    return len(confirmed)


def main():
    try:
        rows = load_rows(Path(os.environ.get("VOD_INPUT_FILE") or "vod_items.json"))
        count = save_rows(
            rows, get_setting("SUPABASE_URL"), get_setting("SUPABASE_KEY"),
            os.environ.get("VOD_CONFLICT_COLUMNS", "").strip(),
        )
    except LoadError as exc:
        print(f"خطأ: {exc}", file=sys.stderr)
        return 1
    print(f"Supabase أكّد كتابة {count} صف في vod_items.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
