# Isobar: live weather and storm desk

A LangChain **Deep Agent** that gives live weather for any city on Earth, predicts rain and storms for the coming hours,
and files each analysis as a news-ready **PDF** you can download from the web app. All data comes from free,
keyless APIs (Open-Meteo forecast and geocoding). The LLM uses a free tier (Gemini or Groq).

## Run it
```bash
cd isobar
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                   # add ONE free key (GOOGLE_API_KEY or GROQ_API_KEY)
uvicorn backend.main:app --reload
```
Open http://127.0.0.1:8000

- Free Gemini key: https://aistudio.google.com/apikey
- Free Groq key: https://console.groq.com/keys
- Local and free: set `LLM_MODEL=ollama:llama3.1` and `pip install langchain-ollama`.
- With no key the app still runs in rule-based mode: same live tools, same storm scoring, same PDF.
  If the LLM call fails mid-run it falls back automatically.

## How it works
| Piece | File |
|---|---|
| Deep agent (planning, tools, `storm-analyst` subagent, streamed steps) | `backend/agent.py` |
| Open-Meteo client + storm score (CAPE, gusts, pressure fall, rain, thunder) | `backend/weather.py` |
| PDF briefing (headline, risk gauge, snapshot, narrative, hourly table and chart) | `backend/pdf_report.py` |
| API: `/api/weather`, `/api/suggest`, `/api/analyze` (NDJSON stream), `/api/reports`, `/api/reports/{id}/pdf` | `backend/main.py` |
| Frontend (wind-driven canvas, storm barometer, hourly ribbon, agent log, report printout) | `static/index.html` |

Reports are saved in `reports/`. Forecasts are model guidance; defer to official meteorological warnings.

## Streamlit version
`streamlit_app.py` is the same product for Streamlit Community Cloud. Run locally with `streamlit run streamlit_app.py`.
Secrets go in `.streamlit/secrets.toml` (see `.streamlit/secrets.toml.example`). See the deployment guide in the chat for every step.
