"""Standalone interactive page (an email attachment, opened in a browser): pick a home, see its full monthly cash flow, and drag the
assumptions. Emails cannot run scripts, so this travels as a file; it needs no network. The JavaScript repeats `breakdown.cash_flow_lines`."""
import base64
import datetime
import html
import json

from src.breakdown import cash_flow_lines, explorer_inputs
from src.candidates import type_label
from src.report import map_html, map_pins

PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Deal Explorer</title>
<style>
:root{--bg:#fafaf8;--card:#fff;--ink:#1d1d1b;--muted:#6b6b66;--line:#e4e3de;--accent:#2f6f5e;--neg:#b3412e;--pos:#2f6f5e;--chip:#f0efe9}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#161615;--card:#1f1f1d;--ink:#ecebe6;--muted:#a3a29b;--line:#34332f;--accent:#7cc4ad;--neg:#f08a76;--pos:#7cc4ad;--chip:#2a2a27}}
:root[data-theme="dark"]{--bg:#161615;--card:#1f1f1d;--ink:#ecebe6;--muted:#a3a29b;--line:#34332f;--accent:#7cc4ad;--neg:#f08a76;--pos:#7cc4ad;--chip:#2a2a27}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.45 -apple-system,"Segoe UI",Roboto,Arial,sans-serif}
.wrap{max-width:1100px;margin:0 auto;padding:16px}h1{font-size:22px;margin:4px 0 2px}.sub{color:var(--muted);font-size:14px;margin-bottom:14px}
.grid{display:grid;grid-template-columns:280px 1fr;gap:16px}@media (max-width:820px){.grid{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}
.list button{display:block;width:100%;text-align:left;background:none;border:1px solid transparent;border-radius:10px;padding:8px 10px;color:var(--ink);cursor:pointer;font:inherit}
.list button:hover{background:var(--chip)}.list button.on{border-color:var(--accent);background:var(--chip)}
.list .a{font-weight:600;font-size:15px}.list .m{font-size:13px;color:var(--muted)}.tag{font-size:11px;background:var(--accent);color:var(--card);border-radius:6px;padding:1px 6px;margin-left:4px}
.head a{color:var(--ink);font-size:20px;font-weight:700;text-decoration:none}.head .m{color:var(--muted);font-size:14px}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:12px 0}@media (max-width:560px){.kpis{grid-template-columns:repeat(2,1fr)}}
.kpi{background:var(--chip);border-radius:10px;padding:8px 10px}.kpi .l{font-size:12px;color:var(--muted)}.kpi .v{font-size:20px;font-weight:700;font-variant-numeric:tabular-nums}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}td{padding:6px 4px;border-bottom:1px solid var(--line)}td.n{text-align:right;white-space:nowrap}
tr.t td{font-weight:700}td.note{color:var(--muted);font-size:13px}.neg{color:var(--neg)}.pos{color:var(--pos)}
.ctl{display:grid;grid-template-columns:1fr 1fr;gap:4px 18px;margin-top:14px}@media (max-width:560px){.ctl{grid-template-columns:1fr}}
.ctl label{display:block;font-size:13px;color:var(--muted)}.ctl .row{display:flex;align-items:center;gap:8px}.ctl input[type=range]{flex:1;accent-color:var(--accent)}
.ctl output{min-width:84px;text-align:right;font-variant-numeric:tabular-nums;font-size:14px}.changed output{color:var(--accent);font-weight:700}
.bar{display:flex;gap:8px;align-items:center;justify-content:space-between;margin-top:12px;flex-wrap:wrap}
.btn{background:var(--chip);border:1px solid var(--line);color:var(--ink);border-radius:8px;padding:6px 12px;cursor:pointer;font:inherit;font-size:14px}
.note{font-size:13px;color:var(--muted)}
.live{display:none}.js .live{display:grid}.js #static{display:none}#static .card{margin-bottom:12px}#static h2{font-size:17px;margin:0 0 2px}
</style></head><body><div class="wrap">
<h1>Deal Explorer</h1><div class="sub">__SUBTITLE__</div>__MAP__
<div id="static"><p class="note">This preview cannot run the calculator. To drag the numbers, open this file in a browser (Safari or Chrome: share, then "Open in"). Every home's cash flow at the report's assumptions:</p>__STATIC__</div>
<div class="grid live"><div class="card list" id="list"></div><div class="card" id="detail"></div></div>
<p class="note">Same formulas as the emailed report. Starting values are the report's assumptions; dragging changes only this page. Rent is an estimate unless noted.</p>
</div>
<script>
document.documentElement.classList.add("js");
const HOMES = __DATA__;
const SLIDERS = [
  ["rent","Rent / month",v=>[Math.round(v*0.6),Math.round(v*1.4),25],"$"],
  ["price","Purchase price",v=>[Math.round(v*0.7/5000)*5000,Math.round(v*1.15/5000)*5000,1000],"$"],
  ["rate_pct","Interest rate",()=>[3,10,0.125],"%"],
  ["down_pct","Down payment",()=>[3.5,50,0.5],"%"],
  ["tax_annual","Property tax / year",v=>[0,Math.max(2000,Math.round(v*2.5/100)*100),50],"$"],
  ["insurance_pct","Insurance (% of price / yr)",()=>[0,1.5,0.05],"%"],
  ["vacancy_pct","Vacancy",()=>[0,15,0.5],"%"],
  ["maintenance_pct","Repairs and capex reserve (% of rent)",()=>[0,25,0.5],"%"],
  ["management_pct","Management (% of rent)",()=>[0,12,0.5],"%"],
  ["management_flat","Management flat fee / month",()=>[0,300,5],"$"],
  ["utilities","Owner-paid utilities / month",()=>[0,600,5],"$"],
  ["hoa","HOA / month",()=>[0,400,5],"$"],
];
const fmt = (x,d=0)=>(x<0?"-":"")+"$"+Math.abs(x).toLocaleString(undefined,{maximumFractionDigits:d,minimumFractionDigits:d});
const trim = t=>t.includes(".")?t.replace(/0+$/,"").replace(/\.$/,""):t;
const pct = (x,d=1)=>(x>0?"+":"")+x.toFixed(d)+"%";
function payment(loan,ratePct,years){const r=ratePct/1200,n=years*12;return r===0?loan/n:loan*r*Math.pow(1+r,n)/(Math.pow(1+r,n)-1);}
function compute(i){
  const loan=i.price*(1-i.down_pct/100), mortgage=payment(loan,i.rate_pct,i.term_years), rent=i.rent;
  const ex=[["Vacancy",rent*i.vacancy_pct/100,i.vacancy_pct+"% of rent"],["Repairs and capex reserve",rent*i.maintenance_pct/100,i.maintenance_pct+"% of rent"],
    ["Management",rent*i.management_pct/100+i.management_flat,(i.management_pct?i.management_pct+"% of rent":"")+(i.management_flat?" + "+fmt(i.management_flat):"")],
    ["Property tax",i.tax_annual/12,fmt(i.tax_annual)+"/yr"],["Insurance",i.price*i.insurance_pct/1200+i.insurance_flat,i.insurance_pct?i.insurance_pct+"% of price/yr":""],
    ["HOA",i.hoa,""],["Owner-paid utilities",i.utilities,"water/sewer"]];
  const noi=rent-ex.reduce((s,e)=>s+e[1],0), cf=noi-mortgage, invested=i.price*(i.down_pct+i.closing_pct)/100;
  // Price at which cash flow is zero: everything that scales with price moves together (tax only where the county reassesses at sale).
  const share=1-(i.vacancy_pct+i.maintenance_pct+i.management_pct)/100, taxRate=i.tax_follows_price?i.tax_annual/i.price:0;
  const perDollar=(1-i.down_pct/100)*payment(1,i.rate_pct,i.term_years)+(taxRate+i.insurance_pct/100)/12;
  const fixed=i.hoa+i.utilities+i.management_flat+i.insurance_flat+(i.tax_follows_price?0:i.tax_annual/12);
  return {rent,ex,noi,mortgage,cf,loan,invested,cap:noi*12/i.price*100,coc:cf*12/invested*100,principal:mortgage-loan*i.rate_pct/1200,breakeven:(rent*share-fixed)/perDollar};
}
let cur=0, state=null;
function renderList(){
  document.getElementById("list").innerHTML=HOMES.map((h,k)=>{const r=compute(h.inputs);
    return `<button class="${k===cur?"on":""}" data-k="${k}"><div class="a">${h.address}${h.requested?'<span class="tag">requested</span>':""}</div>
    <div class="m">${h.area} · ${fmt(h.inputs.price)} · <span class="${r.cf<0?"neg":"pos"}">${fmt(r.cf)}/mo</span></div></button>`}).join("");
  document.querySelectorAll("#list button").forEach(b=>b.onclick=()=>{cur=+b.dataset.k;renderList();renderDetail();});
}
function renderDetail(){
  const h=HOMES[cur]; state={...h.inputs};
  const ctl=SLIDERS.map(([k,label,range])=>{const [lo,hi,step]=range(h.inputs[k]);const v=state[k];
    return `<div id="c_${k}"><label for="s_${k}">${label}</label><div class="row"><input type="range" id="s_${k}" data-k="${k}" min="${lo}" max="${Math.max(hi,v)}" step="${step}" value="${v}"><output></output></div></div>`}).join("");
  document.getElementById("detail").innerHTML=`<div class="head"><a href="${h.url}" target="_blank" rel="noopener">${h.address}</a>
    <div class="m">${h.area} · ${h.facts}</div></div><div class="kpis" id="kpis"></div><table id="lines"></table><div class="ctl">${ctl}</div>
    <div class="bar"><span class="note">${h.notes}</span><button class="btn" id="reset">Reset to report values</button></div>`;
  document.querySelectorAll(".ctl input").forEach(el=>el.oninput=()=>{
    const k=el.dataset.k, v=parseFloat(el.value);
    if(k==="price"&&state.tax_follows_price){state.tax_annual=Math.round(state.tax_annual*v/state.price);document.getElementById("s_tax_annual").value=state.tax_annual;}
    state[k]=v; update();});
  document.getElementById("reset").onclick=renderDetail;
  update();
}
function update(){
  const h=HOMES[cur], r=compute(state), cls=x=>x<0?"neg":"pos";
  document.getElementById("kpis").innerHTML=`<div class="kpi"><div class="l">Cash flow / mo</div><div class="v ${cls(r.cf)}">${fmt(r.cf)}</div></div>
    <div class="kpi"><div class="l">Cash-on-cash</div><div class="v ${cls(r.coc)}">${pct(r.coc)}</div></div>
    <div class="kpi"><div class="l">Cap rate</div><div class="v">${r.cap.toFixed(1)}%</div></div>
    <div class="kpi"><div class="l">Zero cash-flow price</div><div class="v">${fmt(Math.round(r.breakeven/1000)*1000)}</div></div>`;
  document.getElementById("lines").innerHTML=[`<tr class="t"><td>Rent</td><td class="n">${fmt(r.rent)}</td><td class="note">${state.rent===h.inputs.rent?h.rent_note:"adjusted"}</td></tr>`]
    .concat(r.ex.filter(e=>e[1]).map(e=>`<tr><td>− ${e[0]}</td><td class="n">${fmt(-e[1])}</td><td class="note">${e[2]}</td></tr>`))
    .concat([`<tr class="t"><td>Net operating income</td><td class="n">${fmt(r.noi)}</td><td class="note">cap rate ${r.cap.toFixed(1)}%</td></tr>`,
      `<tr><td>− Mortgage (principal + interest)</td><td class="n">${fmt(-r.mortgage)}</td><td class="note">${fmt(r.loan)} at ${state.rate_pct}%, ${state.term_years} yr; ${fmt(r.principal)} is principal in month 1</td></tr>`,
      `<tr class="t"><td>Cash flow</td><td class="n ${cls(r.cf)}">${fmt(r.cf)}</td><td class="note">${fmt(r.cf*12)}/yr on ${fmt(r.invested)} invested (${state.down_pct}% down + ${state.closing_pct}% closing)</td></tr>`]).join("");
  SLIDERS.forEach(([k,,range,unit])=>{const step=range(h.inputs[k])[2], v=state[k], box=document.getElementById("c_"+k);
    box.className=Math.abs(v-h.inputs[k])>1e-9?"changed":"";
    box.querySelector("output").textContent=unit==="$"?fmt(v):trim(v.toFixed(step<0.1?3:(step<1?1:0)))+"%";});
  const btn=document.querySelector(`#list button[data-k="${cur}"] .m span`); if(btn){btn.textContent=fmt(r.cf)+"/mo";btn.className=cls(r.cf);}
}
renderList();renderDetail();
</script></body></html>"""


def home_entry(c, cfg, requested=False):
    beds = f'{c["beds"]:.0f} bd' if c.get("beds") else ""
    facts = " · ".join(x for x in (type_label(c), beds, f'{c["sqft"]:,.0f} sqft' if c.get("sqft") else "", f'built {c["year_built"]}') if x)
    rent_note = c.get("rent_note") or (f'model estimate, range ${c["rent_low"]:,}-${c["rent_high"]:,}' if c.get("rent_low") else "estimate")
    fixed_bill = cfg.get("tax_actual_rules", {}).get("bill_carries_over") and not c.get("tax_floored")
    notes = f'Tax: {c.get("tax_source", "")}. ' + ("Price changes leave the tax bill as is (the county does not reassess at sale)."
                                                   if fixed_bill else "Tax scales with price.")
    return {"address": c["address"], "area": c["city"], "url": c.get("url") or "#", "facts": facts, "rent_note": rent_note,
            "notes": notes, "requested": requested, "inputs": explorer_inputs(c, cfg)}


def static_card(h):
    """The same breakdown as plain HTML, for viewers that never run scripts (phone attachment previews)."""
    e = html.escape
    rent, expenses, noi, mortgage, cash_flow, s = cash_flow_lines(h["inputs"])
    money = lambda x: f'{"-" if x < 0 else ""}${abs(x):,.0f}'
    rows = [("Rent", rent, h["rent_note"], True)] + [(f"− {label}", -v, "", False) for label, v in expenses if v] + [
        ("Net operating income", noi, f'cap rate {s["cap_rate_pct"]:.1f}%', True), ("− Mortgage", -mortgage, f'{h["inputs"]["rate_pct"]:g}%, {h["inputs"]["down_pct"]:g}% down', False),
        ("Cash flow", cash_flow, f'cash-on-cash {s["cash_on_cash_pct"]:+.1f}%; zero at {money(round(s["breakeven_price"], -3))}', True)]
    body = "".join(f'<tr class="{"t" if bold else ""}"><td>{e(label)}</td><td class="n{" neg" if v < 0 and bold else ""}">{money(v)}</td><td class="note">{e(note)}</td></tr>'
                   for label, v, note, bold in rows)
    tag = '<span class="tag">requested</span>' if h["requested"] else ""
    return (f'<div class="card"><h2>{e(h["address"])}{tag}</h2><div class="note">{e(h["area"])} · {money(h["inputs"]["price"])} · {e(h["facts"])}</div>'
            f'<table>{body}</table></div>')


def render_explorer(shortlist, requested, cfg, map_png=None):
    """`requested` homes (the operator asked for their breakdown) come first, then the shortlist without duplicates."""
    seen = {c.get("property_id") for c in requested}
    homes = [home_entry(c, cfg, True) for c in requested] + [home_entry(c, cfg) for c in shortlist if not c.get("property_id") or c.get("property_id") not in seen]
    data = json.dumps(homes).replace("</", "<\\/")
    subtitle = html.escape(f"Deal screen {datetime.date.today().isoformat()}: {len(homes)} homes. Pick one, then drag any assumption.")
    return PAGE.replace("__DATA__", data).replace("__SUBTITLE__", subtitle).replace("__MAP__", map_html(map_pins(shortlist, requested), "data:image/png;base64," + base64.b64encode(map_png).decode()) if map_png else "").replace("__STATIC__", "".join(static_card(h) for h in homes))
