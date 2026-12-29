#!/usr/bin/env python3
"""
서울 학교 체육관 대관 지도 빌더 (공고정리 시트 -> 단일 self-contained index.html)

사용법:
  python3 build_map.py              # 캐시된 좌표 + 최신 구글 시트 데이터로 index.html 재생성
  python3 build_map.py --offline    # data/raw_sheet.json 로컬 캐시로 index.html 재생성
"""
import csv
import io
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime

SHEET_ID = "1TsGATgZeNEov_Q8d95f5X-LTRe-7Ux2Sen4MNvhmqAM"
GID_MAIN = "685776717"       # 공고정리
GID_SUN_AM = "1013604381"    # 일요일 오전 정리
GID_OPEN = "407884221"       # 개방시설현황 (도로명 주소/면적 보조용)

GU_CENTERS = {
    "강남구": (37.4967, 127.0630), "강동구": (37.5492, 127.1465), "강북구": (37.6396, 127.0257),
    "강서구": (37.5612, 126.8228), "관악구": (37.4654, 126.9438), "광진구": (37.5481, 127.0857),
    "구로구": (37.4954, 126.8581), "금천구": (37.4601, 126.9008), "노원구": (37.6542, 127.0769),
    "도봉구": (37.6688, 127.0318), "동대문구": (37.5838, 127.0507), "동작구": (37.4965, 126.9443),
    "마포구": (37.5623, 126.9083), "서대문구": (37.5791, 126.9368), "서초구": (37.4769, 127.0378),
    "성동구": (37.5506, 127.0409), "성북구": (37.6069, 127.0232), "송파구": (37.5048, 127.1145),
    "양천구": (37.5270, 126.8561), "영등포구": (37.5206, 126.9139), "용산구": (37.5311, 126.9810),
    "은평구": (37.6176, 126.9227), "종로구": (37.5991, 126.9861), "중구": (37.5579, 126.9941),
    "중랑구": (37.5954, 127.0939),
}

# 수동 검증 완료 좌표 (OSM 표기 오타/개명/미등록 학교)
MANUAL_COORDS = {
    "삼성고등학교": (37.469264, 126.943601),
    "중경고등학교": (37.517403, 126.975489),
    "서울경수초등학교": (37.540353, 127.058332),
    "솔샘고등학교": (37.623735, 127.012307),
    "경수중학교": (37.539300, 127.058250),
    "경일고등학교": (37.543505, 127.048025),
    "공항고등학교": (37.570222, 126.818253),  # 마곡동 이전 캠퍼스
}

# 개방시설현황에 없는 4개교 주소 보완
MANUAL_ADDRESSES = {
    "서일중학교": "서울특별시 서초구 서운로 204",
    "중동중학교": "서울특별시 강남구 일원로 7",
    "광영여자고등학교": "서울특별시 양천구 신월로 205",
    "대일고등학교": "서울특별시 강서구 등촌로35길 45",
}


def dist_km(lat1, lng1, lat2, lng2):
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


def norm_name(s):
    s = re.sub(r"\s*\([^)]*\)\s*", "", s)
    return re.sub(r"\s+", "", s).strip()


def fetch_csv(gid):
    url = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=csv&gid={gid}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    data = urllib.request.urlopen(req, timeout=20).read().decode("utf-8-sig")
    return list(csv.reader(io.StringIO(data)))


def nominatim_lookup(name, gu):
    glat, glng = GU_CENTERS.get(gu, (37.5665, 126.9780))
    for q in (f"서울 {gu} {name}", f"서울 {name}"):
        time.sleep(1.1)
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode({
            "q": q, "format": "json", "limit": 5, "countrycodes": "kr"
        })
        req = urllib.request.Request(url, headers={"User-Agent": "SeoulBasketballGymMap/1.0"})
        items = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))
        for it in items:
            lat, lng = float(it["lat"]), float(it["lon"])
            if dist_km(lat, lng, glat, glng) < 8.0:
                return round(lat, 6), round(lng, 6)
    return None


def build_coords_cache(rows, cache_path="data/coords_cache.json", osm_path="data/osm_schools.json"):
    cache = {}
    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)

    # Apply manual verified coords first
    for k, (lat, lng) in MANUAL_COORDS.items():
        cache[k] = {"lat": lat, "lng": lng}

    osm_all = {}
    if os.path.exists(osm_path):
        with open(osm_path, encoding="utf-8") as f:
            elements = json.load(f)
        for el in elements:
            tags = el.get("tags", {})
            if tags.get("was:amenity") == "school":
                continue
            lat = el.get("lat") or (el.get("center") or {}).get("lat")
            lon = el.get("lon") or (el.get("center") or {}).get("lon")
            if not lat or not lon:
                continue
            prio = 2 if el.get("type") in ("way", "relation") else 1
            for k in ("name", "name:ko", "official_name", "alt_name", "short_name"):
                v = tags.get(k)
                if v:
                    osm_all.setdefault(norm_name(v), []).append({
                        "lat": round(lat, 6), "lng": round(lon, 6), "prio": prio
                    })

    for r in rows:
        if not r or not r[0].strip():
            continue
        cn = norm_name(r[0])
        gu = r[1].strip().split("\n")[0].strip() if len(r) > 1 else ""
        if cn in cache:
            continue
        cands = [cn, cn[2:] if cn.startswith("서울") else "서울" + cn]
        matches = []
        for c in cands:
            matches.extend(osm_all.get(c, []))
        if matches and gu in GU_CENTERS:
            glat, glng = GU_CENTERS[gu]
            matches.sort(key=lambda m: (
                dist_km(m["lat"], m["lng"], glat, glng) > 6.0,
                round(dist_km(m["lat"], m["lng"], glat, glng), 1),
                -m["prio"],
            ))
            cache[cn] = {"lat": matches[0]["lat"], "lng": matches[0]["lng"]}
        else:
            res = nominatim_lookup(cn, gu)
            if res:
                cache[cn] = {"lat": res[0], "lng": res[1]}
            else:
                print(f"[WARN] Could not geocode: {cn} ({gu})")

    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    return cache


def fetch_sheet_colors():
    """Fetch actual row background colors from Google Sheets htmlview for 공고정리."""
    url = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/htmlview/sheet?headers=false&gid={GID_MAIN}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    html = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="ignore")
    bg_map = {}
    for m in re.finditer(r"\.ritz \.waffle \.(s\d+)\{[^}]*background-color:(#[0-9a-fA-F]{3,6})", html):
        bg_map[m.group(1)] = m.group(2).lower()
    colors = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.S):
        tds = re.findall(r'<td[^>]*class="([^"]*)"[^>]*>(.*?)</td>', tr, re.S)
        if not tds:
            continue
        cls0 = tds[0][0].split()[0]
        txt0 = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", tds[0][1])).strip()
        if not txt0 or txt0 == "학교명":
            continue
        colors[norm_name(txt0)] = bg_map.get(cls0, "#ffffff")
    return colors


def parse_time_ranges(text):
    ranges = []
    for m in re.finditer(r"(\d{1,2})(?::(\d{2}))?\s*[~～-]\s*(\d{1,2})(?::(\d{2}))?", text):
        sh = int(m.group(1)) + (int(m.group(2) or 0) / 60.0)
        eh = int(m.group(3)) + (int(m.group(4) or 0) / 60.0)
        if 4 <= sh <= 23 and 5 <= eh <= 24 and eh > sh:
            ranges.append((sh, eh))
    return ranges


def parse_time_slots(hours, base_name, sun_am_names):
    weekday = sat_am = sat_pm = sun_am = sun_pm = False
    lines = [ln.strip() for ln in hours.split("\n") if ln.strip()]
    for ln in lines:
        ln_pos = re.sub(r"\([^)]*(?:제외|불가|미개방|없음|휴관)[^)]*\)", "", ln)
        neg_sat_am = bool(re.search(r"토요일?\s*오전\s*(?:제외|불가|미개방|없음)", ln))
        neg_sat = bool(re.search(r"토(?:요일)?\s*(?:제외|불가|미개방|없음)", ln))
        neg_sun = bool(re.search(r"일(?:요일|[·\s]*공휴일)?\s*(?:제외|불가|미개방|없음)", ln))
        neg_wk = bool(re.search(r"평일\s*(?:제외|불가|미개방|없음|칸은\s*비어)", ln))

        clauses = re.split(r"\s*/\s*(?=(?:평일|월|화|수|목|금|토|일|주말|공휴일))", ln_pos)
        for cl in clauses:
            if re.search(r"(?:확인\s*필요|확인\s*안\s*됨|대관\s*없음|불가|미개방|비어\s*있음|없음|제외|휴관)", cl):
                parts = [
                    p for p in re.split(r"[,]", cl)
                    if not re.search(r"불가|미개방|비어|없음|제외|휴관|확인\s*안\s*됨|확인\s*필요", p)
                ]
                cl = " ".join(parts)
            if not cl.strip():
                continue

            has_wk = (not neg_wk) and bool(re.search(r"평일|매일|월~금|월~목|월~토|월~일|월·|화·|수·|목·|금·|월요일|화요일|수요일|목요일|금요일|(?:^|\s)[월화수목금](?:\s|:|\d|~)", cl))
            has_sat = (not neg_sat) and bool(re.search(r"토|주말|매일|월~토|월~일", cl))
            has_sun = (not neg_sun) and bool(re.search(r"일요일|주말|매일|월~일|토[·,/~\s]*일|(?:^|[\s,(·/])일(?:\s|:|~|·|,|\d|요일|만)", cl))

            if has_wk:
                weekday = True

            ranges = parse_time_ranges(cl)
            has_am_word = bool(re.search(r"오전", cl))
            has_pm_word = bool(re.search(r"오후|야간|저녁", cl))

            if has_sat:
                if ranges:
                    for sh, eh in ranges:
                        if sh < 12.0 and not neg_sat_am:
                            sat_am = True
                        if eh > 12.5 or sh >= 12.0:
                            sat_pm = True
                else:
                    if has_am_word and not neg_sat_am:
                        sat_am = True
                    if has_pm_word:
                        sat_pm = True

            if has_sun:
                if ranges:
                    for sh, eh in ranges:
                        if sh < 12.0:
                            sun_am = True
                        if eh > 12.5 or sh >= 12.0:
                            sun_pm = True
                else:
                    if has_am_word:
                        sun_am = True
                    if has_pm_word:
                        sun_pm = True

    if norm_name(base_name) in sun_am_names:
        sun_am = True

    return {
        "weekday": weekday,
        "satAm": sat_am,
        "satPm": sat_pm,
        "sunAm": sun_am,
        "sunPm": sun_pm,
    }


def parse_schedule_dates(hours, period, apply_txt, note_txt, status):
    no_recruit_notice = (
        status == "no_notice"
        or "장기 모집 공고 없음" in period
        or "모집 공고 없음" in period
    )
    if no_recruit_notice:
        return {
            "postDate": "",
            "applyRange": "",
            "applyMethod": "",
            "bucket": "none",
            "sortKey": 9999,
            "nextHint": "",
        }

    post_m = re.search(r"(\d{2,4})\.\s*(\d{1,2})(?:\.\s*(\d{1,2}))?\s*게시", note_txt)
    if not post_m:
        post_m = re.search(r"게시\s*\(?\s*(\d{2,4})\.\s*(\d{1,2})(?:\.\s*(\d{1,2}))?", note_txt)
    post_date = ""
    post_month = None
    post_day = None
    if post_m:
        y = post_m.group(1)
        if len(y) == 2:
            y = "20" + y
        m = int(post_m.group(2))
        d = post_m.group(3)
        post_date = f"{y}.{m}.{int(d)}" if d else f"{y}.{m}월"
        post_month = m
        post_day = int(d) if d else 15

    app_range = ""
    app_month = None
    app_day = None
    first_lines = " ".join(apply_txt.split("\n")[:2])

    m1 = re.search(
        r"(?:(\d{2,4})\s*[.\-년]\s*)?(\d{1,2})\s*[.\-월]\s*(\d{1,2})\s*일?(?:\([^)]*\))?(?:\s*\d{1,2}(?::\d{2}|시))?\s*[~～-]\s*(?:(\d{2,4})\s*[.\-년]\s*)?(?:(\d{1,2})\s*[.\-월]\s*)?(\d{1,2})\s*일?(?:\([^)]*\))?(?:\s*\d{1,2}(?::\d{2}|시))?",
        first_lines,
    )
    if m1:
        y1, mo1, d1, y2, mo2, d2 = m1.groups()
        mo1_i, d1_i, d2_i = int(mo1), int(d1), int(d2)
        mo2_i = int(mo2) if mo2 else mo1_i
        if 1 <= mo1_i <= 12 and 1 <= d1_i <= 31 and 1 <= mo2_i <= 12 and 1 <= d2_i <= 31:
            if y1:
                y1 = "20" + y1 if len(y1) == 2 else y1
                prefix = f"{y1[2:]}."
            else:
                prefix = ""
            app_range = f"{prefix}{mo1_i}.{d1_i}~{mo2_i}.{d2_i}"
            app_month = mo1_i
            app_day = d1_i
    else:
        m2 = re.search(
            r"(?:매년\s*)?(?:(\d{2,4})\s*[.\-년]\s*)?(\d{1,2})\s*[.\-월]\s*(\d{1,2})\s*일?\s*(?:까지|마감)",
            first_lines,
        )
        if m2:
            y1, mo1, d1 = m2.groups()
            mo1_i, d1_i = int(mo1), int(d1)
            if 1 <= mo1_i <= 12 and 1 <= d1_i <= 31:
                prefix = f"{y1[-2:]}." if y1 else ("매년 " if "매년" in m2.group(0) else "")
                app_range = f"{prefix}~{mo1_i}.{d1_i}"
                app_month = mo1_i
                app_day = d1_i
        elif re.search(r"상시|수시", first_lines):
            app_range = "상시/수시"

    has_email = bool(re.search(r"이메일|메일|온라인|전자|@", apply_txt))
    has_visit = bool(re.search(r"방문|직접\s*제출|행정실\s*제출", apply_txt))
    if has_email and has_visit:
        apply_method = "방문·이메일"
    elif has_email:
        apply_method = "이메일 접수"
    elif has_visit:
        apply_method = "방문 접수만"
    else:
        apply_method = ""

    next_m = re.search(r"(2027(?:학년도|년)?[^.\n]*?(?:확인\s*필요|예정|마감))", note_txt)
    next_hint = next_m.group(1).strip() if next_m else ""

    ref_m = app_month or post_month
    ref_d = app_day or post_day or 15
    if app_range == "상시/수시":
        bucket = "other"
        sort_key = 9000
    elif ref_m == 12:
        bucket = "12"
        sort_key = 100 + ref_d
    elif ref_m == 1:
        bucket = "1_early" if ref_d <= 15 else "1_late"
        sort_key = 200 + ref_d
    elif ref_m == 2:
        bucket = "2"
        sort_key = 300 + ref_d
    elif ref_m is not None:
        bucket = "other"
        sort_key = 400 + ref_m * 31 + ref_d
    else:
        bucket = "none"
        sort_key = 9999

    return {
        "postDate": post_date,
        "applyRange": app_range,
        "applyMethod": apply_method,
        "bucket": bucket,
        "sortKey": sort_key,
        "nextHint": next_hint,
    }


def parse_school_row(idx, r, coords_cache, open_info, sun_am_names, sheet_colors):
    r = (r + [""] * 12)[:12]
    name_raw, gu_raw, hours, period, url, fee, elig, prio, apply_info, contact, parking, note = [
        c.strip() for c in r
    ]
    name_clean = re.sub(r"\s*\n\s*", " ", name_raw).strip()
    base_name = re.sub(r"\s*\([^)]*\)\s*", "", name_clean).strip()
    tags_in_name = re.findall(r"\(([^)]+)\)", name_clean)
    name_tag = tags_in_name[0].strip() if tags_in_name else ""

    gu_parts = [p.strip() for p in gu_raw.split("\n") if p.strip()]
    gu = gu_parts[0] if gu_parts else ""
    dong = gu_parts[1] if len(gu_parts) > 1 else ""

    if base_name.endswith("초등학교"):
        level = "초"
    elif base_name.endswith("중학교"):
        level = "중"
    elif base_name.endswith("고등학교"):
        level = "고"
    else:
        level = "기타"

    cn = norm_name(base_name)
    coord = coords_cache.get(cn)
    oi = open_info.get(base_name, {})
    address = oi.get("address") or MANUAL_ADDRESSES.get(base_name, "")
    gym_area = oi.get("area", "")
    sheet_color = sheet_colors.get(cn, "#ffffff")

    phone_m = re.search(r"0\d{1,2}-\d{3,4}-\d{4}", contact)
    phone = phone_m.group(0) if phone_m else ""

    full = f"{name_clean}\n{hours}\n{period}\n{elig}\n{note}"
    full_nf = re.sub(r"농구\s*(?:금지|제한)\s*언급\s*없음", "", full)

    is_closed_school = "폐교" in name_clean or "폐교" in period
    is_no_gym = "체육관 대관 없음" in name_clean or "체육관 대관 없음" in period
    is_deadline_closed = "접수마감" in name_clean or "마감" in name_tag
    is_no_notice = (
        "장기 모집 공고 없음" in period
        or "모집 공고 없음" in period
        or (hours == "확인 필요" and "공고 못 찾음" in note)
    )
    is_2027_notice = bool(re.search(r"(?:^|\n)2027\.", period)) or ("2027학년도 접수" in note) or ("접수 중" in note)

    no_bball_patterns = [
        r"배드민턴\s*전용", r"배드민턴·배구만", r"배구·배드민턴만", r"배드민턴만\s*\(농구",
        r"배드민턴\s*외\s*다른\s*종목\s*사용\s*금지", r"배드민턴\s*외.*금지",
        r"농구[·,\s/]*배구\s*불가", r"농구\s*불가", r"농구\s*골대\s*없음",
        r"농구\s*용도\s*(?:신청|사용)\s*불가",
        r"농구[·,\s/]*배구\s*종목\s*제외", r"농구\s*제외", r"농구\s*금지",
        r"체육관\s*대관\s*없음", r"2027년\s*폐교",
    ]
    bball_banned = is_closed_school or is_no_gym or any(re.search(p, full_nf) for p in no_bball_patterns)

    bball_explicit_patterns = [
        r"농구단체만", r"농구단체\s*전용", r"농구\s*가능(?!\s*여부)", r"허가종목[:\s]*농구",
        r"종목에\s*농구\s*명시", r"농구\s*사용\s*명시", r"농구\s*주\d회",
        r"농구\s*1면", r"농구[:\s]+토", r"농구는\s*토", r"농구는\s*하프코트",
        r"배드민턴[·,\s]+농구", r"농구[·,\s]+배드민턴", r"농구는\s*림", r"농구는\s*회원",
        r"농구\s*대관\s*가능",
    ]
    bball_explicit = (not bball_banned) and any(re.search(p, full_nf) for p in bball_explicit_patterns)

    # Clear 4-tier pin status aligned with Google Sheet row colors
    # 1. excluded (시트 빨강행 #ff0000 / 농구 불가 / 마감 / 폐교 / 대관없음)
    # 2. no_notice (시트 주황행 #ff9900 / 장기 모집 공고 없음)
    # 3. bball_ok (시트 흰행 중 농구 가능 명시)
    # 4. has_notice (시트 흰행 일반 공고 확인)
    if sheet_color == "#ff0000" or bball_banned or is_deadline_closed:
        status = "excluded"
    elif sheet_color == "#ff9900" or is_no_notice:
        status = "no_notice"
    elif bball_explicit:
        status = "bball_ok"
    else:
        status = "has_notice"

    # Friendly exclusion reason tag when excluded
    exclude_reason = ""
    if status == "excluded":
        if name_tag:
            exclude_reason = name_tag
        elif re.search(r"농구\s*용도\s*(?:신청|사용)\s*불가", full_nf):
            exclude_reason = "농구 불가"
        elif "체육관 미개방" in note:
            exclude_reason = "체육관 미개방"
        elif sheet_color == "#ff0000":
            exclude_reason = "시트 제외(빨강)"

    slots = parse_time_slots(hours, base_name, sun_am_names)
    schedule = parse_schedule_dates(hours, period, apply_info, note, status)

    # Parking parsing
    p_low = parking
    if any(k in p_low for k in ["주차 불가", "주차장 사용 불가", "주차 금지", "차량 출입 금지", "불가", "해당 없음", "차량 이용 금지", "주차장 미개방"]):
        if any(k in p_low for k in ["안내 없음", "언급 없음", "확인 안 됨", "명시 없음"]):
            park_cat = "unknown"
        elif "정문 주위 주차 금지" in p_low and "주차장 이용" in p_low:
            park_cat = "ok"
        else:
            park_cat = "no"
    elif any(k in p_low for k in ["가능", "무료", "유료", "주차장 이용", "허용", "사전 등록", "15면"]):
        park_cat = "ok"
    else:
        park_cat = "unknown"

    return {
        "id": idx + 1,
        "name": name_clean,
        "baseName": base_name,
        "tag": name_tag,
        "excludeReason": exclude_reason,
        "sheetColor": sheet_color,
        "gu": gu,
        "dong": dong,
        "level": level,
        "lat": coord["lat"] if coord else None,
        "lng": coord["lng"] if coord else None,
        "address": address,
        "gymArea": gym_area,
        "hours": hours,
        "period": period,
        "url": url,
        "fee": fee,
        "elig": elig,
        "prio": prio,
        "apply": apply_info,
        "contact": contact,
        "phone": phone,
        "parking": parking,
        "note": note,
        "status": status,
        "bballExplicit": bball_explicit,
        "bballBanned": bball_banned,
        "is2027": is_2027_notice,
        "slots": slots,
        "schedule": schedule,
        "parkCat": park_cat,
    }


def main():
    offline = "--offline" in sys.argv
    if offline and os.path.exists("data/raw_sheet.json"):
        with open("data/raw_sheet.json", encoding="utf-8") as f:
            raw_rows = json.load(f)["rows"]
    else:
        print("Fetching Google Sheet '공고정리'...")
        csv_rows = fetch_csv(GID_MAIN)
        raw_rows = [r for r in csv_rows[1:] if any(c.strip() for c in r)]
        os.makedirs("data", exist_ok=True)
        with open("data/raw_sheet.json", "w", encoding="utf-8") as f:
            json.dump({"headers": csv_rows[0], "rows": raw_rows}, f, ensure_ascii=False, indent=2)

    open_info = {}
    if os.path.exists("data/open_info.json") and offline:
        with open("data/open_info.json", encoding="utf-8") as f:
            open_info = json.load(f)
    else:
        try:
            open_rows = fetch_csv(GID_OPEN)
            for r in open_rows[1:]:
                if len(r) >= 9:
                    nm = r[1].strip()
                    fac = r[5].strip()
                    if nm not in open_info or ("체육관" in fac or "강당" in fac):
                        open_info[nm] = {"address": r[2].strip(), "facility": fac, "area": r[6].strip()}
            with open("data/open_info.json", "w", encoding="utf-8") as f:
                json.dump(open_info, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[WARN] open_info fetch skipped: {e}")

    sun_am_names = set()
    try:
        sun_rows = fetch_csv(GID_SUN_AM)
        for r in sun_rows[3:]:
            if r and r[0].strip():
                sun_am_names.add(norm_name(r[0]))
    except Exception as e:
        print(f"[WARN] sun_am fetch skipped: {e}")

    sheet_colors = {}
    if os.path.exists("data/sheet_colors.json") and offline:
        with open("data/sheet_colors.json", encoding="utf-8") as f:
            sheet_colors = json.load(f)
    else:
        try:
            sheet_colors = fetch_sheet_colors()
            with open("data/sheet_colors.json", "w", encoding="utf-8") as f:
                json.dump(sheet_colors, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[WARN] sheet_colors fetch skipped: {e}")

    coords_cache = build_coords_cache(raw_rows)
    schools = [
        parse_school_row(i, r, coords_cache, open_info, sun_am_names, sheet_colors)
        for i, r in enumerate(raw_rows)
    ]

    missing_coords = [s["baseName"] for s in schools if s["lat"] is None]
    print(f"Processed {len(schools)} schools (missing coords: {len(missing_coords)})")
    if missing_coords:
        print("Missing:", missing_coords)

    # Save processed JSON for inspection & build
    meta = {
        "updatedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "sheetId": SHEET_ID,
        "gid": GID_MAIN,
        "total": len(schools),
    }
    payload = {"meta": meta, "schools": schools, "sunAmList": sorted(sun_am_names)}

    with open("data/schools_processed.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    subway_data = {"stations": [], "tracks": []}
    if os.path.exists("data/subway_seoul.json"):
        with open("data/subway_seoul.json", encoding="utf-8") as f:
            subway_data = json.load(f)
        # Attach up to 2 nearest subway stations within 1.5km (always at least 1 nearest) to each school
        for s in schools:
            if s["lat"] is None or s["lng"] is None:
                s["nearSubway"] = []
                continue
            dists = []
            for st in subway_data["stations"]:
                d_m = round(dist_km(s["lat"], s["lng"], st["la"], st["ln"]) * 1000)
                dists.append((d_m, st))
            dists.sort(key=lambda x: x[0])
            near = []
            for d_m, st in dists[:2]:
                if not near or d_m <= 1000:
                    near.append({"n": st["n"], "l": st["l"], "d": d_m})
            s["nearSubway"] = near

    payload["subway"] = subway_data

    if os.path.exists("template.html"):
        with open("template.html", encoding="utf-8") as f:
            tpl = f.read()
        json_str = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        out_html = tpl.replace("__EMBEDDED_DATA_JSON__", json_str)
        with open("index.html", "w", encoding="utf-8") as f:
            f.write(out_html)
        print(f"Successfully generated index.html ({len(out_html):,} bytes, subway stations: {len(subway_data['stations'])})")
    else:
        print("template.html not found yet — saved data/schools_processed.json only.")


if __name__ == "__main__":
    main()
