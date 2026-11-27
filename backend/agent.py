"""LangChain Deep Agent that analyses live weather and predicts storms/rain.
Falls back to a rule-based analyst (same tools, same output format) when no LLM key is configured."""
import json
import os
import re
from langchain_core.tools import tool
from . import weather as wx

SYSTEM = """You are the Isobar weather desk: a meteorologist writing for news feeds.
Rules:
- ALWAYS use your tools for live data. Never invent numbers. All data comes from Open-Meteo.
- First call write_todos with a short plan. Resolve the city named by the user (any city worldwide).
- Delegate the storm and rain assessment to the `storm-analyst` subagent with the `task` tool.
- Times are the city's local time. Be precise about WHEN rain or storms start, peak and end.
- If the user gives no city, ask nothing: say you need a city name in one line.
Final answer: markdown, under 320 words, in exactly this shape:
# <news headline, max 12 words>
## Now
<2-3 sentences on current conditions>
## Next 12 hours
<bullet list of timed expectations>
## Storm and rain outlook
<risk level, score /100, reasoning from CAPE, gusts, pressure trend, rain totals>
## What to do
<2-4 practical bullets>"""

SUB = """You are a storm analyst. Call assess_storm_risk and get_hourly_forecast for the city you are given.
Return a compact factual brief: risk level and score, rain start/peak/end times, peak intensity, gusts, CAPE,
pressure trend, thunderstorm hours. No speculation beyond the numbers."""


def build_tools(state):
    def _b(city):
        b = wx.bundle(city)
        state["loc"] = b["location"]
        return b

    @tool
    def find_location(city: str) -> str:
        """Resolve a city name anywhere in the world to coordinates, country and timezone."""
        try:
            return json.dumps(_b(city)["location"])
        except LookupError as e:
            return str(e)

    @tool
    def get_live_weather(city: str) -> str:
        """Get live current conditions (temperature, wind, gusts, humidity, pressure, rain) for a city."""
        try:
            b = _b(city)
            return json.dumps({"location": b["location"], "current": b["current"]})
        except LookupError as e:
            return str(e)

    @tool
    def get_hourly_forecast(city: str, hours: int = 12) -> str:
        """Get the hourly forecast (rain probability, mm, gusts, CAPE, pressure) for the next N hours (max 24)."""
        try:
            b = _b(city)
            keep = ("time", "temp", "prob", "precip", "desc", "gust", "cape", "pressure")
            return json.dumps([{k: h[k] for k in keep} for h in b["hourly"][:max(1, min(hours, 24))]])
        except LookupError as e:
            return str(e)

    @tool
    def assess_storm_risk(city: str) -> str:
        """Compute a 0-100 storm risk score and rain timing for the next 12 hours from live model data."""
        try:
            return json.dumps(_b(city)["risk"])
        except LookupError as e:
            return str(e)

    return [find_location, get_live_weather, get_hourly_forecast, assess_storm_risk]


def pick_model():
    name = os.getenv("LLM_MODEL", "").strip()
    if not name:
        if os.getenv("GOOGLE_API_KEY"):
            name = "google_genai:gemini-2.5-flash"
        elif os.getenv("GROQ_API_KEY"):
            name = "groq:llama-3.3-70b-versatile"
        else:
            return None, None
    from langchain.chat_models import init_chat_model
    return init_chat_model(name, temperature=0.2), name


def model_label():
    n = os.getenv("LLM_MODEL", "").strip()
    if not n:
        n = ("google_genai:gemini-2.5-flash" if os.getenv("GOOGLE_API_KEY")
             else "groq:llama-3.3-70b-versatile" if os.getenv("GROQ_API_KEY") else "")
    return {"mode": "deep-agent" if n else "rule-based", "model": n.split(":")[-1] if n else "rule-based desk"}


def _text(c):
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(p if isinstance(p, str) else p.get("text", "") for p in c if isinstance(p, (str, dict)))
    return str(c or "")


def _msgs(data):
    if not isinstance(data, dict):
        return []
    m = data.get("messages")
    m = getattr(m, "value", m)
    return m if isinstance(m, list) else []


def _clip(s, n=240):
    s = re.sub(r"\s+", " ", str(s)).strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def _split_headline(text, b):
    lines = [l for l in text.strip().splitlines()]
    if lines and lines[0].startswith("# "):
        return lines[0][2:].strip(), "\n".join(lines[1:]).strip()
    return f"{b['location']['name']}: {b['risk']['level'].lower()} weather outlook", text.strip()


# ---------- rule-based analyst ----------
def guess_location(q):
    cands = [m.group(1) for m in re.finditer(
        r"\b(?:in|for|at|near|around|over)\s+([A-Za-z][\w.'-]*(?:[ ,]+[A-Za-z][\w.'-]*){0,3})", q)]
    cands += re.findall(r"[A-Z][\w'.-]+(?:\s+[A-Z][\w'.-]+)*", q)
    cands.append(re.sub(r"[?!.]", "", q))
    stop = {"today", "tonight", "tomorrow", "now", "next", "hours", "hour", "storm", "rain", "weather", "will",
            "the", "this", "evening", "morning", "afternoon", "during", "within", "and", "or", "is", "there"}
    for c in cands:
        words = [w.strip(",") for w in c.split()]
        while words and words[-1].lower() in stop:
            words.pop()
        while words:
            loc = wx.geocode(" ".join(words))
            if loc:
                return loc
            words.pop()
    return None


def _hh(t):
    return t[11:16] if t else "n/a"


def offline_report(b):
    c, r, k = b["current"], b["risk"], b["risk"]["rain"]
    m, name = r["metrics"], b["location"]["name"]
    head = {"Quiet": "calm skies, no storm signal", "Unsettled": "unsettled skies, showers possible",
            "Watch": "storm watch as conditions build", "Warning": "storm warning: take shelter plans seriously",
            "Severe": "severe storm threat in the coming hours"}[r["level"]]
    rain_line = ("Rain is falling now." if k["raining_now"] else
                 f"Rain is likely between {_hh(k['starts'])} and {_hh(k['ends'])}, peaking near {_hh(k['peak_time'])} "
                 f"at {k['peak_mm_per_hr']} mm/h." if k["starts"] else "No significant rain is expected.")
    advice = {"Quiet": ["Normal outdoor plans are fine.", "Recheck if skies darken."],
              "Unsettled": ["Carry an umbrella.", "Expect brief wet spells."],
              "Watch": ["Secure loose outdoor items.", "Avoid exposed areas during peak hours.", "Keep phones charged."],
              "Warning": ["Postpone travel where possible.", "Stay away from trees and open ground.",
                          "Charge devices and prepare for outages."],
              "Severe": ["Shelter indoors during peak hours.", "Avoid flooded roads.",
                         "Follow official local warnings."]}[r["level"]]
    text = (f"# {name}: {head}\n## Now\n{c['desc']} at {c['temp']}°C (feels like {c['feels']}°C). Wind {c['wind']} km/h, "
            f"gusting {c['gust']} km/h, humidity {c['humidity']}%, pressure {c['pressure']} hPa.\n"
            f"## Next 12 hours\n- {rain_line}\n- Strongest gusts reach {m['max_gust_kmh']} km/h.\n"
            f"- Rain chance peaks at {m['max_rain_prob_pct']}% with about {m['rain_total_mm_12h']} mm in total.\n"
            f"## Storm and rain outlook\n**{r['level']}** - score {r['score']}/100. Instability (CAPE) reaches "
            f"{m['cape_jkg']} J/kg, pressure falls {m['pressure_drop_hpa']} hPa, and {m['thunder_hours']} "
            f"thunderstorm hour(s) are modelled.\n## What to do\n" + "\n".join(f"- {a}" for a in advice))
    return text


def run_offline(q, state, note=None):
    if note:
        yield {"type": "step", "kind": "think", "title": "Switching to rule-based analyst", "detail": note}
    yield {"type": "step", "kind": "plan", "title": "Plan", "detail": "Find city, pull live data, score storm risk, file report"}
    loc = guess_location(q)
    if not loc:
        yield {"type": "error", "message": "I couldn't find a city in that question. Try: 'Will it storm in Karachi tonight?'"}
        return
    yield {"type": "step", "kind": "tool", "title": "find_location", "detail": loc["name"]}
    b = wx.bundle_for_location(loc)
    state["loc"] = b["location"]
    yield {"type": "step", "kind": "result", "title": "Live data received",
           "detail": f"{b['current']['desc']}, {b['current']['temp']}°C, gusts {b['current']['gust']} km/h"}
    yield {"type": "step", "kind": "tool", "title": "assess_storm_risk", "detail": loc["name"]}
    yield {"type": "step", "kind": "result", "title": f"Risk: {b['risk']['level']} ({b['risk']['score']}/100)",
           "detail": json.dumps(b["risk"]["metrics"])}
    headline, body = _split_headline(offline_report(b), b)
    yield {"type": "final", "text": body, "headline": headline, "location": b["location"], "mode": "rule-based"}


def run_analysis(query):
    """Generator of NDJSON-able events."""
    state = {"loc": None}
    try:
        model, name = pick_model()
    except Exception as e:  # missing provider package, bad name...
        model, name = None, None
        err = str(e)
    else:
        err = None
    if model is None:
        yield from run_offline(query, state, err or "No LLM key set; using deterministic analyst.")
        return
    try:
        from deepagents import create_deep_agent
        kwargs = dict(model=model, tools=build_tools(state), subagents=[{
            "name": "storm-analyst", "description": "Assesses storm and rain risk for a city from live data.",
            "system_prompt": SUB, "tools": build_tools(state)}])
        try:
            agent = create_deep_agent(system_prompt=SYSTEM, **kwargs)
        except TypeError:
            kwargs["subagents"][0]["prompt"] = SUB
            agent = create_deep_agent(instructions=SYSTEM, **kwargs)
        yield {"type": "step", "kind": "think", "title": f"Deep agent online ({name.split(':')[-1]})",
               "detail": "Planning, tools and a storm-analyst subagent are ready"}
        final = ""
        for chunk in agent.stream({"messages": [{"role": "user", "content": query}]}, stream_mode="updates",
                                  config={"recursion_limit": 60}):
            for _node, data in chunk.items():
                for m in _msgs(data):
                    kind = getattr(m, "type", "")
                    if kind == "ai":
                        for tc in getattr(m, "tool_calls", None) or []:
                            n = tc["name"]
                            if n == "write_todos":
                                todos = tc["args"].get("todos", [])
                                yield {"type": "step", "kind": "plan", "title": "Plan",
                                       "detail": _clip(" > ".join(t.get("content", "") for t in todos))}
                            elif n == "task":
                                yield {"type": "step", "kind": "tool", "title": "Delegating to storm-analyst",
                                       "detail": _clip(tc["args"].get("description", ""))}
                            else:
                                yield {"type": "step", "kind": "tool", "title": n,
                                       "detail": _clip(json.dumps(tc["args"]))}
                        t = _text(m.content).strip()
                        if t and not getattr(m, "tool_calls", None):
                            final = t
                    elif kind == "tool" and getattr(m, "name", "") not in ("write_todos",):
                        yield {"type": "step", "kind": "result", "title": f"{getattr(m, 'name', 'tool')} returned",
                               "detail": _clip(_text(m.content))}
        if not state["loc"]:
            loc = guess_location(query)
            if not loc:
                yield {"type": "error", "message": final or "Tell me which city to analyse."}
                return
            state["loc"] = loc
        b = wx.bundle_for_location(state["loc"])
        if not final:
            final = offline_report(b)
        headline, body = _split_headline(final, b)
        yield {"type": "final", "text": body, "headline": headline, "location": b["location"], "mode": "deep-agent"}
    except Exception as e:
        yield from run_offline(query, state, f"LLM run failed ({_clip(e, 140)}). Continuing with live data.")
