"""Isobar on Streamlit: live weather, storm prediction by a LangChain Deep Agent, downloadable PDFs."""
import io
import json
import os
import re
import datetime as dt
from pathlib import Path

import requests
import streamlit as st
import streamlit.components.v1 as components

st.set_page_config(page_title="Isobar · Weather and storm desk", page_icon="🌀", layout="wide")

# Streamlit secrets -> environment variables (used by backend/agent.py)
try:
    for k in ("GOOGLE_API_KEY", "GROQ_API_KEY", "LLM_MODEL"):
        if k in st.secrets:
            os.environ[k] = str(st.secrets[k])
except Exception:
    pass

from backend import agent, pdf_report, weather  # noqa: E402

ROOT = Path(__file__).parent
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Big+Shoulders+Display:wght@700;900&family=Hanken+Grotesk:wght@400;500;600&display=swap');
html,body,[class*="css"],.stApp{font-family:'Hanken Grotesk',sans-serif}
.stApp{background:#0B1120;color:#F8FAFC}
#MainMenu,footer,header[data-testid="stHeader"]{visibility:hidden;height:0}
.block-container{padding-top:1.2rem;max-width:1400px}
h1,h2,h3{font-family:'Big Shoulders Display',sans-serif!important;font-weight:900!important;letter-spacing:.01em}
h2{font-size:2.6rem!important}
.stTextInput input,.stTextArea textarea,div[data-baseweb="select"]>div{background:#172033!important;color:#F8FAFC!important;border:1px solid rgba(248,250,252,.14)!important;border-radius:0!important}
.stTextArea textarea{font-size:1.15rem;border-left:3px solid #1D4ED8!important}
.stButton>button,.stDownloadButton>button{background:#1D4ED8;color:#F8FAFC;border:0;border-radius:0;font-family:'Big Shoulders Display',sans-serif;font-size:1.35rem;font-weight:700;padding:.5rem 1.6rem;transition:.25s}
.stButton>button:hover,.stDownloadButton>button:hover{background:#38BDF8;color:#0B1120;transform:translateY(-2px)}
div[data-testid="stStatusWidget"],div[data-testid="stExpander"]{border-radius:0}
.paper{background:#F8FAFC;color:#0B1120;padding:1.6rem 2rem;box-shadow:8px 8px 0 #1D4ED8;margin:1rem 0}
.paper h1,.paper h2,.paper h3,.paper p,.paper li{color:#172033}
.paper h3{color:#1D4ED8;font-size:1.6rem!important}
.paper .hl{font-family:'Big Shoulders Display';font-weight:900;font-size:2.8rem;line-height:.95;color:#0B1120;margin-bottom:.6rem}
.rep{border-top:1px solid rgba(248,250,252,.14);padding:.6rem 0}
</style>""", unsafe_allow_html=True)


# ---------- live view: reuse the animated frontend, feeding it data instead of the API ----------
def live_view(b, height=1260):
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    data = json.dumps(b).replace("</", "<\\/")
    inject = f"""<style>.find,.sect,.wire,.live,#toast,header{{display:none!important}}html{{scrollbar-width:thin;scrollbar-color:#1D4ED8 #0B1120}}.stage{{margin-top:8px!important}}</style>
<script>const __D={data};const __f=window.fetch;
window.fetch=(u,o)=>String(u).startsWith('/api/weather')?Promise.resolve(new Response(JSON.stringify(__D),{{status:200,headers:{{'Content-Type':'application/json'}}}})):Promise.resolve(new Response('[]',{{status:200}}));
</script>"""
    page = html.replace("<head>", "<head>" + inject, 1)
    if hasattr(st, "iframe"):  # newer Streamlit (components.html is being removed)
        st.iframe(page, height=height)
    else:
        components.html(page, height=height, scrolling=True)


@st.cache_data(ttl=300, show_spinner=False)
def get_bundle(lat, lon, name, country):
    return weather.bundle_for_location({"name": name, "country": country, "admin1": "", "lat": lat, "lon": lon})


st.markdown("## Isobar")
c1, c2 = st.columns([3, 2])
with c1:
    q = st.text_input("Search any city in the world", value=st.session_state.get("city", "Lahore"), key="cityq")
st.session_state["city"] = q
try:
    matches = weather.suggest(q) if q.strip() else []
except requests.RequestException:
    matches = []
    st.error("Could not reach the geocoding service. Check your connection and retry.")
with c2:
    if len(matches) > 1:
        labels = [f"{m['name']}, {m['admin1']}, {m['country']}".replace(", ,", ",") for m in matches]
        choice = matches[labels.index(st.selectbox("Pick the right place", labels))]
    else:
        choice = matches[0] if matches else None
        st.caption("Type at least two letters, then press Enter.")

bundle = None
if choice:
    try:
        bundle = get_bundle(choice["lat"], choice["lon"], choice["name"], choice.get("country", ""))
        live_view(bundle)
    except requests.RequestException:
        st.error("Weather service unreachable. Retry in a moment.")
elif q.strip():
    st.warning(f"No place found matching '{q}'. Try a different spelling.")

# ---------- agent desk ----------
st.markdown("## Ask the desk")
info = agent.model_label()
st.caption(f"Engine: {'Deep agent · ' + info['model'] if info['mode'] == 'deep-agent' else 'Rule-based desk (add an LLM key in Secrets for the deep agent)'}")
EX = ["Will it storm in Karachi in the next few hours?", "Is rain coming to London tonight?",
      "Storm risk for Miami today", "How are conditions in Tokyo right now?"]
cols = st.columns(len(EX))
for col, ex in zip(cols, EX):
    if col.button(ex, key=ex, use_container_width=True):
        st.session_state["prompt"] = ex
prompt = st.text_area("Your question", key="prompt", placeholder="Will it storm in Karachi in the next few hours?", height=110)
run = st.button("Run analysis")

st.session_state.setdefault("reports", [])


def md_html(text):
    out, ul = "", False
    esc = lambda s: re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
    for raw in text.splitlines():
        l = raw.strip()
        if l[:2] in ("- ", "* "):
            if not ul:
                out, ul = out + "<ul>", True
            out += f"<li>{esc(l[2:])}</li>"
            continue
        if ul:
            out, ul = out + "</ul>", False
        if not l or l.startswith("# "):
            continue
        out += f"<h3>{esc(l[3:])}</h3>" if l.startswith("## ") else f"<p>{esc(l)}</p>"
    return out + ("</ul>" if ul else "")


if run:
    if len(prompt.strip()) < 3:
        st.warning("Ask a question that names a city.")
    else:
        final = None
        with st.status("The desk is working…", expanded=True) as status:
            try:
                for ev in agent.run_analysis(prompt.strip()):
                    if ev["type"] == "step":
                        st.markdown(f"**{ev['title']}**  \n`{ev.get('detail', '')}`")
                    elif ev["type"] == "error":
                        status.update(label="Could not finish", state="error")
                        st.error(ev["message"])
                    elif ev["type"] == "final":
                        final = ev
                if final:
                    st.markdown("**Filing PDF report**")
                    b = weather.bundle_for_location(final["location"])
                    buf = io.BytesIO()
                    pdf_report.build_pdf(buf, b, final["headline"], final["text"], final["mode"])
                    rep = {"city": b["location"]["name"], "headline": final["headline"], "text": final["text"],
                           "level": b["risk"]["level"], "score": b["risk"]["score"], "mode": final["mode"],
                           "pdf": buf.getvalue(), "at": dt.datetime.now().strftime("%d %b %H:%M"),
                           "fname": "isobar-" + re.sub(r"[^a-z0-9]+", "-", b["location"]["name"].lower()).strip("-")
                                    + "-" + dt.date.today().isoformat() + ".pdf"}
                    st.session_state["reports"].insert(0, rep)
                    status.update(label="Report filed", state="complete", expanded=False)
            except Exception as e:  # keep the app alive on any failure
                status.update(label="Analysis failed", state="error")
                st.error(f"Analysis failed: {e}")
        if final:
            r = st.session_state["reports"][0]
            st.markdown(f"<div class='paper'><div class='hl'>{r['headline']}</div>{md_html(r['text'])}</div>", unsafe_allow_html=True)
            st.download_button("Download PDF", r["pdf"], file_name=r["fname"], mime="application/pdf", key="dl_latest")

if len(st.session_state["reports"]) > (1 if run else 0):
    st.markdown("## Filed reports")
    for i, r in enumerate(st.session_state["reports"][(1 if run else 0):]):
        a, b2, c = st.columns([2, 4, 2])
        a.markdown(f"**{r['city']}**  \n{r['at']}")
        b2.markdown(f"{r['headline']}  \n*{r['level']} · {r['score']}/100*")
        c.download_button("Download PDF", r["pdf"], file_name=r["fname"], mime="application/pdf", key=f"dl_{i}_{r['at']}")
