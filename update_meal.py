import glob
import json
import os
import re
import urllib.request
from datetime import datetime, timedelta, timezone
import pandas as pd

NEIS_API_KEY = os.environ["NEIS_API_KEY"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
OFFICE_CODE = "J10"
SCHOOL_CODE = "7530184"

# 한국 시간(KST) 기준 '내일' 날짜 (전날 밤 23:30 실행용)
KST = timezone(timedelta(hours=9))
now_kst = datetime.now(KST)
# 밤 23:30 이후에 실행되면 '내일' 날짜로 계산, 그 외(새벽/낮 수동 실행 등)에는 '오늘' 날짜로 계산
if now_kst.hour >= 23:
    today = now_kst + timedelta(days=1)
else:
    today = now_kst
today_str = today.strftime("%Y%m%d")
display_date = today.strftime("%Y년 %m월 %d일")
current_month = today.month

def excel_date_to_str(val):
    if pd.isna(val):
        return None
    if isinstance(val, (int, float)):
        dt = datetime(1899, 12, 30) + timedelta(days=int(val))
        return dt.strftime("%Y%m%d")
    if isinstance(val, datetime):
        return val.strftime("%Y%m%d")
    s = str(val).strip()
    if re.match(r"^\d{8}$", s):
        return s
    return None


def parse_menu_text(raw_menu, meal_type="중식"):
    if pd.isna(raw_menu):
        return ""
    text = str(raw_menu).strip()
    items = re.split(r"\s{2,}|\n+", text)
    cleaned = [item.strip() for item in items if item.strip()]

    # 조식일 때 '시리얼'이 나오는 항목부터 그 아래는 모두 제외
    if meal_type == "조식":
        filtered = []
        for item in cleaned:
            if "시리얼" in item:
                break
            filtered.append(item)
        return "\n".join(filtered)

    return "\n".join(cleaned)


def parse_calorie(raw_kcal):
    if pd.isna(raw_kcal):
        return ""
    first = str(raw_kcal).strip().split("/")[0].strip()
    try:
        return f"{float(first):.1f} Kcal"
    except ValueError:
        return str(raw_kcal).strip()


def find_target_xlsx():
    # excel 폴더 안의 xlsx 파일 검색
    xlsx_files = sorted(glob.glob("diets/*.xlsx"))
    for f in xlsx_files:
        if f"{current_month}월" in f:
            return f
    return xlsx_files[0] if xlsx_files else None


def fetch_excel_meals(target_date):
    result = {
        "조식": {"hasMeal": False, "menu": "오늘의 조식이 없습니다.", "calorie": "", "popularMenus": []},
        "석식": {"hasMeal": False, "menu": "오늘의 석식이 없습니다.", "calorie": "", "popularMenus": []},
    }
    filepath = find_target_xlsx()
    if not filepath:
        print("xlsx 파일을 찾을 수 없습니다.")
        return result

    print(f"엑셀 파일 읽는 중: {filepath}")
    xls = pd.ExcelFile(filepath)

    for sheet in xls.sheet_names:
        meal_type = "조식" if "조" in sheet else ("석식" if "석" in sheet else None)
        if not meal_type:
            continue

        df = pd.read_excel(filepath, sheet_name=sheet, header=None)
        for r in range(len(df)):
            label = str(df.iat[r, 1]) if pd.notna(df.iat[r, 1]) else ""
            if "일" in label and "자" in label:
                # 월(2), 화(4), 수(6), 목(8), 금(10) 열 확인
                for c in range(2, 12, 2):
                    if c >= df.shape[1]:
                        continue
                    d_str = excel_date_to_str(df.iat[r, c])
                    if d_str == target_date:
                        menu_raw = df.iat[r + 1, c] if r + 1 < len(df) else None
                        kcal_raw = None
                        for offset in range(2, 6):
                            if r + offset < len(df):
                                row_lbl = str(df.iat[r + offset, 0]) if pd.notna(df.iat[r + offset, 0]) else ""
                                if "열량" in row_lbl:
                                    kcal_raw = df.iat[r + offset, c]
                                    break
                        menu_clean = parse_menu_text(menu_raw, meal_type=meal_type)
                        if menu_clean:
                            result[meal_type] = {
                                "hasMeal": True,
                                "menu": menu_clean,
                                "calorie": parse_calorie(kcal_raw),
                                "popularMenus": [],
                            }
    return result


def fetch_popular_menus(menu_text):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={GEMINI_API_KEY}"
    prompt = f"""아래 학교 급식 메뉴 중에서 한국 고등학생들이 굉장히 좋아할 만한 인기 메뉴를 5개 이하로 골라줘.
메뉴 이름 뒤에 붙은 알레르기 번호(1.2.5 등)는 제외하고, 정확한 메뉴 이름만 쉼표(,)로 구분해서 답해줘.
다른 설명이나 문장은 절대 쓰지 마.

메뉴:
{menu_text}"""
    payload = json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            data = json.loads(res.read().decode("utf-8"))
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return [item.strip() for item in text.split(",") if item.strip()]
    except Exception as e:
        print("Gemini 호출 실패:", e)
        return []


def fetch_neis_lunch(target_date):
    url = (
        f"https://open.neis.go.kr/hub/mealServiceDietInfo"
        f"?KEY={NEIS_API_KEY}&Type=json&pIndex=1&pSize=10"
        f"&ATPT_OFCDC_SC_CODE={OFFICE_CODE}&SD_SCHUL_CODE={SCHOOL_CODE}&MLSV_YMD={target_date}"
    )
    try:
        with urllib.request.urlopen(url, timeout=15) as res:
            data = json.loads(res.read().decode("utf-8"))
        rows = data["mealServiceDietInfo"][1]["row"]
        lunch = next((r for r in rows if r.get("MMEAL_SC_NM") == "중식"), rows[0])
        menu = lunch["DDISH_NM"].replace("<br/>", "\n")
        calorie = lunch.get("CAL_INFO", "")
        return {
            "hasMeal": True,
            "menu": menu,
            "calorie": calorie,
            "popularMenus": fetch_popular_menus(menu),
        }
    except Exception:
        return {"hasMeal": False, "menu": "오늘의 중식이 없습니다.", "calorie": "", "popularMenus": []}


# 기준 날짜(today)가 속한 주의 월요일 계산 (월=0, ..., 일=6)
monday = today - timedelta(days=today.weekday())
weekdays_kr = ["월", "화", "수", "목", "금"]

weekly_data = []
for i in range(5):
    target_dt = monday + timedelta(days=i)
    d_str = target_dt.strftime("%Y%m%d")
    d_display = target_dt.strftime("%m/%d") + f" ({weekdays_kr[i]})"

    day_meals = fetch_excel_meals(d_str)
    day_meals["중식"] = fetch_neis_lunch(d_str)

    # 조식·석식에도 AI 인기 메뉴 하이라이트 적용
    for meal_key in ["조식", "석식"]:
        if day_meals[meal_key]["hasMeal"]:
            day_meals[meal_key]["popularMenus"] = fetch_popular_menus(day_meals[meal_key]["menu"])

    weekly_data.append({
        "date": d_str,
        "label": d_display,
        "dayOfWeek": weekdays_kr[i],
        "meals": day_meals,
    })

# 1. 주간 식단 저장
weekly_result = {
    "updatedDate": today_str,
    "weekRange": f"{monday.strftime('%m/%d')} ~ {(monday + timedelta(days=4)).strftime('%m/%d')}",
    "days": weekly_data,
}
with open("weekly_meal.json", "w", encoding="utf-8") as f:
    json.dump(weekly_result, f, ensure_ascii=False, indent=2)

# 2. 기존 today_meal.json도 유지 (오늘이 주말이면 금요일 데이터 제외/없음 처리)
today_entry = next((d for d in weekly_data if d["date"] == today_str), None)
today_result = {
    "date": today_str,
    "displayDate": display_date,
    "meals": today_entry["meals"] if today_entry else {
        "조식": {"hasMeal": False, "menu": "오늘의 조식이 없습니다.", "calorie": "", "popularMenus": []},
        "중식": {"hasMeal": False, "menu": "오늘의 중식이 없습니다.", "calorie": "", "popularMenus": []},
        "석식": {"hasMeal": False, "menu": "오늘의 석식이 없습니다.", "calorie": "", "popularMenus": []},
    },
}
with open("today_meal.json", "w", encoding="utf-8") as f:
    json.dump(today_result, f, ensure_ascii=False, indent=2)

print("주간/일간 저장 완료:", weekly_result["weekRange"])
