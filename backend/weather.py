"""Live weather via Open-Meteo (free, no API key) + deterministic storm scoring."""
import time
import requests

GEO = "https://geocoding-api.open-meteo.com/v1/search"
FC = "https://api.open-meteo.com/v1/forecast"
_S = requests.Session()
_S.headers["User-Agent"] = "Isobar/1.0 (weather desk)"
_cache: dict = {}

WMO = {0: "Clear sky", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast", 45: "Fog", 48: "Rime fog",
       51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle",
       61: "Light rain", 63: "Rain", 65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain",
       71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains", 80: "Light showers",
       81: "Showers", 82: "Violent showers", 85: "Snow showers", 86: "Heavy snow showers",
       95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Severe thunderstorm with hail"}


def _get(url, params, ttl=300):
    key = (url, tuple(sorted(params.items())))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    r = _S.get(url, params=params, timeout=20)
    r.raise_for_status()
    data = r.json()
    _cache[key] = (time.time(), data)
    return data


def _loc(r):
    return {"name": r.get("name"), "country": r.get("country", ""), "admin1": r.get("admin1", ""),
            "lat": r["latitude"], "lon": r["longitude"]}


def suggest(q, n=6):
    if len(q.strip()) < 2:
        return []
    d = _get(GEO, {"name": q.strip(), "count": n, "language": "en", "format": "json"}, ttl=3600)
    return [_loc(r) for r in d.get("results", [])]


def geocode(city):
    res = suggest(city, 1)
    return res[0] if res else None


def _n(v, d=0.0):
    return d if v is None else v


def fetch_forecast(lat, lon):
    d = _get(FC, {
        "latitude": lat, "longitude": lon, "timezone": "auto", "past_hours": 6, "forecast_hours": 24,
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,precipitation,weather_code,"
                   "cloud_cover,pressure_msl,wind_speed_10m,wind_direction_10m,wind_gusts_10m",
        "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code,pressure_msl,"
                  "wind_gusts_10m,cape,visibility"})
    c = d["current"]
    cur = {"time": c["time"], "temp": c["temperature_2m"], "feels": c["apparent_temperature"],
           "humidity": c["relative_humidity_2m"], "precip": _n(c["precipitation"]), "code": c["weather_code"],
           "desc": WMO.get(c["weather_code"], "Unknown"), "cloud": c["cloud_cover"],
           "pressure": c["pressure_msl"], "wind": c["wind_speed_10m"], "wind_dir": c["wind_direction_10m"],
           "gust": c["wind_gusts_10m"], "is_day": bool(c["is_day"])}
    h = d["hourly"]
    hours = []
    for i, t in enumerate(h["time"]):
        hours.append({"time": t, "temp": h["temperature_2m"][i], "prob": _n(h["precipitation_probability"][i]),
                      "precip": _n(h["precipitation"][i]), "code": h["weather_code"][i],
                      "desc": WMO.get(h["weather_code"][i], "Unknown"), "pressure": h["pressure_msl"][i],
                      "gust": _n(h["wind_gusts_10m"][i]), "cape": _n(h["cape"][i]),
                      "past": t[:13] < c["time"][:13]})
    return cur, hours, d.get("timezone", "UTC")


LEVELS = [(20, "Quiet"), (40, "Unsettled"), (60, "Watch"), (80, "Warning"), (101, "Severe")]


def assess_storm(cur, hours):
    idx = next((i for i, x in enumerate(hours) if not x["past"]), 0)
    fut = hours[idx:idx + 12]
    p_now = _n(cur["pressure"])
    p3 = hours[idx - 3]["pressure"] if idx >= 3 and hours[idx - 3]["pressure"] else p_now
    p6 = hours[idx + 6]["pressure"] if idx + 6 < len(hours) and hours[idx + 6]["pressure"] else p_now
    drop = round(max(p3 - p_now, p_now - p6, 0), 1)
    cape = max([x["cape"] for x in fut] + [0])
    gust = max([x["gust"] for x in fut] + [_n(cur["gust"])])
    prob = max([x["prob"] for x in fut] + [0])
    total = round(sum(x["precip"] for x in fut), 1)
    thunder = [x["time"] for x in fut if x["code"] in (95, 96, 99)]
    score = (min(30, cape / 2500 * 30) + min(25, max(0, gust - 30) / 60 * 25) + min(15, total / 20 * 15)
             + min(10, prob / 100 * 10) + (min(20, 12 + 4 * len(thunder)) if thunder else 0) + min(10, drop / 6 * 10))
    score = int(round(min(100, score)))
    level = next(n for lim, n in LEVELS if score < lim)
    rainy = [x for x in fut if x["prob"] >= 50 or x["precip"] >= 0.3]
    raining_now = _n(cur["precip"]) > 0.1
    peak = max(fut, key=lambda x: x["precip"]) if fut else None
    rain = {"raining_now": raining_now, "expected": bool(rainy) or raining_now,
            "starts": rainy[0]["time"] if rainy else None, "ends": rainy[-1]["time"] if rainy else None,
            "peak_time": peak["time"] if peak and peak["precip"] > 0 else None,
            "peak_mm_per_hr": peak["precip"] if peak else 0, "total_mm_12h": total, "max_prob_pct": prob}
    return {"score": score, "level": level, "rain": rain,
            "metrics": {"cape_jkg": round(cape), "max_gust_kmh": round(gust), "max_rain_prob_pct": round(prob),
                        "rain_total_mm_12h": total, "thunder_hours": len(thunder), "pressure_drop_hpa": drop},
            "thunder_times": thunder}


_bundles: dict = {}


def bundle_for_location(loc):
    key = (round(loc["lat"], 2), round(loc["lon"], 2))
    hit = _bundles.get(key)
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    cur, hours, tz = fetch_forecast(loc["lat"], loc["lon"])
    b = {"location": {**loc, "tz": tz}, "current": cur, "hourly": [x for x in hours if not x["past"]],
         "risk": assess_storm(cur, hours), "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())}
    _bundles[key] = (time.time(), b)
    return b


def bundle(city):
    loc = geocode(city)
    if not loc:
        raise LookupError(f"No place found matching '{city}'")
    return bundle_for_location(loc)
