import datetime as dt
import json
import re
import uuid
from pathlib import Path
from typing import Optional

import requests
from dotenv import load_dotenv

load_dotenv()
from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.responses import FileResponse, StreamingResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from . import agent, pdf_report, weather  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"
REPORTS.mkdir(exist_ok=True)
app = FastAPI(title="Isobar Weather Desk")


class Ask(BaseModel):
    query: str = Field(min_length=3, max_length=500)


@app.get("/api/status")
def status():
    return agent.model_label()


@app.get("/api/suggest")
def suggest(q: str = ""):
    try:
        return weather.suggest(q)
    except requests.RequestException:
        raise HTTPException(502, "Geocoding service unreachable")


@app.get("/api/weather")
def api_weather(city: Optional[str] = None, lat: Optional[float] = None, lon: Optional[float] = None,
                name: Optional[str] = None, country: Optional[str] = None):
    try:
        if lat is not None and lon is not None:
            return weather.bundle_for_location({"name": name or "Your location", "country": country or "",
                                                "admin1": "", "lat": lat, "lon": lon})
        if city:
            return weather.bundle(city)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except requests.RequestException:
        raise HTTPException(502, "Weather service unreachable. Check your connection and retry.")
    raise HTTPException(400, "Provide city or lat/lon")


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "city"


@app.post("/api/analyze")
def analyze(req: Ask):
    def line(o):
        return json.dumps(o) + "\n"

    def gen():
        final = None
        try:
            for ev in agent.run_analysis(req.query):
                if ev["type"] == "final":
                    final = ev
                else:
                    yield line(ev)
            if not final:
                return
            yield line({"type": "step", "kind": "tool", "title": "Filing PDF report", "detail": "Building news-ready briefing"})
            b = weather.bundle_for_location(final["location"])
            rid = uuid.uuid4().hex[:10]
            pdf_report.build_pdf(str(REPORTS / f"{rid}.pdf"), b, final["headline"], final["text"], final["mode"])
            meta = {"id": rid, "city": b["location"]["name"], "country": b["location"].get("country", ""),
                    "headline": final["headline"], "level": b["risk"]["level"], "score": b["risk"]["score"],
                    "created": dt.datetime.now(dt.timezone.utc).isoformat(), "mode": final["mode"]}
            (REPORTS / f"{rid}.json").write_text(json.dumps(meta))
            yield line({"type": "report", **meta, "text": final["text"], "url": f"/api/reports/{rid}/pdf"})
        except Exception as e:
            yield line({"type": "error", "message": f"Analysis failed: {e}"})

    return StreamingResponse(gen(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no"})


@app.get("/api/reports")
def reports():
    items = [json.loads(p.read_text()) for p in REPORTS.glob("*.json")]
    return sorted(items, key=lambda m: m["created"], reverse=True)[:30]


@app.get("/api/reports/{rid}/pdf")
def report_pdf(rid: str):
    p = REPORTS / f"{rid}.pdf"
    if not re.fullmatch(r"[a-f0-9]{10}", rid) or not p.exists():
        raise HTTPException(404, "Report not found")
    meta = json.loads((REPORTS / f"{rid}.json").read_text())
    return FileResponse(p, media_type="application/pdf",
                        filename=f"isobar-{_slug(meta['city'])}-{meta['created'][:10]}.pdf")


app.mount("/", StaticFiles(directory=ROOT / "static", html=True), name="static")
