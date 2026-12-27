# ProfitRecon Agent — SoloHost package (Pi Next)

Local-first true-profit reconciliation for small online sellers, packaged for
**SoloHost on Pi Desktop**. Upload a marketplace order export (Etsy, Shopify,
QuickBooks or generic CSV) and get profit after fees, shipping, refunds, tax
withheld and product cost — reconciled to the cent, with an exception list
(duplicates, loss-making orders, abnormal fee lines) and a downloadable
cleaned ledger. Everything runs on the operator's own machine; no sales data
ever leaves it. That is exactly what SoloHost is for: useful software,
self-hosted, distributed to Pi Desktop / Node operators.

## Files

| File | Role |
| --- | --- |
| `app.py` | The app. Python 3 standard library only — no dependencies, no external calls. |
| `Dockerfile` | Builds the public image `ghcr.io/liu757ji-spec/profitrecon-agent:0.1.0` (python:3.12-alpine, non-root, healthcheck on `/health`). |
| `docker-compose.yml` | **SoloHost package file 1** — runtime stack. One UI service labeled `pi.ui.primary: "true"`, one loopback port `127.0.0.1:18081:8080`, named volume `profitrecon_data:/data`, pinned image tag, no `build:`. |
| `config_options.yml` | **SoloHost package file 2** — install form: business name, currency, tax-withheld rate. Every field is an env var the app actually reads. |
| `sample-orders.csv` | Fictional demo shop export (also built into the UI as "Try sample shop data"). |
| `video-script.md` | ≤3-minute demo video script (English narration for AI voiceover). |
| `SOLOHOST-PACKAGE.md` | Verified SoloHost contract summary + publish checklist. |

## Run locally (no Docker needed)

```bash
BUSINESS_NAME="Ana's Ceramics" CURRENCY=USD TAX_RATE_PERCENT=0 DATA_DIR=/tmp/profitrecon \
  python3 app.py
# open http://127.0.0.1:8080
```

## Build & publish the image (main session, after Pi account exists)

```bash
docker build -t ghcr.io/liu757ji-spec/profitrecon-agent:0.1.0 .
docker push ghcr.io/liu757ji-spec/profitrecon-agent:0.1.0   # must be public
```

Then in Pi Desktop → SoloHost → new app: paste `docker-compose.yml` and
`config_options.yml` into their fields and submit to get the SoloHost App ID.
Finally submit in the Developer Web Console Hackathon tab before
**2027-01-05 23:59 PST**.

## Verified 2026-12-26

- App run directly with Python 3.12 (this sandbox has no Docker): `/health`
  OK, homepage 200, sample CSV reconciles 7 orders (1 duplicate removed),
  gross 293.00, true profit 123.26, **reconciliation difference 0.00**,
  exceptions flagged (duplicate, fees >35%, loss-making order).
- Shopify-style headers (`Name`, `Lineitem name`, `Subtotal`) auto-mapped.
- SoloHost hosted validator (`POST .../api/apps/validate`, the same validator
  SoloHost runs at publish): **`{"ok": true}`** for this exact file pair.
- Not yet done: Docker image build/push (no Docker here; image name in
  compose is the planned GHCR name), Pi Desktop publish, Console submission,
  video recording/upload. See `SOLOHOST-PACKAGE.md` checklist.
