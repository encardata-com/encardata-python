# encardata: Encar API for Python

[![PyPI](https://img.shields.io/pypi/v/encardata.svg)](https://pypi.org/project/encardata/)
[![Python](https://img.shields.io/pypi/pyversions/encardata.svg)](https://pypi.org/project/encardata/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

The Python client for **[encardata.com](https://encardata.com/encar-api)**, an independent **Encar API** that is not affiliated with Encar. It gives you the used cars listed on **Encar.com**, Korea's largest used-car marketplace, as clean English JSON. Each listing has:

- prices in KRW and EUR
- full-resolution photos
- options
- the Encar performance inspection and the insurance accident history
- VIN, seller and sold date

New and changed listings are picked up every few minutes.

It has no dependencies (standard library only), is typed, and works on Python 3.8+.

```bash
pip install encardata
```

## Quick start

Get a free key at **[encardata.com/account/register](https://encardata.com/account/register)**. There's no card, and the key is shown at once.

```python
from encardata import Encardata

client = Encardata("ed_live_...")          # or set ENCARDATA_API_KEY

page = client.search_cars(
    q="sorento",
    year_from=2020,
    fuel="diesel",
    accident_free=True,
    sort="price_asc",
    per_page=10,
)
for car in page["data"]:
    print(car["year"], car["title"], car["mileage_km"], "km", car["price"]["eur"], "EUR")

print(page["meta"]["total"], "matching cars")
```

Some endpoints work without a key:

```python
Encardata().stats()   # live listings, new today, sold today, KRW-EUR rate
Encardata().status()  # crawl, change feed, API and webhook status
```

## What you can do

| Task | Method | Endpoint |
|---|---|---|
| Search listings (20+ filters, 9 sort orders) | `search_cars(**filters)`, `iter_cars(...)` | `GET /cars` |
| Full car detail: options, inspection, insurance history | `get_car(id)` | `GET /cars/{id}` |
| Look up by Encar listing id | `get_car_by_encar_id(encar_id)` | `GET /cars/by-encar-id/{id}` |
| Look up by VIN | `get_car_by_vin(vin)` | `GET /cars/by-vin/{vin}` |
| Cars checked on site by an inspector | `inspections()`, `get_inspection(id)` | `GET /inspections` |
| Manufacturers, models and generations with live counts | `manufacturers()`, `models(id)`, `generations(id)` | `GET /manufacturers` ... |
| Option codes and filter values | `options()`, `vocabulary()` | `GET /options`, `/vocabulary` |
| Added, changed and sold cars since a cursor (Pro) | `changes()`, `iter_changes(follow=True)` | `GET /changes` |
| Signed webhooks (Pro) | `create_webhook(url)`, `verify_signature(...)` | `POST /webhooks` |
| Nightly full-catalog dumps (Enterprise) | `dumps()`, `download_dump(name, path, sha256)` | `GET /dumps` |
| Your plan, limits and usage | `me()` | `GET /me` |

### Walk every result

```python
kia = next(m for m in client.manufacturers() if m["name"] == "Kia")
for car in client.iter_cars(manufacturer_id=kia["id"], year_from=2021, max_items=1000):
    save(car)
```

### Car detail

```python
car = client.get_car_by_encar_id("39561234")
car["options"]          # decoded option list
car["inspection"]       # Encar performance inspection
car["insurance"]        # accident and owner history
car["images"]["hd"]     # full-resolution photo URLs
```

### Stay in sync with the change feed (Pro)

```python
cursor = load_cursor()  # None on the first run
for event in client.iter_changes(after=cursor, since="2026-12-01T00:00:00Z", only_catalog=True, follow=True):
    if event["type"] == "car.removed":
        mark_sold(event["encar_id"])
    else:
        upsert(event["car"])
    save_cursor(event["cursor"])
```

### Receive webhooks (Pro)

```python
from encardata import parse_webhook, SignatureError

# Flask example: pass the raw body, before any JSON parsing
@app.post("/encardata-webhook")
def hook():
    try:
        batch = parse_webhook(SECRET, request.get_data(), request.headers.get("X-Encardata-Signature"))
    except SignatureError:
        return "bad signature", 400
    for event in batch["events"]:
        handle(event)
    return "", 204
```

## Errors and limits

Every API error raises a subclass of `EncardataError` with `.code`, `.status`, `.message` and `.docs`:

- `AuthenticationError`: `missing_api_key`, `invalid_api_key`, `client_suspended`
- `PlanError`: `plan_upgrade_required` (the feature needs a higher plan)
- `RateLimitError`: `rate_limited` or `daily_quota_exceeded`. Per-minute 429s are retried automatically, honouring `Retry-After`.
- `NotFoundError`, `ValidationError`, `CursorExpiredError`

After each call, `client.rate_limit` holds the `X-RateLimit-*` and `X-Quota-*` headers.

## Plans

| Plan | Price | Requests | What you get |
|---|---|---|---|
| Free | €0 | 500 / day | catalog (listings 7+ days old, attribution required) |
| Starter | €29 / month | 20,000 / day | + photos, options |
| Pro | €79 / month | 150,000 / day | + history, sold cars, change feed, webhooks |
| Enterprise | €149 / month | 1,000,000 / day | + nightly dumps, inspected cars |

See the current prices at [encardata.com/pricing](https://encardata.com/pricing).

## Command line

```bash
encardata stats
encardata cars --q "grandeur" --year-from 2021 --per-page 5
encardata car 39561234 --encar
```

## Links

- Encar API overview: https://encardata.com/encar-api
- Guide and recipes for this client: https://encar.dev/python/
- Interactive docs: https://api.encardata.com/v1/docs
- OpenAPI spec: https://api.encardata.com/v1/openapi.json
- JavaScript / TypeScript client: https://github.com/encardata-com/encardata-js
- Service status: https://encardata.com/status

encardata.com is an independent service and is not affiliated with Encar.com or SK Encar.
