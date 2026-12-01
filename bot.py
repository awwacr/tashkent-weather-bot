import os
import re
import sys
import html
import json
import random
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
CHAT_ID = os.getenv("CHAT_ID", "")
WEBAPP_URL = os.getenv("WEBAPP_URL", "")

DATA_PATH = os.path.join("docs", "data.json")
TASHKENT_TZ = ZoneInfo("Asia/Tashkent")

session = requests.Session()
headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest"
}
session.headers.update(headers)

retries = Retry(total=4, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
session.mount('https://', HTTPAdapter(max_retries=retries))

WMO_CODES = {
    0: "ясно ☀️", 1: "преимущественно ясно 🌤", 2: "переменная облачность ⛅", 3: "пасмурно ☁️",
    45: "туман 🌫", 48: "густой туман 🌫", 51: "небольшая морось 🌦", 53: "морось 🌧",
    55: "плотная морось 🌧", 61: "небольшой дождь 🌦", 63: "дождь 🌧", 65: "сильный ливень 🌧🌧",
    71: "небольшой снег 🌨", 73: "снег 🌨", 75: "сильный снегопад ❄️", 80: "ливень 🌧",
    81: "сильный ливень 🌧", 82: "шквальный ливень ⛈", 95: "гроза ⛈", 96: "гроза с градом ⛈",
    99: "сильная гроза с градом ⛈",
}

METNO_SYMBOLS = {
    "clearsky": "ясно ☀️",
    "fair": "малооблачно 🌤",
    "partlycloudy": "переменная облачность ⛅",
    "cloudy": "пасмурно ☁️",
    "fog": "туман 🌫",
    "lightrain": "небольшой дождь 🌦",
    "lightrainshowers": "небольшой дождь 🌦",
    "rain": "дождь 🌧",
    "rainshowers": "ливень 🌧",
    "heavyrain": "сильный дождь 🌧🌧",
    "heavyrainshowers": "сильный ливень 🌧🌧",
    "lightsleet": "небольшой мокрый снег 🌨",
    "lightsleetshowers": "мокрый снег 🌨",
    "sleet": "мокрый снег 🌨",
    "sleetshowers": "мокрый снег 🌨",
    "heavysleet": "сильный мокрый снег 🌨",
    "heavysleetshowers": "сильный мокрый снег 🌨",
    "lightsnow": "небольшой снег 🌨",
    "lightsnowshowers": "небольшой снег 🌨",
    "snow": "снег 🌨",
    "snowshowers": "снег 🌨",
    "heavysnow": "сильный снегопад ❄️",
    "heavysnowshowers": "сильный снегопад ❄️",
}

def fmt_t(val):
    t = round(val)
    return f"+{t}" if t > 0 else str(t)

def describe_wmo(code):
    return WMO_CODES.get(code, "облачно ⛅")

def describe_metno(symbol_code):
    if not symbol_code:
        return "облачно ⛅"
    if "thunder" in symbol_code:
        return "гроза ⛈"
    base = re.sub(r"_(day|night|polartwilight)$", "", symbol_code)
    return METNO_SYMBOLS.get(base, "облачно ⛅")

def analyze_period(hours_indices, hourly_data):
    temps = [hourly_data["temperature_2m"][i] for i in hours_indices]
    codes = [hourly_data["weather_code"][i] for i in hours_indices]
    precips = [hourly_data.get("precipitation_probability", [0]*24)[i] for i in hours_indices]

    min_t, max_t = round(min(temps)), round(max(temps))
    temp_str = f"{fmt_t(min_t)}°C" if min_t == max_t else f"{fmt_t(min_t)}°...{fmt_t(max_t)}°C"

    rain_codes = [c for c in codes if c in [51, 53, 55, 61, 63, 65, 71, 73, 75, 80, 81, 82, 95, 96, 99]]
    max_precip = max(precips) if precips else 0

    if rain_codes:
        w_desc = describe_wmo(max(rain_codes))
        if max_precip > 20:
            w_desc += f" (вероятность {max_precip}%)"
    else:
        most_common = max(set(codes), key=codes.count)
        w_desc = describe_wmo(most_common)

    return temp_str, w_desc

def get_ecmwf_open_meteo():
    """Модель ECMWF IFS (намного точнее стандартной для Центральной Азии)."""
    url = (
        "https://api.open-meteo.com/v1/forecast"
        "?latitude=41.2995&longitude=69.2401"
        "&current=temperature_2m,weather_code"
        "&hourly=temperature_2m,weather_code,precipitation_probability"
        "&daily=temperature_2m_max,temperature_2m_min"
        "&models=ecmwf_ifs025"
        "&timezone=Asia/Tashkent&forecast_days=1"
    )
    try:
        res = session.get(url, timeout=15)
        if res.status_code == 200:
            return res.json()
    except Exception as e:
        print(f"Open-Meteo ECMWF error: {e}")
    return None

def get_metno_weather():
    """Официальный API MET Norway (Yr.no) — без ключа, на базе ECMWF, с учётом высоты Ташкента."""
    url = "https://api.met.no/weatherapi/locationforecast/2.0/compact"
    params = {"lat": "41.2995", "lon": "69.2401", "altitude": "455"}
    met_headers = {
        "User-Agent": "TashkentDailyBot/1.0 (https://github.com/awwacr/tashkent-weather-bot)",
        "Accept": "application/json"
    }
    try:
        res = requests.get(url, params=params, headers=met_headers, timeout=15)
        if res.status_code != 200:
            print(f"MET Norway HTTP {res.status_code}")
            return None

        ts_list = res.json().get("properties", {}).get("timeseries", [])
        if not ts_list:
            return None

        now_local = datetime.now(TASHKENT_TZ)
        today_date = now_local.date()

        # Берём ближайший к текущему моменту слот для "сейчас"
        cur_item = ts_list[0]
        cur_temp = cur_item["data"]["instant"]["details"]["air_temperature"]
        cur_sym = (
            cur_item["data"].get("next_1_hours", {}).get("summary", {}).get("symbol_code")
            or cur_item["data"].get("next_6_hours", {}).get("summary", {}).get("symbol_code")
        )

        # Собираем часы за сегодняшний день по Ташкенту
        today_hours = {}
        for item in ts_list:
            dt_utc = datetime.fromisoformat(item["time"].replace("Z", "+00:00"))
            dt_loc = dt_utc.astimezone(TASHKENT_TZ)
            if dt_loc.date() == today_date:
                details = item["data"]["instant"]["details"]
                next1 = item["data"].get("next_1_hours", {})
                next6 = item["data"].get("next_6_hours", {})
                sym = next1.get("summary", {}).get("symbol_code") or next6.get("summary", {}).get("symbol_code")
                precip_mm = next1.get("details", {}).get("precipitation_amount", 0.0)
                today_hours[dt_loc.hour] = {
                    "temp": float(details["air_temperature"]),
                    "symbol": sym,
                    "precip_mm": float(precip_mm or 0.0),
                }

        if not today_hours:
            return None

        return {
            "current": round(cur_temp),
            "status": describe_metno(cur_sym),
            "hours": today_hours,
        }
    except Exception as e:
        print(f"MET Norway error: {e}")
        return None

def get_tashkent_weather():
    met = get_metno_weather()
    ecmwf = get_ecmwf_open_meteo()

    # Если есть оба — соединяем точность Yr.no (MET Norway) и полный 24ч график + вероятности осадков ECMWF
    if met:
        print("Weather source: MET Norway (Yr.no)")
        ecmwf_temps = ecmwf["hourly"]["temperature_2m"][:24] if ecmwf else None
        ecmwf_precip = ecmwf["hourly"].get("precipitation_probability", [0]*24)[:24] if ecmwf else [0]*24

        met_hours = met["hours"]
        first_met_temp = met_hours[min(met_hours.keys())]["temp"]

        hourly_temp = []
        hourly_symbols = []
        for h in range(24):
            if h in met_hours:
                hourly_temp.append(round(met_hours[h]["temp"], 1))
                hourly_symbols.append(met_hours[h]["symbol"])
            elif ecmwf_temps and h < len(ecmwf_temps):
                hourly_temp.append(round(ecmwf_temps[h], 1))
                hourly_symbols.append(None)
            else:
                hourly_temp.append(round(first_met_temp, 1))
                hourly_symbols.append(None)

        def fmt_met_period(h_range):
            temps = [hourly_temp[h] for h in h_range]
            min_t, max_t = round(min(temps)), round(max(temps))
            t_str = f"{fmt_t(min_t)}°C" if min_t == max_t else f"{fmt_t(min_t)}°...{fmt_t(max_t)}°C"

            syms = [hourly_symbols[h] for h in h_range if hourly_symbols[h]]
            precip_syms = [s for s in syms if any(k in s for k in ("rain", "sleet", "snow", "thunder"))]
            max_p = max([ecmwf_precip[h] for h in h_range]) if ecmwf_precip else 0

            if precip_syms:
                desc = describe_metno(precip_syms[0])
                if max_p > 20:
                    desc += f" (вероятность {max_p}%)"
            elif syms:
                most = max(set(syms), key=syms.count)
                desc = describe_metno(most)
            elif ecmwf:
                _, desc = analyze_period(h_range, ecmwf["hourly"])
            else:
                desc = met["status"]
            return f"{t_str}, {desc}"

        return {
            "source": "MET Norway (Yr.no)",
            "current": met["current"],
            "status": met["status"],
            "max": round(max(hourly_temp)),
            "min": round(min(hourly_temp)),
            "morning": fmt_met_period(range(6, 12)),
            "day": fmt_met_period(range(12, 18)),
            "evening": fmt_met_period(range(18, 24)),
            "hourly_temp": hourly_temp,
            "hourly_precip": ecmwf_precip,
        }

    # Запасной вариант — чистый ECMWF
    if ecmwf:
        print("Weather source: Open-Meteo (ECMWF)")
        m_t, m_desc = analyze_period(range(6, 12), ecmwf["hourly"])
        d_t, d_desc = analyze_period(range(12, 18), ecmwf["hourly"])
        e_t, e_desc = analyze_period(range(18, 24), ecmwf["hourly"])
        return {
            "source": "Open-Meteo ECMWF",
            "current": round(ecmwf["current"]["temperature_2m"]),
            "status": describe_wmo(ecmwf["current"].get("weather_code", 0)),
            "max": round(ecmwf["daily"]["temperature_2m_max"][0]),
            "min": round(ecmwf["daily"]["temperature_2m_min"][0]),
            "morning": f"{m_t}, {m_desc}",
            "day": f"{d_t}, {d_desc}",
            "evening": f"{e_t}, {e_desc}",
            "hourly_temp": [round(t, 1) for t in ecmwf["hourly"]["temperature_2m"][:24]],
            "hourly_precip": ecmwf["hourly"].get("precipitation_probability", [0]*24)[:24],
        }

    return None

def get_air_quality():
    url = "https://air-quality-api.open-meteo.com/v1/air-quality?latitude=41.2995&longitude=69.2401&current=us_aqi&timezone=Asia/Tashkent"
    try:
        response = session.get(url, timeout=15)
        aqi = response.json()["current"]["us_aqi"]
        if aqi <= 50: status = "🟢 Хорошо"
        elif aqi <= 100: status = "🟡 Средне"
        elif aqi <= 150: status = "🟠 Вредно для уязвимых"
        elif aqi <= 200: status = "🔴 Вредно"
        else: status = "🟣 Очень вредно"
        return f"{aqi} AQI ({status})"
    except:
        return "Данные недоступны"

def get_cbu_rates():
    """Берёт официальные курсы ЦБ РУз прямо из официального JSON-шлюза cbu.uz"""
    urls = [
        "https://cbu.uz/ru/arkhiv-kursov-valyut/json/all/",
        "https://cbu.uz/ru/arkhiv-kursov-valyut/json/",
        "https://cbu.uz/uz/arkhiv-kursov-valyut/json/all/"
    ]

    for url in urls:
        try:
            res = session.get(url, timeout=12)
            if res.status_code == 200:
                data = res.json()
                if isinstance(data, list) and len(data) > 0:
                    rates = {}
                    rate_date = ""
                    for item in data:
                        code = item.get("Ccy")
                        if code in ["USD", "EUR", "RUB", "CNY", "KRW"] and code not in rates:
                            rates[code] = {
                                "rate": item.get("Rate"),
                                "diff": item.get("Diff")
                            }
                            if not rate_date:
                                rate_date = item.get("Date", "")

                    if rates:
                        return rates, f"на {rate_date}" if rate_date else "ЦБ РУз"
        except Exception as e:
            print(f"Ошибка запроса к {url}: {e}")
            continue

    return None, ""

def get_random_fact():
    """Берёт свежий проверенный факт на английском с Wikipedia (Did you know / On this day), без перевода."""
    wiki_headers = {
        "User-Agent": "TashkentDailyBot/1.0 (https://github.com/awwacr/tashkent-weather-bot)"
    }

    # 1. Основной: свежие ежедневные факты Wikipedia "Did you know?"
    try:
        res = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "parse",
                "page": "Template:Did_you_know",
                "prop": "text",
                "format": "json"
            },
            headers=wiki_headers,
            timeout=12
        )
        if res.status_code == 200:
            raw_html = res.json().get("parse", {}).get("text", {}).get("*", "")
            main_part = raw_html.split("dyk-footer")[0]
            items = re.findall(r"<li[^>]*>(.*?)</li>", main_part, flags=re.S)
            hooks = []
            for item in items:
                text = html.unescape(re.sub(r"<[^>]+>", "", item))
                text = re.sub(r"\s*\((?:pictured|shown|video|audio)[^)]*\)", "", text, flags=re.I)
                text = re.sub(r"\s+", " ", text).strip()
                if text.startswith("...") or "that " in text.lower():
                    clean = text.lstrip(". ").strip()
                    if clean.lower().startswith("that "):
                        clean = "Did you know " + clean
                    if 40 < len(clean) < 340:
                        hooks.append(clean)
            if hooks:
                return random.choice(hooks)
    except Exception as e:
        print(f"Wikipedia DYK error: {e}")

    # 2. Резервный: проверенные исторические факты за сегодняшний день (Wikimedia On This Day)
    try:
        now = datetime.now(TASHKENT_TZ)
        mm, dd = now.strftime("%m"), now.strftime("%d")
        res = requests.get(
            f"https://api.wikimedia.org/feed/v1/wikipedia/en/onthisday/selected/{mm}/{dd}",
            headers=wiki_headers,
            timeout=12
        )
        if res.status_code == 200:
            selected = res.json().get("selected", [])
            if selected:
                ev = random.choice(selected)
                year = ev.get("year")
                text = ev.get("text", "").strip()
                if text:
                    return f"On this day in {year}: {text}" if year else text
    except Exception as e:
        print(f"Wikimedia OnThisDay error: {e}")

    return "The James Webb Space Telescope orbits the Sun-Earth L2 Lagrange point about 1.5 million kilometers from Earth."


def fetch_and_save_data():
    now = datetime.now(TASHKENT_TZ)
    months = ["", "января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]
    weekdays = ["понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье"]
    weekdays_nom = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]

    weather = get_tashkent_weather()
    air = get_air_quality()
    rates, date_info = get_cbu_rates()
    random_fact = get_random_fact()

    payload = {
        "day_str": f"{weekdays[now.weekday()]}, {now.day} {months[now.month]}",
        "day_title": f"{weekdays_nom[now.weekday()]}, {now.day} {months[now.month]}",
        "updated_time": now.strftime("%H:%M"),
        "weather": weather,
        "air": air,
        "rates": rates,
        "rates_date": date_info,
        "fact": random_fact,
    }

    os.makedirs(os.path.dirname(DATA_PATH), exist_ok=True)
    with open(DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("Данные сохранены в", DATA_PATH)
    return payload


def send_daily_report(payload=None):
    if payload is None:
        if os.path.exists(DATA_PATH):
            with open(DATA_PATH, "r", encoding="utf-8") as f:
                payload = json.load(f)
        else:
            payload = fetch_and_save_data()

    weather = payload.get("weather")
    rates = payload.get("rates")
    day_str = payload.get("day_str", "сегодня")

    preview_lines = [f"✨ <b>Доброе утро! Сводка на {day_str}</b>\n"]
    if weather:
        preview_lines.append(f"🌡 Ташкент: <b>{fmt_t(weather['current'])}°C</b> ({weather['status']})")
    if rates and rates.get("USD"):
        usd = rates["USD"]
        preview_lines.append(f"🇺🇸 USD: <b>{usd.get('rate', 'N/A')}</b> сум")
    preview_lines.append("\nНажми кнопку ниже, чтобы открыть подробную сводку 👇")

    body = {
        "chat_id": CHAT_ID,
        "text": "\n".join(preview_lines),
        "parse_mode": "HTML",
    }

    if WEBAPP_URL:
        body["reply_markup"] = {
            "inline_keyboard": [[
                {
                    "text": "✦ Открыть сводку",
                    "web_app": {"url": WEBAPP_URL}
                }
            ]]
        }

    try:
        res = requests.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json=body,
            timeout=15
        )
        print("Telegram status:", res.status_code, res.text)
    except Exception as e:
        print(f"Telegram API Error: {e}")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "--all"
    if mode == "--fetch":
        fetch_and_save_data()
    elif mode == "--send":
        send_daily_report()
    else:
        data = fetch_and_save_data()
        send_daily_report(data)
