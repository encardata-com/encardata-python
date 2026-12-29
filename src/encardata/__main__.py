"""Small command line: ``encardata stats``, ``encardata cars --q sorento``."""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from .client import Encardata
from .errors import EncardataError


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="encardata", description="Encar.com listings as JSON (encardata.com).")
    parser.add_argument("--api-key", help="API key (default: $ENCARDATA_API_KEY)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("stats", help="live dataset numbers (no key needed)")
    sub.add_parser("status", help="service status (no key needed)")
    sub.add_parser("me", help="your plan, limits and usage")
    sub.add_parser("manufacturers", help="manufacturers with live counts")

    cars = sub.add_parser("cars", help="search listings")
    cars.add_argument("--q", help="free text, e.g. 'sorento'")
    cars.add_argument("--manufacturer-id", type=int)
    cars.add_argument("--model-id", type=int)
    cars.add_argument("--year-from", type=int)
    cars.add_argument("--year-to", type=int)
    cars.add_argument("--price-eur-to", type=int)
    cars.add_argument("--mileage-to", type=int)
    cars.add_argument("--fuel")
    cars.add_argument("--sort", default="newest")
    cars.add_argument("--per-page", type=int, default=10)

    car = sub.add_parser("car", help="one listing by encardata id, Encar id (--encar) or VIN (--vin)")
    car.add_argument("id")
    group = car.add_mutually_exclusive_group()
    group.add_argument("--encar", action="store_true", help="the id is an Encar listing id")
    group.add_argument("--vin", action="store_true", help="the id is a VIN")

    args = parser.parse_args(argv)
    client = Encardata(api_key=args.api_key)
    try:
        if args.cmd == "stats":
            out = client.stats()
        elif args.cmd == "status":
            out = client.status()
        elif args.cmd == "me":
            out = client.me()
        elif args.cmd == "manufacturers":
            out = client.manufacturers()
        elif args.cmd == "cars":
            out = client.search_cars(
                q=args.q,
                manufacturer_id=args.manufacturer_id,
                model_id=args.model_id,
                year_from=args.year_from,
                year_to=args.year_to,
                price_eur_to=args.price_eur_to,
                mileage_to=args.mileage_to,
                fuel=args.fuel,
                sort=args.sort,
                per_page=args.per_page,
            )
        else:
            if args.encar:
                out = client.get_car_by_encar_id(args.id)
            elif args.vin:
                out = client.get_car_by_vin(args.id)
            else:
                out = client.get_car(args.id)
    except EncardataError as exc:
        print(f"encardata: {exc}", file=sys.stderr)
        return 1
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
