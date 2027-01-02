#!/usr/bin/env python3
"""
서울·성남·용인·군포·의왕·과천 학교 체육관 대관 지도 빌더
(구글 시트 공고정리 + 과천시 + 군포시 + 의왕시 + 성남시 + 용인시 -> 단일 self-contained index.html)

사용법:
  python3 build_map.py              # 캐시된 좌표 + 최신 구글 시트 6개 탭 데이터로 index.html 재생성
  python3 build_map.py --offline    # 로컬 data/ 캐시로 index.html 재생성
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
SHEET_TABS = [
    {"key": "seoul",    "region": "서울",   "name": "공고정리", "gid": "685776717"},
    {"key": "gwacheon", "region": "과천시", "name": "과천시",   "gid": "642505990"},
    {"key": "gunpo",    "region": "군포시", "name": "군포시",   "gid": "506684470"},
    {"key": "uiwang",   "region": "의왕시", "name": "의왕시",   "gid": "1104939608"},
    {"key": "seongnam", "region": "성남시", "name": "성남시",   "gid": "812073906"},
    {"key": "yongin",   "region": "용인시", "name": "용인시",   "gid": "877053080"},
]
GID_SUN_AM = "1013604381"    # 일요일 오전 정리
GID_OPEN = "407884221"       # 개방시설현황 (서울 도로명 주소/면적 보조용)
TOP_PICKS_PATH = "data/top_picks.json"  # 평일 대관 최우선순위 (최고 고려 모음) 문서 데이터

GU_CENTERS = {
    # 서울 25개 자치구
    "강남구": (37.4967, 127.0630), "강동구": (37.5492, 127.1465), "강북구": (37.6396, 127.0257),
    "강서구": (37.5612, 126.8228), "관악구": (37.4654, 126.9438), "광진구": (37.5481, 127.0857),
    "구로구": (37.4954, 126.8581), "금천구": (37.4601, 126.9008), "노원구": (37.6542, 127.0769),
    "도봉구": (37.6688, 127.0318), "동대문구": (37.5838, 127.0507), "동작구": (37.4965, 126.9443),
    "마포구": (37.5623, 126.9083), "서대문구": (37.5791, 126.9368), "서초구": (37.4769, 127.0378),
    "성동구": (37.5506, 127.0409), "성북구": (37.6069, 127.0232), "송파구": (37.5048, 127.1145),
    "양천구": (37.5270, 126.8561), "영등포구": (37.5206, 126.9139), "용산구": (37.5311, 126.9810),
    "은평구": (37.6176, 126.9227), "종로구": (37.5991, 126.9861), "중구": (37.5579, 126.9941),
    "중랑구": (37.5954, 127.0939),
    # 경기도 과천시 · 군포시 · 의왕시 · 성남시 · 용인시
    "과천시": (37.4292, 126.9877),
    "군포시": (37.3616, 126.9352),
    "의왕시": (37.3449, 126.9683),
    "성남시": (37.4200, 127.1267),
    "수정구": (37.4503, 127.1456),
    "중원구": (37.4307, 127.1370),
    "분당구": (37.3827, 127.1189),
    "성남 수정구": (37.4503, 127.1456),
    "성남 중원구": (37.4307, 127.1370),
    "성남 분당구": (37.3827, 127.1189),
    "용인시": (37.2411, 127.1776),
    "수지구": (37.3221, 127.0977),
    "기흥구": (37.2747, 127.1156),
    "처인구": (37.2344, 127.2016),
    "용인 수지구": (37.3221, 127.0977),
    "용인 기흥구": (37.2747, 127.1156),
    "용인 처인구": (37.2344, 127.2016),
}

# 수동 검증 완료 좌표 (OSM 표기 오타/개명/통합학교/신설교)
MANUAL_COORDS = {
    "삼성고등학교": (37.469264, 126.943601),
    "중경고등학교": (37.517403, 126.975489),
    "서울경수초등학교": (37.540353, 127.058332),
    "솔샘고등학교": (37.623735, 127.012307),
    "경수중학교": (37.539300, 127.058250),
    "경일고등학교": (37.543505, 127.048025),
    "공항고등학교": (37.570222, 126.818253),  # 마곡동 이전 캠퍼스
    "과천율목중학교": (37.407820, 126.982880),  # 과천율목초·중 통합 부지 (핀 겹침 방지 35m 오프셋)
    "백운호수중학교": (37.370748, 127.006371),  # 의왕시 백운중앙로 61 (2026 신설교)
    "내손중·고등학교": (37.384777, 126.978411),  # 의왕시 내손순환로 51 (OSM 내손중고등학교)
    "의왕정음학교": (37.392760, 126.988405),    # 의왕시 벌모루길 74 (특수학교)
    # 성남시 (OSM 누락/오타/개명/타지역 동명학교 구분)
    "성남문원중학교": (37.460627, 127.157236),  # 성남시 수정구 논골로 79
    "위례중앙중학교": (37.471685, 127.138038),  # 성남시 수정구 위례순환로 91
    "위례고운초등학교": (37.471192, 127.146061),  # 성남시 수정구 위례순환로 155
    "분당초등학교": (37.378763, 127.129540),    # 성남시 분당구 중앙공원로32번길 20
    "숭신고등학교": (37.449788, 127.169709),    # 성남시 중원구 황송로77번길 34 (OSM 숭신여자고등학교)
    "이우고등학교": (37.352891, 127.090501),    # 성남시 분당구 동막로 287
    "대일초등학교": (37.438453, 127.164221),    # 성남시 중원구 금상로58번길 22 (OSM 오타 '대일초증학교')
    "성남고등학교": (37.433713, 127.147152),    # 성남시 중원구 시민로 61 (OSM 구교명 '성남서고등학교')
    "풍생고등학교": (37.434423, 127.131351),    # 성남시 수정구 산성대로 111
    # 용인시 (OSM 누락/신설교/통합부지/동탄 솔빛초·중 오매칭 보정)
    "용인시:백암초수정분교": (37.185980, 127.360700),           # 처인구 백암면 청강가창로105번길 55-12
    "용인시:백암중학교": (37.165127, 127.368513),               # 처인구 백암면 백원로 519-9
    "용인시:백암고등학교": (37.165420, 127.368750),             # 백암중·고 통합 부지 (35m 오프셋)
    "용인시:용인한국외국어대학교부설고등학교": (37.329783, 127.255132),  # 처인구 모현읍 외대로54번길 50
    "용인시:기흥중학교": (37.258800, 127.096800),               # 기흥구 덕영대로 1947 (하갈동)
    "용인시:진덕고등학교": (37.243000, 127.234000),             # 처인구 고림로186번길 93 (고림동)
    "용인시:처인초등학교": (37.153850, 127.169550),             # 처인구 남사읍 한숲로57번길 17
    "용인시:처인중학교": (37.153550, 127.169850),               # 처인초·중 통합 부지 (35m 오프셋)
    "용인시:용인솔빛초등학교": (37.241110, 127.198181),         # 처인구 낙은로 98 (역북동)
    "용인시:용인솔빛중학교": (37.240810, 127.198420),           # 용인솔빛초·중 통합 부지 (35m 오프셋)
}

# 직접 전화 확인 등으로 시트보다 우선 적용할 상태/메모 오버라이드
MANUAL_STATUS_OVERRIDES = {
    "서울양재초등학교": {
        "status": "excluded",
        "excludeReason": "4월말까지 공사",
        "notePrefix": "⚠ 전화 확인(26.12.30): 4월 말까지 공사로 공고 예정 없음",
    },
}

MANUAL_ADDRESSES = {
    "서일중학교": "서울특별시 서초구 서운로 204",
    "중동중학교": "서울특별시 강남구 일원로 7",
    "광영여자고등학교": "서울특별시 양천구 신월로 205",
    "대일고등학교": "서울특별시 강서구 등촌로35길 45",
    "과천율목초등학교": "경기도 과천시 과천대로2길 37",
    "과천율목중학교": "경기도 과천시 과천대로2길 37",
    "백운호수중학교": "경기도 의왕시 백운중앙로 61",
    "내손중·고등학교": "경기도 의왕시 내손순환로 51",
    "의왕정음학교": "경기도 의왕시 벌모루길 74",
    "성남문원중학교": "경기도 성남시 수정구 논골로 79",
    "위례중앙중학교": "경기도 성남시 수정구 위례순환로 91",
    "위례고운초등학교": "경기도 성남시 수정구 위례순환로 155",
    "분당초등학교": "경기도 성남시 분당구 중앙공원로32번길 20",
    "숭신고등학교": "경기도 성남시 중원구 황송로77번길 34",
    "이우고등학교": "경기도 성남시 분당구 동막로 287",
    "대일초등학교": "경기도 성남시 중원구 금상로58번길 22",
    "성남고등학교": "경기도 성남시 중원구 시민로 61",
    "풍생고등학교": "경기도 성남시 수정구 산성대로 111",
    "용인시:백암초수정분교": "경기도 용인시 처인구 백암면 청강가창로105번길 55-12",
    "용인시:백암중학교": "경기도 용인시 처인구 백암면 백원로 519-9",
    "용인시:백암고등학교": "경기도 용인시 처인구 백암면 백원로 519-9",
    "용인시:용인한국외국어대학교부설고등학교": "경기도 용인시 처인구 모현읍 외대로54번길 50",
    "용인시:기흥중학교": "경기도 용인시 기흥구 덕영대로 1947",
    "용인시:진덕고등학교": "경기도 용인시 처인구 고림로186번길 93",
    "용인시:처인초등학교": "경기도 용인시 처인구 남사읍 한숲로57번길 17",
    "용인시:처인중학교": "경기도 용인시 처인구 남사읍 한숲로57번길 17",
    "용인시:용인솔빛초등학교": "경기도 용인시 처인구 낙은로 98",
    "용인시:용인솔빛중학교": "경기도 용인시 처인구 낙은로 98",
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


def fetch_sheet_colors(gid):
    """Fetch actual row background colors from Google Sheets htmlview for a tab."""
    url = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/htmlview/sheet?headers=false&gid={gid}"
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


def nominatim_lookup(name, gu, region):
    glat, glng = GU_CENTERS.get(gu, (37.5665, 126.9780))
    prefix = "서울" if region == "서울" else f"경기도 {region}"
    for q in (f"{prefix} {gu} {name}", f"{prefix} {name}"):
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


def build_coords_cache(all_entries, cache_path="data/coords_cache.json"):
    cache = {}
    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            cache = json.load(f)

    # Import pre-matched Gunpo/Uiwang/Seongnam/Yongin Overpass results if present
    for extra_file in ("data/ag_osm_matched.json", "data/gu_osm_matched.json", "data/sn_osm_matched.json", "data/yi_osm_matched.json"):
        if os.path.exists(extra_file):
            with open(extra_file, encoding="utf-8") as f:
                matched_map = json.load(f).get("matched", {})
            for k, v in matched_map.items():
                coord_val = {"lat": v["lat"], "lng": v["lng"]}
                if ":" in k:
                    # Preserve region-scoped key so same-name schools (e.g. 서울 vs 용인시 상현중학교) never collide
                    cache[k] = coord_val
                    cn = k.split(":", 1)[1]
                else:
                    cn = k
                if cn not in cache:
                    cache[cn] = coord_val

    # Apply manual verified coords (overrides any auto-matched entry)
    for k, (lat, lng) in MANUAL_COORDS.items():
        coord_val = {"lat": lat, "lng": lng}
        cache[k] = coord_val
        if ":" in k:
            cn = k.split(":", 1)[1]
            # Update bare key too if no other region claimed it, or if it's a Yongin-prefixed unique name
            if cn not in cache or cn.startswith("용인") or cn.startswith("백암") or cn.startswith("처인") or cn.startswith("기흥") or cn.startswith("진덕"):
                cache[cn] = coord_val

    for entry in all_entries:
        region, r = entry[0], entry[1]
        if not r or not r[0].strip():
            continue
        cn = norm_name(r[0])
        rk = f"{region}:{cn}"
        gu = r[1].strip().split("\n")[0].strip() if len(r) > 1 else ""
        if rk in cache or cn in cache:
            continue
        res = nominatim_lookup(cn, gu, region)
        if res:
            cache[rk] = {"lat": res[0], "lng": res[1]}
            if cn not in cache:
                cache[cn] = {"lat": res[0], "lng": res[1]}
        else:
            print(f"[WARN] Could not geocode: {cn} ({region} {gu})")

    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    return cache


def parse_time_ranges(text):
    ranges = []
    for m in re.finditer(r"(\d{1,2})(?::(\d{2}))?\s*[~～-]\s*(\d{1,2})(?::(\d{2}))?", text):
        sh = int(m.group(1)) + (int(m.group(2) or 0) / 60.0)
        eh = int(m.group(3)) + (int(m.group(4) or 0) / 60.0)
        if 4 <= sh <= 23 and 5 <= eh <= 24 and eh > sh:
            ranges.append((sh, eh))
    return ranges


def parse_time_slots(hours, base_name, sun_am_names):
    weekday = weekday_22 = sat_am = sat_pm = sun_am = sun_pm = False
    lines = [ln.strip() for ln in hours.split("\n") if ln.strip()]
    for ln in lines:
        ln_pos = re.sub(r"\([^)]*(?:제외|불가|미개방|없음|휴관|휴무)[^)]*\)", "", ln)
        neg_sat_am = bool(re.search(r"토요일?\s*오전\s*(?:제외|불가|미개방|없음|휴무)", ln))
        neg_sat = bool(re.search(r"(?:^|[\s·,/(])토(?:요일|[·\s]*공휴일)?\s*(?:제외|불가|미개방|없음|휴무)", ln) or re.search(r"토[·\s]*일(?:[·\s]*공휴일)?\s*(?:제외|불가|미개방|없음|휴무)", ln) or re.search(r"화~일[·\s]*공휴일\s*미개방", ln) or re.search(r"평일?[·\s]*토\s*미개방", ln))
        neg_sun = bool(re.search(r"(?:^|[\s·,/(])일(?:요일|[·\s]*공휴일)?\s*(?:제외|불가|미개방|없음|휴무)", ln) or re.search(r"토[·\s]*일(?:[·\s]*공휴일)?\s*(?:제외|불가|미개방|없음|휴무)", ln) or re.search(r"화~일[·\s]*공휴일\s*미개방", ln))
        neg_wk = bool(re.search(r"평일?(?:[·\s]*토|[·\s]*공휴일)?\s*(?:제외|불가|미개방|없음|휴무|칸은\s*비어)", ln))

        clauses = re.split(r"\s*/\s*(?=(?:평일|평\s|월|화|수|목|금|토|일|주말|공휴일))", ln_pos)
        for cl in clauses:
            if re.search(r"(?:확인\s*필요|확인\s*안\s*됨|대관\s*없음|모집\s*없음|개방\s*시간\s*없음|불가|미개방|비어\s*있음|없음|제외|휴관|휴무)", cl):
                parts = [
                    p for p in re.split(r"[,]", cl)
                    if not re.search(r"불가|미개방|비어|없음|제외|휴관|휴무|확인\s*안\s*됨|확인\s*필요", p)
                ]
                cl = " ".join(parts)
            if not cl.strip():
                continue

            has_wk = (not neg_wk) and bool(re.search(r"평일|(?:^|[\s:/·])평(?:\s|:|\d)|매일|월~금|월~목|월~토|월~일|월·|화·|수·|목·|금·|월요일|화요일|수요일|목요일|금요일|(?:^|\s)[월화수목금](?:\s|:|\d|~)", cl))
            has_sat = (not neg_sat) and bool(re.search(r"토|주말|매일|월~토|월~일", cl))
            has_sun = (not neg_sun) and bool(re.search(r"일요일|주말|매일|월~일|토[·,/~\s]*일|공휴일[·\s]*일|(?:^|[\s,(·/])일(?:\s|:|~|·|,|\d|요일|만)", cl))

            ranges = parse_time_ranges(cl)
            # Handle "08:00~일몰 전" style open-ended afternoon ranges
            sunset_m = re.search(r"(\d{1,2})(?::(\d{2}))?\s*[~～-]\s*일몰", cl)
            if sunset_m:
                ranges.append((int(sunset_m.group(1)), 18.0))

            # Handle bare time-range line with no day keyword (e.g. "19:00~22:00 (1일 3시간 이내)")
            if not has_wk and not has_sat and not has_sun and not neg_wk and ranges and re.match(r"^\d{1,2}(?::\d{2})?\s*[~～-]", cl.strip()):
                has_wk = True

            if has_wk:
                weekday = True
                if any(eh >= 22.0 for _, eh in ranges):
                    weekday_22 = True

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
        "weekday22": weekday_22,
        "satAm": sat_am,
        "satPm": sat_pm,
        "sunAm": sun_am,
        "sunPm": sun_pm,
    }


def parse_schedule_dates(hours, period, apply_txt, note_txt, status, schedule_raw="", apply_month_hint=""):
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

    # 1. Notice posting date from dedicated schedule col OR note OR apply_txt
    combined_post = "\n".join(x for x in (schedule_raw, note_txt, apply_txt) if x)
    post_m = re.search(r"(\d{2,4})\.\s*(\d{1,2})(?:\.\s*(\d{1,2}))?\s*(?:공고|안내)?\s*게시", combined_post)
    if not post_m:
        post_m = re.search(r"게시\s*\(?\s*(?:(?:상반기|하반기)\s*)?(\d{2,4})\.\s*(\d{1,2})(?:\.\s*(\d{1,2}))?", combined_post)
    if not post_m:
        # e.g. "2026 상반기는 1.30 공고" or "올해 6.15 게시"
        short_post = re.search(r"(?:올해|2026[^,\n]*?)\s*(\d{1,2})\.\s*(\d{1,2})\s*(?:공고|게시)", note_txt)
        if short_post:
            post_date = f"2026.{int(short_post.group(1))}.{int(short_post.group(2))}"
            post_month = int(short_post.group(1))
            post_day = int(short_post.group(2))
        else:
            post_date = ""
            post_month = None
            post_day = None
    else:
        y = post_m.group(1)
        if len(y) == 2:
            y = "20" + y
        m = int(post_m.group(2))
        d = post_m.group(3) if len(post_m.groups()) >= 3 else None
        post_date = f"{y}.{m}.{int(d)}" if d else f"{y}.{m}월"
        post_month = m
        post_day = int(d) if d else 15

    # 2. Application period from dedicated schedule col + 접수·서류
    app_range = ""
    app_month = None
    app_day = None
    apply_lines = " ".join(apply_txt.split("\n")[:4])
    search_apply = " ".join(x for x in (schedule_raw.replace("\n", " "), apply_lines) if x)

    m1 = re.search(
        r"(?:(\d{2,4})\s*[.\-년]\s*(?=\d{1,2}\s*[.\-월]\s*\d{1,2}))?(\d{1,2})\s*[.\-월]\s*(\d{1,2})\s*일?(?:\([^)]*\))?(?:\s*\d{1,2}(?::\d{2}|시))?\s*[~～-]\s*(?:(\d{2,4})\s*[.\-년]\s*(?=\d{1,2}\s*[.\-월]\s*\d{1,2}))?(?:(\d{1,2})\s*[.\-월]\s*)?(\d{1,2})\s*일?(?:\([^)]*\))?(?:\s*\d{1,2}(?::\d{2}|시))?",
        search_apply,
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
        m_mo = re.search(r"(?:(\d{2,4})\s*[.\-년]\s*)?(\d{1,2})월\s*(초|중순|말)?\s*(?:마감|접수|까지)", search_apply)
        m2 = re.search(
            r"(?:매년\s*)?(?:(\d{2,4})\s*[.\-년]\s*)?(\d{1,2})\s*[.\-월]\s*(\d{1,2})\s*일?\s*(?:까지|마감|부터)",
            search_apply,
        )
        if m2:
            y1, mo1, d1 = m2.groups()
            mo1_i, d1_i = int(mo1), int(d1)
            if 1 <= mo1_i <= 12 and 1 <= d1_i <= 31:
                prefix = f"{y1[-2:]}." if y1 else ("매년 " if "매년" in m2.group(0) else "")
                suffix = "~" if "부터" in m2.group(0) else ""
                lead = "" if "부터" in m2.group(0) else "~"
                app_range = f"{prefix}{lead}{mo1_i}.{d1_i}{suffix}"
                app_month = mo1_i
                app_day = d1_i
        elif m_mo:
            y1, mo1, part = m_mo.groups()
            mo1_i = int(mo1)
            if 1 <= mo1_i <= 12:
                prefix = f"{y1[-2:]}." if y1 else ""
                p_txt = f" {part}" if part else ""
                app_range = f"{prefix}{mo1_i}월{p_txt} 마감"
                app_month = mo1_i
                app_day = 5 if part == "초" else (25 if part == "말" else 15)
        elif re.search(r"상시|수시", search_apply) or re.search(r"수시\s*신청|상시\s*접수", note_txt):
            app_range = "상시/수시"

    apply_pos = re.sub(r"\([^)]*불가[^)]*\)", "", apply_txt)
    has_email = bool(re.search(r"이메일|메일|온라인|구글폼|전자|@|시체육회", apply_pos))
    has_visit = bool(re.search(r"방문|직접\s*제출|행정실\s*제출|인편|교육행정실(?:\s*또는|\s*$)", apply_pos))
    if has_email and has_visit:
        apply_method = "방문·온라인"
    elif has_email:
        apply_method = "온라인·이메일" if "온라인" in apply_txt else "이메일 접수"
    elif has_visit:
        apply_method = "방문 접수만"
    else:
        apply_method = ""

    next_m = re.search(r"((?:2027|올해도|다음\s*공고|다음\s*분기|3~5월분)[^.\n/]*?(?:확인(?:\s*필요)?|예정|예상|마감|올라옴))", note_txt)
    next_hint = next_m.group(1).strip() if next_m else ""
    if apply_month_hint and apply_month_hint != "확인 안 됨" and not re.match(r"^\d{1,2}월\s*\d{1,2}일$", apply_month_hint):
        if not next_hint:
            next_hint = f"정기 접수 시기: {apply_month_hint}"
        elif apply_month_hint not in next_hint:
            next_hint = f"{next_hint} · 정기 접수: {apply_month_hint}"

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


def parse_rental_term(period, note, status):
    """Classify rental duration unit: year (연 대관), half (반기 대관), quarter (분기·단기), unknown."""
    p_clean = period.strip()
    if status == "no_notice" or "장기 모집 공고 없음" in p_clean or "모집 공고 없음" in p_clean or p_clean in ("", "-", "확인 안 됨"):
        return {"key": "unknown", "label": ""}

    # 1. Explicit quarterly keywords in period or clear quarterly recruitment note
    if re.search(r"분기|4분기|3개월\s*단위|1~2월분|3~5월분", p_clean) or re.search(r"분기별|분기\s*모집|분기\s*공고|3~5월분\s*공고|4분기\s*공고", note):
        return {"key": "quarter", "label": "분기 대관"}

    # 2. Explicit semi-annual keywords (excluding "(6개월 이상 장기사용)" on 1-year periods)
    if re.search(r"반기|상반기|하반기|상·하반기|6개월\s*단위|상반기\s*3~8월|하반기\s*9~2월", p_clean) or re.search(r"반기\s*단위|상·하반기\s*모집", note):
        return {"key": "half", "label": "반기 대관"}

    # 3. Parse actual month span in period (supports 2026.3.1~2027.2.28, 2026.4월)~2027.2.28, 2026.6월~12.27)
    m = re.search(r"(202\d)\.\s*(\d{1,2})(?:월|\.\s*\d{1,2})?\)?\s*[~～-]\s*(?:(202\d)\.\s*)?(\d{1,2})", p_clean)
    if m:
        y1, mo1, y2, mo2 = int(m.group(1)), int(m.group(2)), int(m.group(3) or m.group(1)), int(m.group(4))
        months = (y2 - y1) * 12 + (mo2 - mo1) + 1
        if months >= 9:
            return {"key": "year", "label": "연 대관"}
        elif 5 <= months <= 8:
            return {"key": "half", "label": "반기 대관"}
        elif 1 <= months <= 4:
            if "겨울방학 공사" in p_clean or "12월 공사" in p_clean or "공사로 불가" in note or "겨울방학 공사" in note or "석면공사" in note:
                return {"key": "half", "label": "반기 대관"}
            return {"key": "quarter", "label": "분기·단기"}

    # 4. Fallback wording in period
    if re.search(r"연간|연중|1년|12개월|매년|202\d학년도(?!\s*하반기|\s*상반기)", p_clean):
        return {"key": "year", "label": "연 대관"}
    if re.search(r"6개월", p_clean) and "이상" not in p_clean:
        return {"key": "half", "label": "반기 대관"}
    if re.search(r"일시사용|단기|3개월", p_clean):
        return {"key": "quarter", "label": "분기·단기"}

    return {"key": "unknown", "label": ""}


def extract_row_fields(r, headers=None):
    """Support both 12-col tabs (서울·과천·군포·의왕) and 14-col tabs (성남시)."""
    hdrs = [h.strip() for h in (headers or [])]
    is_14col = any("공고 게시일" in h for h in hdrs) or (
        len(r) >= 13 and not (r[4].strip() if len(r) > 4 else "").startswith("http")
    )
    if is_14col:
        c = [x.strip() for x in (r + [""] * 14)[:14]]
        return (
            c[0], c[1], c[2], c[3], c[5], c[6], c[7], c[8], c[9], c[10], c[11], c[12],
            c[4], c[13],
        )
    c = [x.strip() for x in (r + [""] * 12)[:12]]
    return (
        c[0], c[1], c[2], c[3], c[4], c[5], c[6], c[7], c[8], c[9], c[10], c[11],
        "", "",
    )


def parse_school_row(idx, region, r, coords_cache, open_info, sun_am_names, sheet_colors, headers=None):
    (
        name_raw, gu_raw, hours, period, url, fee, elig, prio, apply_info, contact, parking, note,
        schedule_raw, apply_month_hint,
    ) = extract_row_fields(r, headers)
    name_clean = re.sub(r"\s*\n\s*", " ", name_raw).strip()
    base_name = re.sub(r"\s*\([^)]*\)\s*", "", name_clean).strip()
    tags_in_name = re.findall(r"\(([^)]+)\)", name_clean)
    name_tag = tags_in_name[0].strip() if tags_in_name else ""

    gu_parts = [p.strip() for p in gu_raw.split("\n") if p.strip()]
    gu_base = gu_parts[0] if gu_parts else region
    dong = gu_parts[1] if len(gu_parts) > 1 else ""
    if "확인 안 됨" in dong:
        dong = ""

    # Display gu cleanly across regions
    if region == "성남시":
        m_sn = re.match(r"^(분당구|수정구|중원구)(?:\s+(.+))?$", dong)
        if m_sn:
            gu = f"성남 {m_sn.group(1)}"
            dong = (m_sn.group(2) or "").strip()
        elif gu_base in ("분당구", "수정구", "중원구"):
            gu = f"성남 {gu_base}"
        else:
            gu = gu_base
    elif region == "용인시":
        m_yi = re.match(r"^(수지구|기흥구|처인구)(?:\s+(.+))?$", dong)
        if m_yi:
            gu = f"용인 {m_yi.group(1)}"
            dong = (m_yi.group(2) or "").strip()
        elif gu_base in ("수지구", "기흥구", "처인구"):
            gu = f"용인 {gu_base}"
        else:
            gu = gu_base
    elif region == "안양시" and not gu_base.startswith("안양"):
        gu = f"안양 {gu_base}"
    else:
        gu = gu_base

    if base_name.endswith("초등학교") or ("초" in base_name and base_name.endswith("분교")):
        level = "초"
    elif base_name.endswith("중학교"):
        level = "중"
    elif base_name.endswith("고등학교"):
        level = "고"
    elif base_name.endswith("학교"):
        level = "특수"
    else:
        level = "기타"

    cn = norm_name(base_name)
    rk = f"{region}:{cn}"
    coord = coords_cache.get(rk) or coords_cache.get(cn)
    oi = open_info.get(base_name, {}) if region == "서울" else {}
    address = oi.get("address") or MANUAL_ADDRESSES.get(f"{region}:{base_name}") or MANUAL_ADDRESSES.get(base_name, "")
    gym_area = oi.get("area", "")
    sheet_color = sheet_colors.get(f"{region}:{cn}") or sheet_colors.get(cn, "#ffffff")

    phone_m = re.search(r"0\d{1,2}-\d{3,4}-\d{4}", contact)
    phone = phone_m.group(0) if phone_m else ""
    clean_url = url if url.startswith("http") else ""

    full = f"{name_clean}\n{hours}\n{period}\n{elig}\n{note}"
    full_nf = re.sub(r"농구\s*(?:금지|제한)\s*언급\s*없음", "", full)

    is_closed_school = "폐교" in name_clean or "폐교" in period
    is_no_gym = (
        "체육관 대관 없음" in name_clean
        or "체육관 대관 없음" in period
        or "체육관 미개방" in hours
        or "체육관 장기 모집 없음" in hours
        or "체육관 개방 시간 없음" in hours
    )
    is_deadline_closed = "접수마감" in name_clean or "마감" in name_tag
    is_no_notice = (
        "장기 모집 공고 없음" in period
        or "모집 공고 없음" in period
        or "장기 모집 공고 못 찾음" in note
        or "장기대관 공고 확인 안 됨" in note
        or "모집 공고를 찾지 못함" in note
        or "게시판 확인 못함" in note
        or (hours == "확인 필요" and "공고 못 찾음" in note)
    )
    is_2027_notice = (
        bool(re.search(r"(?:^|\n)2027(?:\.|년\s*\()", period))
        or ("2027학년도 접수" in note)
        or ("2027년 신청 안내" in note)
        or ("접수 중" in note)
    )

    # Note: 갈뫼중학교 has weekend pilot badminton-only but weekday basketball inquiry-possible (sheet white row)
    is_partial_bball_ok = "평일 농구 가능 여부" in note
    no_bball_patterns = [
        r"배드민턴\s*전용", r"배드민턴·배구만", r"배구·배드민턴만", r"배드민턴만\s*\(농구",
        r"배드민턴\s*외\s*다른\s*종목\s*사용\s*금지", r"배드민턴\s*외.*금지",
        r"농구[·,\s/]*배구\s*(?:사용허가\s*)?불가", r"농구\s*불가", r"농구\s*골대\s*없음",
        r"농구\s*용도\s*(?:신청|사용)\s*불가",
        r"농구[·,\s/]*배구\s*종목\s*제외", r"농구[·,\s/]*배구[^.\n]*제외", r"농구\s*제외", r"농구\s*금지",
        r"마루바닥이\s*아니", r"마루바닥\s*아님",
        r"체육관\s*대관\s*없음", r"2027년\s*폐교",
    ]
    bball_banned = is_closed_school or is_no_gym or ((not is_partial_bball_ok) and any(re.search(p, full_nf) for p in no_bball_patterns))

    bball_explicit_patterns = [
        r"농구단체만", r"농구단체\s*전용", r"농구\s*가능(?!\s*여부|한지)", r"허가종목[:\s]*농구",
        r"종목에\s*농구\s*명시", r"농구\s*사용\s*명시", r"농구\s*사용\s*중", r"농구\s*주\d회",
        r"농구\s*1면", r"농구[:\s]+토", r"농구는\s*토", r"농구는\s*하프코트",
        r"배드민턴[·,\s]+농구", r"농구[·,\s]+배드민턴", r"농구는\s*림", r"농구는\s*회원",
        r"농구\s*대관\s*가능", r"농구\s*동호회", r"농구팀\s*사용",
    ]
    bball_explicit = (not bball_banned) and any(re.search(p, full_nf) for p in bball_explicit_patterns)

    # Clear 4-tier pin status aligned with Google Sheet row colors
    if sheet_color == "#ff0000" or bball_banned or is_deadline_closed:
        status = "excluded"
    elif sheet_color == "#ff9900" or is_no_notice:
        status = "no_notice"
    elif bball_explicit:
        status = "bball_ok"
    else:
        status = "has_notice"

    exclude_reason = ""
    if status == "excluded":
        if name_tag:
            exclude_reason = name_tag
        elif "체육관 미개방" in hours or "체육관 미개방" in note:
            exclude_reason = "체육관 미개방"
        elif "체육관 대관 없음" in hours or "체육관 장기 모집 없음" in hours or "체육관 개방 시간 없음" in hours:
            exclude_reason = "체육관 대관 없음"
        elif "장기대여 불가" in note:
            exclude_reason = "장기대여 불가"
        elif re.search(r"마루바닥이\s*아니|마루바닥\s*아님", full_nf):
            exclude_reason = "마루바닥 아님"
        elif re.search(r"농구\s*용도\s*(?:신청|사용)\s*불가|농구[·,\s/]*배구\s*(?:사용허가\s*)?불가|농구\s*불가|농구\s*골대\s*없음|배드민턴\s*단체만|농구\s*제외|농구[·,\s/]*배구[^.\n]*제외", full_nf):
            exclude_reason = "농구 불가"
        elif re.search(r"(?:상반기|하반기|\d~\d월분|접수)\s*마감", note):
            exclude_reason = re.search(r"(?:상반기|하반기|\d~\d월분|접수)\s*마감", note).group(0)
        elif sheet_color == "#ff0000":
            exclude_reason = "시트 제외(빨강)"

    # Apply manual call-verified status overrides (takes priority over sheet default)
    ov = MANUAL_STATUS_OVERRIDES.get(cn)
    if ov:
        if ov.get("status"):
            status = ov["status"]
        if ov.get("excludeReason"):
            exclude_reason = ov["excludeReason"]
        if ov.get("notePrefix") and ov["notePrefix"] not in note:
            note = f"{ov['notePrefix']}\n{note}" if note else ov["notePrefix"]

    slots = parse_time_slots(hours, base_name, sun_am_names)
    schedule = parse_schedule_dates(hours, period, apply_info, note, status, schedule_raw, apply_month_hint)
    term = parse_rental_term(period, note, status)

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
        "region": region,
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
        "url": clean_url,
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
        "term": term,
        "parkCat": park_cat,
    }


def load_top_picks(path=TOP_PICKS_PATH):
    """Load curated top-consideration schools ('최고 고려 모음') extracted from the Google Doc."""
    if not os.path.exists(path):
        return None, {}
    with open(path, encoding="utf-8") as f:
        doc = json.load(f)
    by_name = {}
    for item in doc.get("items", []):
        key = norm_name(item.get("baseName", ""))
        if key:
            by_name[key] = item
    meta = {
        "docId": doc.get("docId", ""),
        "docUrl": doc.get("docUrl", ""),
        "title": doc.get("title", "최고 고려 모음"),
        "heading": doc.get("heading", ""),
        "criteria": doc.get("criteria", []),
        "groups": doc.get("groups", []),
        "total": len(doc.get("items", [])),
    }
    return meta, by_name


def main():
    offline = "--offline" in sys.argv
    os.makedirs("data", exist_ok=True)

    all_entries = []  # list of (region, row, headers)
    sheet_colors = {}

    if offline and os.path.exists("data/raw_tabs.json"):
        with open("data/raw_tabs.json", encoding="utf-8") as f:
            tabs_cache = json.load(f)
        for t in SHEET_TABS:
            hdrs = tabs_cache.get(f"{t['key']}_headers", [])
            for r in tabs_cache.get(t["key"], []):
                all_entries.append((t["region"], r, hdrs))
        if os.path.exists("data/sheet_colors.json"):
            with open("data/sheet_colors.json", encoding="utf-8") as f:
                sheet_colors = json.load(f)
    else:
        tabs_cache = {}
        for t in SHEET_TABS:
            print(f"Fetching tab '{t['name']}' (gid={t['gid']})...")
            csv_rows = fetch_csv(t["gid"])
            hdrs = csv_rows[0] if csv_rows else []
            rows = [r for r in csv_rows[1:] if any(c.strip() for c in r)]
            tabs_cache[f"{t['key']}_headers"] = hdrs
            tabs_cache[t["key"]] = rows
            for r in rows:
                all_entries.append((t["region"], r, hdrs))
            try:
                t_colors = fetch_sheet_colors(t["gid"])
                for k, v in t_colors.items():
                    sheet_colors[f"{t['region']}:{k}"] = v
                    sheet_colors[k] = v
            except Exception as e:
                print(f"[WARN] color fetch skipped for {t['name']}: {e}")
        with open("data/raw_tabs.json", "w", encoding="utf-8") as f:
            json.dump(tabs_cache, f, ensure_ascii=False, indent=2)
        with open("data/sheet_colors.json", "w", encoding="utf-8") as f:
            json.dump(sheet_colors, f, ensure_ascii=False, indent=2)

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

    coords_cache = build_coords_cache(all_entries)
    schools = [
        parse_school_row(i, region, r, coords_cache, open_info, sun_am_names, sheet_colors, hdrs)
        for i, (region, r, hdrs) in enumerate(all_entries)
    ]

    top_picks_meta, top_picks_by_name = load_top_picks()
    matched_tp = set()
    for s in schools:
        cn = norm_name(s["baseName"])
        tp = top_picks_by_name.get(cn)
        s["topPick"] = tp
        if tp:
            matched_tp.add(cn)
    if top_picks_meta:
        unmatched_tp = [v["baseName"] for k, v in top_picks_by_name.items() if k not in matched_tp]
        print(f"Top picks matched: {len(matched_tp)} / {top_picks_meta['total']}")
        if unmatched_tp:
            print("[WARN] Unmatched top picks:", unmatched_tp)

    missing_coords = [s["baseName"] for s in schools if s["lat"] is None]
    region_counts = {}
    status_counts = {}
    for s in schools:
        region_counts[s["region"]] = region_counts.get(s["region"], 0) + 1
        status_counts[s["status"]] = status_counts.get(s["status"], 0) + 1
    print(f"Processed {len(schools)} schools (missing coords: {len(missing_coords)})")
    print("By region:", region_counts)
    print("By status:", status_counts)
    if missing_coords:
        print("Missing:", missing_coords)

    meta = {
        "updatedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "sheetId": SHEET_ID,
        "tabs": SHEET_TABS,
        "total": len(schools),
    }
    payload = {
        "meta": meta,
        "schools": schools,
        "sunAmList": sorted(sun_am_names),
        "topPicksMeta": top_picks_meta,
    }

    subway_data = {"stations": [], "tracks": []}
    if os.path.exists("data/subway_seoul.json"):
        with open("data/subway_seoul.json", encoding="utf-8") as f:
            subway_data = json.load(f)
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

    with open("data/schools_processed.json", "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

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
