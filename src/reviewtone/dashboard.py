"""Phase 8: self-contained offline dashboard (outputs/dashboard.html).

Plotly.js is inlined, all data is embedded as JSON, no network access is needed. Dark theme by
default (light available via the toggle), company selector, left panel (scope, latest calculation
with arithmetic, quarterly table, eligibility notes), tabs (Review map, Quarterly tone, Tone
change, Compare), stacked counts + table below, footer with sources and disclaimer.
"""

from __future__ import annotations

import json
import math
from datetime import UTC, datetime

import numpy as np
import pandas as pd
from jinja2 import Template

from reviewtone.config import PATHS, universe


def _clean(v):
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if isinstance(v, (np.floating,)):
        return None if np.isnan(v) else float(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, (pd.Timestamp, datetime)):
        return v.strftime("%Y-%m-%d")
    if hasattr(v, "isoformat"):
        return v.isoformat()
    return v


def _records(df: pd.DataFrame) -> list[dict]:
    return [{k: _clean(v) for k, v in r.items()} for r in df.to_dict("records")]


def company_payload(
    c,
    q: pd.DataFrame,
    products: pd.DataFrame,
    pop: pd.DataFrame,
    cutoff,
    ev: pd.DataFrame | None,
    revenue: pd.DataFrame | None,
    prices: pd.DataFrame | None,
) -> dict:
    t = c.ticker
    comp = q[(q["measure"] == "llm") & (q["level"] == "company") & (q["ticker"] == t)].sort_values(
        "q_index"
    )
    fam = q[(q["measure"] == "llm") & (q["level"] == "product_family") & (q["ticker"] == t)]
    top = fam.groupby("entity")["n_product_reviews"].sum().nlargest(15).index.tolist()
    heat = fam[fam["entity"].isin(top)][
        ["entity", "quarter_label", "q_index", "mean_tone", "n_product_reviews"]
    ]
    complete = comp[pd.to_datetime(comp["period_end"]).dt.date <= cutoff]
    latest = complete.iloc[-1] if len(complete) else None
    calc = None
    if latest is not None:
        idx = {r["q_index"]: r for _, r in comp.iterrows()}
        prior = [idx.get(latest["q_index"] - j) for j in range(4, 0, -1)]
        calc = {
            "label": latest["quarter_label"],
            "n": int(latest["n_product_reviews"]),
            "mean": _clean(latest["mean_tone"]),
            "prior": [
                {
                    "label": p["quarter_label"],
                    "mean": _clean(p["mean_tone"]),
                    "n": int(p["n_product_reviews"]),
                }
                for p in prior
                if p is not None
            ],
            "baseline": _clean(latest["baseline"]),
            "delta": _clean(latest["delta"]),
            "eligible": bool(latest["eligible"]),
            "status": latest["signal_status"],
            "reason": latest["sparse_reason"],
        }
    pr = products[products["ticker"] == t]
    pp = pop[pop["ticker"] == t]
    payload = {
        "ticker": t,
        "company": c.company,
        "scope": {
            "listings": int(pr["parent_asin"].nunique()),
            "families": int(pr["product_family"].nunique()),
            "brands": sorted(pr["brand"].unique().tolist()),
            "population": int(pp["n_population"].sum()),
            "scored": int(comp["n_records"].sum()),
            "first": comp["quarter_label"].iloc[0] if len(comp) else "",
            "last": comp["quarter_label"].iloc[-1] if len(comp) else "",
            "calendar": f"{c.calendar.replace('_', '/')} fiscal year anchored {c.fy_anchor}"
            + (f" ({c.fy_weekday})" if c.calendar == "52_53_week" else ""),
            "cutoff": cutoff.isoformat(),
        },
        "quarters": _records(
            comp[
                [
                    "quarter_label",
                    "q_index",
                    "period_end",
                    "n_population",
                    "n_records",
                    "n_product_reviews",
                    "n_seller_only",
                    "mean_tone",
                    "pct_negative",
                    "mean_stars",
                    "baseline",
                    "delta",
                    "eligible",
                    "sparse_reason",
                    "signal_status",
                    "provisional",
                ]
            ]
        ),
        "heat": _records(heat),
        "calc": calc,
        "evaluation": None,
        "revenue": None,
        "prices": None,
    }
    if ev is not None:
        e = ev[(ev["measure"] == "llm") & (ev["ticker"] == t)]
        payload["evaluation"] = _records(
            e[
                [
                    "quarter_label",
                    "signal_date",
                    "status",
                    "delta",
                    "yoy_t",
                    "yoy_t1",
                    "car_m1_p1",
                    "announce_date",
                    "in_primary_eval",
                ]
            ]
        )
    if revenue is not None:
        r = revenue[revenue["ticker"] == t].sort_values("period_end")
        payload["revenue"] = _records(
            r[
                [
                    "fiscal_year",
                    "fiscal_quarter",
                    "period_end",
                    "revenue_usd",
                    "yoy_growth",
                    "derived",
                ]
            ]
        )
    if prices is not None:
        p = prices[prices["ticker"] == t].copy()
        p["date"] = pd.to_datetime(p["date"])
        p = p.set_index("date")["adj_close"].resample("W-FRI").last().dropna().reset_index()
        payload["prices"] = _records(p)
    return payload


def build_dashboard(
    q: pd.DataFrame,
    products: pd.DataFrame,
    pop: pd.DataFrame,
    cutoff,
    ev=None,
    revenue=None,
    prices=None,
    verdict_text: str = "",
    out=None,
) -> str:
    from plotly.offline import get_plotlyjs

    comps = [company_payload(c, q, products, pop, cutoff, ev, revenue, prices) for c in universe()]
    html = Template(TEMPLATE).render(
        data=json.dumps(comps, default=_clean),
        plotly=get_plotlyjs(),
        updated=datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        verdict=verdict_text,
        outcomes=ev is not None,
    )
    path = out or PATHS.outputs / "dashboard.html"
    path.write_text(html)
    return str(path)


TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Review Tone Pilot</title>
<style>
:root{--bg:#f6f6f4;--surface:#ffffff;--surface2:#f0f0ee;--line:#e2e2df;--ink:#191919;--ink2:#666666;
--blue:#257de0;--red:#ec4647;--orange:#f47230;--grey:#9c9c9c;--green:#008a17;color-scheme:light}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#111214;--surface:#191919;--surface2:#222325;--line:#2e2f32;
--ink:#efefef;--ink2:#9c9c9c;--blue:#338ced;--red:#eb6263;--orange:#e76624;--grey:#7a7a7a;--green:#0aac23;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#111214;--surface:#191919;--surface2:#222325;--line:#2e2f32;--ink:#efefef;--ink2:#9c9c9c;
--blue:#338ced;--red:#eb6263;--orange:#e76624;--grey:#7a7a7a;--green:#0aac23;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif}
header{display:flex;gap:12px;align-items:center;flex-wrap:wrap;padding:12px 16px;border-bottom:1px solid var(--line);background:var(--surface)}
header h1{font-size:16px;margin:0 auto 0 0}select,button{font:inherit;color:var(--ink);background:var(--surface2);border:1px solid var(--line);border-radius:6px;padding:5px 9px}
.wrap{display:grid;grid-template-columns:340px 1fr;gap:16px;padding:16px;max-width:1500px;margin:0 auto}
@media(max-width:900px){.wrap{grid-template-columns:1fr}}
.panel{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:14px;margin-bottom:14px;min-width:0}
.panel h3{margin:0 0 8px;font-size:12px;text-transform:uppercase;letter-spacing:.06em;color:var(--ink2)}
.kv{display:grid;grid-template-columns:auto 1fr;gap:3px 10px;font-size:13px}.kv span:nth-child(odd){color:var(--ink2)}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;white-space:pre-wrap}
h2{font-size:22px;margin:2px 0 6px}.headline{color:var(--ink2);margin:0 0 14px}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:14px}@media(max-width:700px){.kpis{grid-template-columns:repeat(2,1fr)}}
.kpi{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:12px}.kpi .l{font-size:12px;color:var(--ink2)}.kpi .v{font-size:24px;font-weight:600}
.tabs{display:flex;gap:4px;border-bottom:1px solid var(--line);margin-bottom:10px;flex-wrap:wrap}.tab{border:none;background:none;border-bottom:2px solid transparent;border-radius:0;padding:8px 12px;cursor:pointer;color:var(--ink2)}
.tab.on{color:var(--ink);border-bottom-color:var(--blue)}.chart{width:100%;height:380px}
table{width:100%;border-collapse:collapse;font-size:12.5px}th,td{padding:5px 6px;border-bottom:1px solid var(--line);text-align:right}th:first-child,td:first-child{text-align:left}
th{color:var(--ink2);font-weight:500}.tbl{overflow-x:auto}.pill{display:inline-block;border-radius:10px;padding:0 7px;font-size:11px;border:1px solid var(--line)}
.neg{color:var(--red);font-weight:600}.muted{color:var(--ink2)}.verdict{border-left:3px solid var(--orange);padding:8px 12px;background:var(--surface2);border-radius:6px;margin-bottom:12px}
footer{padding:16px;color:var(--ink2);font-size:12px;text-align:center;border-top:1px solid var(--line)}a{color:var(--blue)}
</style>
<script>{{ plotly }}</script>
</head><body>
<header><h1>Amazon review tone → fundamentals</h1>
<label class="muted" for="co">Company</label><select id="co"></select>
<button id="theme" title="Toggle light/dark">◐ Theme</button></header>
<div class="wrap">
<aside>
 <div class="panel"><h3>Scope</h3><div class="kv" id="scope"></div></div>
 <div class="panel"><h3>Latest calculation</h3><div class="mono" id="calc"></div></div>
 <div class="panel"><h3>Quarterly results</h3><div class="tbl"><table id="qtab-mini"></table></div></div>
 <div class="panel"><h3>Backtest eligibility notes</h3><div id="notes" style="font-size:12.5px"></div></div>
</aside>
<main style="min-width:0">
 {% if verdict %}<div class="verdict"><b>Pre-registered verdict:</b> {{ verdict }}</div>{% endif %}
 <h2 id="title"></h2><p class="headline" id="headline"></p>
 <div class="kpis"><div class="kpi"><div class="l">All records (population)</div><div class="v" id="k1"></div></div>
 <div class="kpi"><div class="l">Product reviews (scored)</div><div class="v" id="k2"></div></div>
 <div class="kpi"><div class="l">Seller-only (scored)</div><div class="v" id="k3"></div></div>
 <div class="kpi"><div class="l">Tone change (latest complete)</div><div class="v" id="k4"></div></div></div>
 <div class="panel"><div class="tabs" id="tabs">
  <button class="tab on" data-t="map">Review map</button><button class="tab" data-t="tone">Quarterly tone</button>
  <button class="tab" data-t="delta">Tone change</button><button class="tab" data-t="compare">Compare</button></div>
  <div id="p-map" class="chart"></div><div id="p-tone" class="chart"></div><div id="p-delta" class="chart"></div>
  <div id="p-compare"><div id="p-cmp1" class="chart" style="height:300px"></div><div id="p-cmp2" class="chart" style="height:300px"></div><p class="muted" id="cmpnote"></p></div>
 </div>
 <div class="panel"><h3>Reviews per quarter</h3><div id="p-counts" class="chart" style="height:260px"></div></div>
 <div class="panel"><h3>Quarter table</h3><div class="tbl"><table id="qtab"></table></div></div>
</main></div>
<footer>Data: McAuley Lab Amazon Reviews 2023 (amazon-reviews-2023.github.io); SEC EDGAR XBRL &amp; filing index; Yahoo Finance via yfinance.
Tone: prompts/tone_v1.md scored by Claude via Claude Code. Last updated {{ updated }}.
See <a href="limitations.md">limitations</a> and <a href="REPORT.md">report</a>.<br><b>Research only — not investment advice.</b></footer>
<script>
const DATA = {{ data }};
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const f = (v, d=3) => v===null||v===undefined ? "—" : (+v).toFixed(d);
const pct = v => v===null||v===undefined ? "—" : (100*v).toFixed(1)+"%";
const sel = document.getElementById("co");
DATA.forEach((c,i)=>{const o=document.createElement("option");o.value=i;o.textContent=`${c.ticker} — ${c.company}`;sel.appendChild(o)});
let cur = 0, tab = "map";
try { const s = localStorage.getItem("rt-co"); if (s!==null && DATA[+s]) cur=+s; } catch(e) {}
sel.value = cur;
function layout(extra={}) { return Object.assign({paper_bgcolor:css("--surface"),plot_bgcolor:css("--surface"),
  font:{color:css("--ink"),size:12},margin:{l:50,r:16,t:16,b:70},xaxis:{gridcolor:css("--line"),tickangle:-60,automargin:true},
  yaxis:{gridcolor:css("--line"),zerolinecolor:css("--line")},legend:{orientation:"h",y:1.12},hovermode:"x unified"}, extra); }
const cfg = {displaylogo:false,responsive:true};
function render(){
 const c = DATA[cur]; const Q = c.quarters; const x = Q.map(q=>q.quarter_label);
 document.getElementById("title").textContent = `${c.company} (${c.ticker}) review tone pilot`;
 const k = c.calc;
 document.getElementById("headline").textContent = k ? `Latest complete quarter (${k.label}): mean tone ${f(k.mean)} vs a prior-four-quarter baseline of ${f(k.baseline)}, a change of ${f(k.delta)}, from ${k.n} sampled product reviews — ${k.eligible?"eligible":"insufficient data"}${k.status==="negative_swing"?" — NEGATIVE SWING":""}.` : "No complete quarter.";
 const sum = (a)=>a.reduce((s,v)=>s+(v||0),0);
 document.getElementById("k1").textContent = c.scope.population.toLocaleString();
 document.getElementById("k2").textContent = sum(Q.map(q=>q.n_product_reviews)).toLocaleString();
 document.getElementById("k3").textContent = sum(Q.map(q=>q.n_seller_only)).toLocaleString();
 document.getElementById("k4").textContent = k ? f(k.delta) : "—";
 const s = c.scope;
 document.getElementById("scope").innerHTML = [["Listings",`${s.listings.toLocaleString()} parent ASINs, ${s.families.toLocaleString()} families`],["Brands",s.brands.join(", ")],
  ["Reviews",`${s.population.toLocaleString()} in quarters shown; ${s.scored.toLocaleString()} scored (≤200 / quarter)`],["Range",`${s.first} → ${s.last}`],
  ["Scale","−2 … +2 (rubric tone_v1)"],["Exclusions","seller/shipping-only reviews; quarters with n<30 (this or any of prior 4)"],["Fiscal calendar",s.calendar],["Data cutoff",s.cutoff]]
  .map(([a,b])=>`<span>${a}</span><span>${b}</span>`).join("");
 document.getElementById("calc").textContent = k ? (k.prior.map(p=>`${p.label}: ${f(p.mean)}  (n=${p.n})`).join("\n") +
  `\nbaseline = (${k.prior.map(p=>f(p.mean)).join(" + ")}) / 4\n         = ${f(k.baseline)}\n${k.label}: ${f(k.mean)}  (n=${k.n})\nΔ = ${f(k.mean)} − ${f(k.baseline)} = ${f(k.delta)}\nθ = 0.25 → ${k.status.replace("_"," ")}` + (k.reason?`\n(${k.reason})`:"")) : "—";
 const last8 = Q.slice(-8);
 document.getElementById("qtab-mini").innerHTML = "<tr><th>Quarter</th><th>n</th><th>Tone</th><th>Δ</th></tr>" + last8.map(q=>`<tr><td>${q.quarter_label}</td><td>${q.n_product_reviews}</td><td>${f(q.mean_tone,2)}</td><td class="${q.signal_status==="negative_swing"?"neg":""}">${f(q.delta,2)}</td></tr>`).join("");
 const nIns = Q.filter(q=>q.signal_status==="insufficient_data").length, nSw = Q.filter(q=>q.signal_status==="negative_swing").length, nProv = Q.filter(q=>q.provisional).length;
 document.getElementById("notes").innerHTML = `<p>${Q.length} quarters: ${Q.length-nIns-nProv} eligible, <b>${nIns} insufficient data</b>, ${nProv} provisional (after data cutoff). ${nSw} eligible negative swing(s).</p>` +
  Q.filter(q=>q.sparse_reason).slice(-6).map(q=>`<div class="muted">${q.quarter_label}: ${q.sparse_reason}</div>`).join("");
 // heatmap
 const fams = [...new Set(c.heat.map(h=>h.entity))]; const z = fams.map(fm=>x.map(l=>{const h=c.heat.find(h=>h.entity===fm&&h.quarter_label===l);return h?h.mean_tone:null}));
 const zt = fams.map(fm=>x.map(l=>{const h=c.heat.find(h=>h.entity===fm&&h.quarter_label===l);return h?`n=${h.n_product_reviews}`:""}));
 Plotly.react("p-map",[{type:"heatmap",z,x,y:fams.map(s=>{const v=s.split("|").slice(1).join("|").replace(/^(model|name|title):/,"");return v.length>28?v.slice(0,27)+"…":v}),text:zt,zmin:-2,zmax:2,
  colorscale:[[0,css("--red")],[0.5,css("--surface2")],[1,css("--blue")]],hovertemplate:"%{y}<br>%{x}: tone %{z:.2f} %{text}<extra></extra>",xgap:2,ygap:2,colorbar:{title:"tone"}}],
  layout({margin:{l:220,r:16,t:16,b:70},hovermode:"closest"}),cfg);
 // tone
 const sw = Q.filter(q=>q.signal_status==="negative_swing"), ins = Q.filter(q=>q.signal_status==="insufficient_data");
 Plotly.react("p-tone",[{x,y:Q.map(q=>q.mean_tone),name:"Mean tone",mode:"lines+markers",line:{color:css("--blue"),width:2},marker:{size:7}},
  {x,y:Q.map(q=>q.baseline),name:"Prior-4-quarter baseline",mode:"lines",line:{color:css("--grey"),dash:"dash",width:2}},
  {x:sw.map(q=>q.quarter_label),y:sw.map(q=>q.mean_tone),name:"Negative swing",mode:"markers",marker:{color:css("--red"),size:13,line:{color:css("--surface"),width:2}}},
  {x:ins.map(q=>q.quarter_label),y:ins.map(q=>q.mean_tone),name:"Insufficient data",mode:"markers",marker:{color:css("--surface"),size:9,line:{color:css("--grey"),width:1.5}}}],
  layout({yaxis:{title:"mean tone (−2…+2)",gridcolor:css("--line")}}),cfg);
 // delta
 Plotly.react("p-delta",[{type:"bar",x,y:Q.map(q=>q.delta),marker:{color:Q.map(q=>q.signal_status==="negative_swing"?css("--red"):(q.eligible?css("--blue"):css("--grey")))},
  customdata:Q.map(q=>q.signal_status.replace("_"," ")),hovertemplate:"%{x}: Δ %{y:.3f} (%{customdata})<extra></extra>",name:"Δ"}],
  layout({shapes:[{type:"line",xref:"paper",x0:0,x1:1,y0:-0.25,y1:-0.25,line:{color:css("--red"),dash:"dot",width:1}}],
   annotations:[{xref:"paper",x:0,y:-0.25,text:"θ = −0.25",showarrow:false,yanchor:"bottom",xanchor:"left",font:{size:11,color:css("--ink2")}}],
   yaxis:{title:"Δ tone",gridcolor:css("--line")},showlegend:false}),cfg);
 // compare
 const note = document.getElementById("cmpnote");
 if (c.revenue && c.revenue.length) {
  const rv = c.revenue.filter(r=>r.yoy_growth!==null);
  const lab = r => `FY${String(r.fiscal_year%100).padStart(2,"0")} Q${r.fiscal_quarter}`;
  const tone = Object.fromEntries(Q.map(q=>[q.quarter_label,q.mean_tone]));
  const xr = rv.map(lab).filter(l=>l in tone);
  Plotly.react("p-cmp1",[{x:xr,y:xr.map(l=>tone[l]),name:"Mean tone",line:{color:css("--blue"),width:2}},
   {x:xr,y:xr.map(l=>100*rv.find(r=>lab(r)===l).yoy_growth),name:"Revenue YoY growth, %",line:{color:css("--orange"),width:2},xaxis:"x",yaxis:"y2"}],
   layout({grid:{rows:2,columns:1,pattern:"coupled"},yaxis:{title:"tone",gridcolor:css("--line")},yaxis2:{title:"YoY %",gridcolor:css("--line")}}),cfg);
  note.textContent = "Two panels with separate axes (no dual-axis): tone above, SEC-reported revenue growth below.";
 } else { Plotly.purge("p-cmp1"); note.textContent = "Revenue outcomes not available for this company in this build (see limitations)."; }
 if (c.prices && c.prices.length) {
  const sig = (c.evaluation||[]).filter(e=>["hit","miss","outcome_unavailable"].includes(e.status) && e.delta!==null && e.delta<=-0.25);
  Plotly.react("p-cmp2",[{x:c.prices.map(p=>p.date),y:c.prices.map(p=>p.adj_close),name:`${c.ticker} weekly close`,line:{color:css("--blue"),width:1.5}},
   {x:sig.map(e=>e.signal_date),y:sig.map(e=>{const p=c.prices.find(p=>p.date>=e.signal_date);return p?p.adj_close:null}),mode:"markers",name:"Negative-swing signal",marker:{color:css("--red"),size:11,symbol:"triangle-down"},
    customdata:sig.map(e=>`${e.quarter_label}: ${e.status}`),hovertemplate:"%{customdata}<extra></extra>"}],layout({yaxis:{title:"adjusted close",gridcolor:css("--line")}}),cfg);
 } else Plotly.purge("p-cmp2");
 // counts
 Plotly.react("p-counts",[{type:"bar",x,y:Q.map(q=>q.n_product_reviews),name:"Product reviews",marker:{color:css("--blue")}},
  {type:"bar",x,y:Q.map(q=>q.n_seller_only),name:"Seller/shipping-only",marker:{color:css("--orange")}}],layout({barmode:"stack",bargap:0.25}),cfg);
 document.getElementById("qtab").innerHTML = "<tr><th>Quarter</th><th>Records</th><th>Product</th><th>Tone</th><th>Neg %</th><th>Baseline</th><th>Change</th><th>Status</th><th>Population</th></tr>" +
  Q.slice().reverse().map(q=>`<tr><td>${q.quarter_label}</td><td>${q.n_records}</td><td>${q.n_product_reviews}</td><td>${f(q.mean_tone)}</td><td>${pct(q.pct_negative)}</td><td>${f(q.baseline)}</td><td class="${q.signal_status==="negative_swing"?"neg":""}">${f(q.delta)}</td><td><span class="pill">${q.signal_status.replace("_"," ")}</span></td><td>${(q.n_population||0).toLocaleString()}</td></tr>`).join("");
 showTab();
}
function showTab(){ ["map","tone","delta","compare"].forEach(t=>{document.getElementById("p-"+t).style.display = t===tab?"block":"none"});
 document.querySelectorAll(".tab").forEach(b=>b.classList.toggle("on",b.dataset.t===tab)); window.dispatchEvent(new Event("resize")); }
document.getElementById("tabs").addEventListener("click",e=>{if(e.target.dataset.t){tab=e.target.dataset.t;showTab()}});
sel.addEventListener("change",()=>{cur=+sel.value;try{localStorage.setItem("rt-co",cur)}catch(e){};render()});
document.getElementById("theme").addEventListener("click",()=>{const r=document.documentElement;const dark=getComputedStyle(r).getPropertyValue("--bg").trim()==="#111214";r.dataset.theme=dark?"light":"dark";render()});
if (!document.documentElement.dataset.theme) document.documentElement.dataset.theme = "dark";
render();
</script></body></html>
"""
