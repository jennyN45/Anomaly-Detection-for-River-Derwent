
import argparse
import csv
import sys
from typing import Iterable, Mapping, Any

import requests
from requests.adapters import HTTPAdapter, Retry

API_URL = ("https://api.aquasensor.co.uk/aq.php"
           "?op=readings&username=shu"
           "&token=aebbf6305f9fce1d5591ee05a3448eff"
           "&sensorid=sensor022")


def make_session() -> requests.Session:
    s = requests.Session()
    retries = Retry(
        total=5,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
        raise_on_status=False,
    )
    s.mount("https://", HTTPAdapter(max_retries=retries))
    s.headers.update({"User-Agent": "aquasensor-csv/1.0"})
    return s


def fetch(url: str) -> requests.Response:
    session = make_session()
    resp = session.get(url, timeout=20)
    resp.raise_for_status()
    return resp


def is_probably_csv(resp: requests.Response) -> bool:
    ctype = (resp.headers.get("Content-Type") or "").lower()
    # many APIs use text/csv; sometimes text/plain with CSV content
    return ("text/csv" in ctype) or ("application/csv" in ctype)


def write_raw_csv(text: str, out_path: str) -> None:
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        f.write(text)


def rows_from_json(obj: Any) -> Iterable[Mapping[str, Any]]:
    """
    Try to extract tabular rows from a few common JSON shapes:
      - [ {…}, {…}, … ]
      - { "data": [ {…}, … ] }
      - { "readings": [ {…}, … ] }
    """
    if isinstance(obj, list):
        return obj
    if isinstance(obj, dict):
        for key in ("readings", "data", "result", "items"):
            if key in obj and isinstance(obj[key], list):
                return obj[key]
        # if dict of scalars, treat as single row
        if all(not isinstance(v, (list, dict)) for v in obj.values()):
            return [obj]
    raise ValueError("Could not find a list of rows in JSON payload.")


def collect_all_fields(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    fields = set()
    for r in rows:
        fields.update(r.keys())
    return sorted(fields)


def write_rows_to_csv(rows: Iterable[Mapping[str, Any]], out_path: str) -> None:
    # We need to iterate twice to gather headers; convert to list
    rows = list(rows)
    if not rows:
        # create empty file with no data but valid CSV header (none)
        open(out_path, "w", encoding="utf-8").close()
        return

    headers = collect_all_fields(rows)
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            # coerce nested structures to JSON strings for CSV safety
            cleaned = {
                k: (v if isinstance(v, (str, int, float, type(None), bool)) else str(v))
                for k, v in r.items()
            }
            writer.writerow(cleaned)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=API_URL, help="API endpoint")
    parser.add_argument("--out", default="readings.csv", help="Output CSV file path")
    args = parser.parse_args()

    try:
        resp = fetch(args.url)

        if is_probably_csv(resp):
            # API already returned CSV; write as-is
            write_raw_csv(resp.text, args.out)
            print(f"Saved CSV (raw) → {args.out}")
            return

        # Else assume JSON and convert to CSV
        try:
            payload = resp.json()
        except ValueError as e:
            # Not JSON and not CSV -> write the text for inspection
            fallback = args.out if args.out.endswith(".csv") else (args.out + ".csv")
            write_raw_csv(resp.text, fallback)
            print("Warning: response was not JSON. Saved raw text to inspect:")
            print(f"→ {fallback}")
            sys.exit(1)

        rows = rows_from_json(payload)
        write_rows_to_csv(rows, args.out)
        print(f"Saved CSV (from JSON) → {args.out}")

    except requests.HTTPError as e:
        print(f"HTTP error {e.response.status_code}: {e.response.text[:300]}", file=sys.stderr)
        sys.exit(2)
    except requests.RequestException as e:
        print(f"Network error: {e}", file=sys.stderr)
        sys.exit(3)
    except Exception as e:
        print(f"Unexpected error: {e}", file=sys.stderr)
        sys.exit(4)


if __name__ == "__main__":
    main()
