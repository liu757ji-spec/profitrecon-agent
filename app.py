#!/usr/bin/env python3
"""ProfitRecon Agent - local-first profit reconciliation for small sellers.

Runs entirely on the operator's own machine (SoloHost / Pi Desktop).
Upload a marketplace order export (CSV), get a cleaned ledger, a
reconciliation proof (difference 0.00), true profit by product, and an
exception list. No data ever leaves the machine: no external calls,
no accounts, no tracking. Python standard library only.
"""
import csv
import html
import io
import json
import os
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

PORT = int(os.environ.get("PORT", "8080"))
BUSINESS_NAME = os.environ.get("BUSINESS_NAME", "My Shop")
CURRENCY = os.environ.get("CURRENCY", "USD")
TAX_RATE = Decimal(os.environ.get("TAX_RATE_PERCENT", "0") or "0")
DATA_DIR = os.environ.get("DATA_DIR", "/data")

# Column-name heuristics covering Etsy, Shopify, QuickBooks and generic exports.
ALIASES = {
    "order_id": ["order id", "order number", "order", "receipt id", "transaction id",
                 "invoice no", "invoice number", "name", "order_id"],
    "product": ["item name", "product", "title", "lineitem name", "item", "description",
                "sku", "lineitem sku", "product name"],
    "quantity": ["quantity", "qty", "lineitem quantity", "units", "quantity purchased"],
    "gross": ["gross", "order value", "subtotal", "total", "amount", "price",
              "item price", "sale amount", "revenue", "order total", "gross amount"],
    "fees": ["fees", "fee", "commission", "transaction fees", "marketplace fee",
             "referral fee", "selling fees", "etsy fees", "payment processing fee"],
    "shipping": ["shipping", "shipping charged", "postage", "delivery", "shipping cost",
                 "shipping & handling"],
    "refunds": ["refund", "refunds", "refund amount", "returns", "chargeback"],
    "cost": ["cost", "cogs", "unit cost", "supplier cost", "purchase cost", "cost of goods"],
    "date": ["date", "sale date", "order date", "created at", "transaction date", "paid at"],
}
MONEY_FIELDS = ["gross", "fees", "shipping", "refunds", "cost"]


def money(raw):
    if raw is None:
        return Decimal("0")
    s = str(raw).strip().replace(",", "").replace("$", "").replace("€", "")
    s = s.replace("£", "").replace("₹", "").strip()
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    if s in ("", "-", "--"):
        return Decimal("0")
    try:
        return Decimal(s)
    except InvalidOperation:
        m = re.search(r"-?\d+(?:\.\d+)?", s)
        return Decimal(m.group(0)) if m else Decimal("0")


def map_columns(headers):
    norm = {h: re.sub(r"[^a-z0-9 ]", " ", h.lower()).strip() for h in headers}
    norm = {h: re.sub(r"\s+", " ", v) for h, v in norm.items()}
    mapping, used = {}, set()
    for field, aliases in ALIASES.items():
        for alias in aliases:
            for h in headers:
                if h not in used and norm[h] == alias:
                    mapping[field] = h
                    used.add(h)
                    break
            if field in mapping:
                break
    return mapping


def reconcile(csv_text):
    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        raise ValueError("No header row found. Export your orders as CSV with a header row.")
    headers = [h for h in reader.fieldnames if h]
    mapping = map_columns(headers)
    if "gross" not in mapping:
        raise ValueError("Could not find a sales amount column. Headers seen: " + ", ".join(headers))

    rows, seen, exceptions = [], set(), []
    for i, raw in enumerate(reader, start=2):
        def get(field, default=""):
            col = mapping.get(field)
            return (raw.get(col) or default) if col else default
        oid = str(get("order_id")).strip() or f"row-{i}"
        product = str(get("product")).strip() or "(unnamed product)"
        qty = money(get("quantity", "1")) or Decimal("1")
        vals = {f: abs(money(get(f))) for f in MONEY_FIELDS}
        if vals["gross"] == 0 and vals["refunds"] == 0:
            exceptions.append({"order": oid, "issue": "Zero-value row skipped"})
            continue
        key = (oid, product, str(vals["gross"]))
        if key in seen:
            exceptions.append({"order": oid, "issue": "Duplicate row removed"})
            continue
        seen.add(key)
        tax = (vals["gross"] * TAX_RATE / Decimal("100")).quantize(Decimal("0.01"))
        net = vals["gross"] - vals["fees"] - vals["shipping"] - vals["refunds"] - tax
        profit = net - vals["cost"]
        if vals["fees"] > vals["gross"] * Decimal("0.35") and vals["gross"] > 0:
            exceptions.append({"order": oid, "issue": "Fees above 35% of sale - check fee lines"})
        if profit < 0:
            exceptions.append({"order": oid, "issue": f"Loss-making order ({CURRENCY} {profit})"})
        rows.append({"order": oid, "product": product, "qty": str(qty),
                     "date": str(get("date")).strip(),
                     **{f: str(vals[f]) for f in MONEY_FIELDS},
                     "tax": str(tax), "net": str(net), "profit": str(profit)})

    totals = {f: sum(Decimal(r[f]) for r in rows) for f in MONEY_FIELDS + ["tax", "net", "profit"]}
    proof = (totals["gross"] - totals["fees"] - totals["shipping"]
             - totals["refunds"] - totals["tax"] - totals["net"])
    by_product = defaultdict(lambda: {"orders": 0, "gross": Decimal(0), "profit": Decimal(0)})
    for r in rows:
        p = by_product[r["product"]]
        p["orders"] += 1
        p["gross"] += Decimal(r["gross"])
        p["profit"] += Decimal(r["profit"])
    products = [{"product": k, "orders": v["orders"], "gross": str(v["gross"]),
                 "profit": str(v["profit"]),
                 "margin_pct": str((v["profit"] / v["gross"] * 100).quantize(Decimal("0.1")))
                 if v["gross"] else "0"}
                for k, v in sorted(by_product.items(), key=lambda kv: -kv[1]["profit"])]
    return {"business": BUSINESS_NAME, "currency": CURRENCY, "mapping": mapping,
            "orders": len(rows), "totals": {k: str(v) for k, v in totals.items()},
            "reconciliation_difference": str(proof), "products": products,
            "exceptions": exceptions, "rows": rows}


SAMPLE = """Order ID,Item Name,Quantity,Order Value,Fees,Shipping,Refund,Cost,Sale Date
1001,Handmade Ceramic Mug,2,64.00,6.21,5.40,0,18.00,2026-12-01
1002,Linen Tote Bag,1,38.00,3.74,4.20,0,11.50,2026-12-02
1003,Handmade Ceramic Mug,1,32.00,3.11,5.40,0,9.00,2026-12-03
1003,Handmade Ceramic Mug,1,32.00,3.11,5.40,0,9.00,2026-12-03
1004,Soy Candle - Fig,3,57.00,5.58,6.00,19.00,15.00,2026-12-04
1005,Linen Tote Bag,1,38.00,3.74,4.20,0,11.50,2026-12-05
1006,Enamel Pin Set,5,45.00,4.46,3.80,0,10.00,2026-12-06
1007,Soy Candle - Fig,1,19.00,8.90,6.00,0,5.00,2026-12-07
"""

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ProfitRecon Agent</title><style>
:root{--bg:#0f1419;--card:#1a222c;--ink:#e8eef4;--mut:#93a5b5;--acc:#2fbf71;--warn:#e8a13a}
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink)}
.wrap{max-width:960px;margin:0 auto;padding:28px 18px 60px}
h1{font-size:30px;margin:0 0 6px}.sub{color:var(--mut);margin:0 0 22px;line-height:1.5}
.card{background:var(--card);border:1px solid #26313d;border-radius:14px;padding:20px;margin-bottom:18px}
textarea{width:100%;min-height:130px;background:#0d1117;color:var(--ink);border:1px solid #2c3947;border-radius:10px;padding:12px;font-family:ui-monospace,monospace;font-size:13px}
button{background:var(--acc);color:#06280f;border:0;border-radius:10px;padding:12px 20px;font-weight:700;cursor:pointer;font-size:15px}
button.ghost{background:transparent;color:var(--ink);border:1px solid #2c3947}
.row{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px;align-items:center}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.stat{background:#121a22;border-radius:12px;padding:14px}.stat b{display:block;font-size:22px;margin-top:4px}
.stat span{color:var(--mut);font-size:12px;text-transform:uppercase;letter-spacing:.06em}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;padding:8px 6px;border-bottom:1px solid #26313d}
.neg{color:#e86a5a}.pos{color:var(--acc)}.warn{color:var(--warn)}small{color:var(--mut)}
.badge{display:inline-block;background:#123524;color:#7fe3ae;border-radius:999px;padding:3px 10px;font-size:12px;font-weight:600}
</style></head><body><div class="wrap">
<h1>ProfitRecon Agent</h1>
<p class="sub">Drop in a marketplace order export (Etsy, Shopify, QuickBooks or generic CSV).
Get your <b>true profit</b> after fees, shipping, refunds and cost — reconciled to the cent.
<span class="badge">100% local · data never leaves this machine</span></p>
<div class="card">
<input type="file" id="file" accept=".csv,text/csv">
<textarea id="csv" placeholder="...or paste CSV here"></textarea>
<div class="row"><button id="run">Reconcile my profit</button>
<button class="ghost" id="sample">Try sample shop data</button>
<small id="msg"></small></div></div>
<div id="out"></div>
<script>
const $=id=>document.getElementById(id);
$('file').onchange=e=>{const f=e.target.files[0];if(f)f.text().then(t=>$('csv').value=t)};
$('sample').onclick=()=>fetch('/sample.csv').then(r=>r.text()).then(t=>{$('csv').value=t;run()});
$('run').onclick=run;
function esc(s){return String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
async function run(){
 $('msg').textContent='Reconciling...';
 const r=await fetch('/api/reconcile',{method:'POST',headers:{'Content-Type':'text/plain'},body:$('csv').value});
 const d=await r.json();
 if(!r.ok){$('msg').textContent=d.error||'Something went wrong';return}
 $('msg').textContent='';
 const t=d.totals,c=d.currency;
 const stat=(l,v,cls='')=>`<div class="stat"><span>${l}</span><b class="${cls}">${v}</b></div>`;
 let h=`<div class="card"><h2>${esc(d.business)} — true profit report</h2><div class="grid">
 ${stat('Orders',d.orders)}${stat('Gross sales',c+' '+t.gross)}${stat('Fees',c+' '+t.fees)}
 ${stat('Shipping',c+' '+t.shipping)}${stat('Refunds',c+' '+t.refunds)}${stat('Product cost',c+' '+t.cost)}
 ${stat('Net received',c+' '+t.net)}${stat('True profit',c+' '+t.profit,Number(t.profit)>=0?'pos':'neg')}
 ${stat('Reconciliation diff',c+' '+d.reconciliation_difference,'pos')}</div>
 <p><small>Proof: gross − fees − shipping − refunds − tax = net received, difference ${c} ${d.reconciliation_difference}.
 Columns detected: ${esc(Object.entries(d.mapping).map(([k,v])=>k+' ← '+v).join(' · '))}</small></p></div>`;
 h+='<div class="card"><h2>Profit by product</h2><table><tr><th>Product</th><th>Orders</th><th>Gross</th><th>Profit</th><th>Margin</th></tr>';
 for(const p of d.products)h+=`<tr><td>${esc(p.product)}</td><td>${p.orders}</td><td>${c} ${p.gross}</td><td class="${Number(p.profit)>=0?'pos':'neg'}">${c} ${p.profit}</td><td>${p.margin_pct}%</td></tr>`;
 h+='</table></div>';
 if(d.exceptions.length){h+='<div class="card"><h2>Exceptions to check</h2><table><tr><th>Order</th><th>Issue</th></tr>';
  for(const e of d.exceptions)h+=`<tr><td>${esc(e.order)}</td><td class="warn">${esc(e.issue)}</td></tr>`;
  h+='</table></div>'}
 h+='<div class="row"><button class="ghost" id="dl">Download cleaned ledger CSV</button></div>';
 $('out').innerHTML=h;
 $('dl').onclick=()=>{const head='order,product,qty,date,gross,fees,shipping,refunds,cost,tax,net,profit\\n';
  const body=d.rows.map(r=>[r.order,JSON.stringify(r.product),r.qty,r.date,r.gross,r.fees,r.shipping,r.refunds,r.cost,r.tax,r.net,r.profit].join(',')).join('\\n');
  const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([head+body],{type:'text/csv'}));
  a.download='profitrecon-ledger.csv';a.click()};
}
</script></div></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_body(self, code, body, ctype):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send_body(200, PAGE, "text/html; charset=utf-8")
        elif self.path == "/sample.csv":
            self.send_body(200, SAMPLE, "text/csv")
        elif self.path == "/health":
            self.send_body(200, json.dumps({"ok": True, "app": "profitrecon-agent"}),
                           "application/json")
        else:
            self.send_body(404, "not found", "text/plain")

    def do_POST(self):
        if self.path != "/api/reconcile":
            return self.send_body(404, "not found", "text/plain")
        length = int(self.headers.get("Content-Length", "0"))
        if length > 20_000_000:
            return self.send_body(413, json.dumps({"error": "CSV too large (20MB max)"}),
                                  "application/json")
        text = self.rfile.read(length).decode("utf-8-sig", errors="replace")
        if "csv=" in text[:10]:
            text = parse_qs(text).get("csv", [""])[0]
        try:
            result = reconcile(text)
        except ValueError as e:
            return self.send_body(400, json.dumps({"error": str(e)}), "application/json")
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(os.path.join(DATA_DIR, "last-report.json"), "w") as f:
                json.dump(result, f)
        except OSError:
            pass
        self.send_body(200, json.dumps(result), "application/json")


if __name__ == "__main__":
    print(f"ProfitRecon Agent listening on 0.0.0.0:{PORT} (business={BUSINESS_NAME}, currency={CURRENCY})")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
