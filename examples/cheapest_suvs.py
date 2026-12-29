"""Print the 20 cheapest accident-free diesel SUVs from 2020 on, with EUR prices.

    pip install encardata
    ENCARDATA_API_KEY=ed_live_... python cheapest_suvs.py
"""

from encardata import Encardata

client = Encardata()
page = client.search_cars(
    body_type="suv",
    fuel="diesel",
    year_from=2020,
    accident_free=True,
    sort="price_asc",
    per_page=20,
)
for car in page["data"]:
    eur = car["price"]["eur"]
    print(f'{car["year"]}  {car["title"]:<50} {car["mileage_km"] or 0:>8,} km  {eur:>8,} EUR  {car["url"]}')
print(f'\n{page["meta"]["total"]:,} cars match. Data: encardata.com')
