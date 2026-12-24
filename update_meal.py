import json
import os
from datetime import datetime, timedelta, timezone
import urllib.request
import urllib.error

NEIS_API_KEY = os.environ["NEIS_API_KEY"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
OFFICE_CODE = "J10"
SCHOOL_CODE = "7530184"

# 한국 시간(KST) 기준 오늘 날짜
KST = timezone(timedelta(hours=9))
today = datetime.now(KST)
today_str = today.strftime("%Y%m%d")
display_date = today.strftime("%Y년 %m월 %d일")

def fetch_neis_meal():
    url = (
        f"https://open.neis.go.kr/hub/mealServiceDietInfo"
        f"?KEY={NEIS_API_KEY}&Type=json&pIndex=1&pSize=10"
        f"&ATPT_OFCDC_SC_CODE={OFFICE_CODE}&SD_SCHUL_CODE={SCHOOL_CODE}&MLSV_YMD={today_str}"
    )
    with urllib.request.urlopen(url, timeout=15) as res:
        data = json.loads(res.read().decode("utf-8"))
    try:
        rows = data["mealServiceDietInfo"][1]["row"]
        lunch = next((r for r in rows if r.get("MMEAL_SC_NM") == "중식"), rows[0])
        menu = lunch["DDISH_NM"].replace("<br/>", "\n")
        calorie = lunch.get("CAL_INFO", "")
        return menu, calorie
    except (KeyError, IndexError):
        return None, ""

def fetch_popular_menus(menu_text):
    # 프로젝트에서 정상 작동 확인된 모델명으로 필요 시 수정하세요
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.5-flash-lite:generateContent?key={GEMINI_API_KEY}"
    prompt = f"""아래 학교 급식 메뉴 중에서 한국 고등학생들이 좋아할 만한 인기 메뉴를 골라줘.
메뉴 이름 뒤에 붙은 알레르기 번호(1.2.5 등)는 제외하고, 정확한 메뉴 이름만 쉼표(,)로 구분해서 답해줘.
다른 설명이나 문장은 절대 쓰지 마.

메뉴:
{menu_text}"""
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}]
    }).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as res:
            data = json.loads(res.read().decode("utf-8"))
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        return [item.strip() for item in text.split(",") if item.strip()]
    except Exception as e:
        print("Gemini 호출 실패:", e)
        return []

menu, calorie = fetch_neis_meal()
if menu:
    popular = fetch_popular_menus(menu)
    result = {
        "date": today_str,
        "displayDate": display_date,
        "hasMeal": True,
        "menu": menu,
        "calorie": calorie,
        "popularMenus": popular,
    }
else:
    result = {
        "date": today_str,
        "displayDate": display_date,
        "hasMeal": False,
        "menu": "오늘은 급식이 없습니다.",
        "calorie": "",
        "popularMenus": [],
    }

with open("today_meal.json", "w", encoding="utf-8") as f:
    json.dump(result, f, ensure_ascii=False, indent=2)
print("저장 완료:", result)
