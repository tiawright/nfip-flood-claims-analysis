"""Download OpenFEMA NFIP Redacted Claims and Policies to data/raw/ as JSONL.

As of Nov 2026 the FimaNfipClaims / FimaNfipPolicies endpoints return 404 in
both v3 and v2. FEMA's catalog (v1/OpenFemaDataSets) lists the same datasets
("NFIP Redacted Claims" / "NFIP Redacted Policies") as NfipClaims and
NfipPolicies. Both names are tried, newest API version first.

Pages by id ("id gt <last id>", ordered by id) rather than $skip, so an
interrupted run resumes from its .part file. A finished .jsonl is never
re-downloaded; delete it to force a refresh.
"""

import json
import os
import time
from pathlib import Path

import requests

BASE = "https://www.fema.gov/api/open"
VERSIONS = ["v3", "v2"]
PAGE_SIZE = 10_000
TIMEOUT = (15, 60)  # connect, read: a stalled read fails fast and is retried
RAW = Path(__file__).resolve().parent.parent / "data" / "raw"

DATASETS = [
    {
        "names": ["FimaNfipClaims", "NfipClaims"],
        "state_fields": ["state", "propertyState"],
        "states": ["AL", "MS", "LA", "TX", "FL"],
        "out": "claims_gulf.jsonl",
    },
    {
        "names": ["FimaNfipPolicies", "NfipPolicies"],
        "state_fields": ["propertyState", "state"],
        "states": ["AL"],
        "out": "policies_al.jsonl",
    },
]

session = requests.Session()


def get(url, params, attempts=6):
    """GET with retries on network errors, 429 and 5xx. Returns None on 404."""
    for attempt in range(1, attempts + 1):
        try:
            r = session.get(url, params=params, timeout=TIMEOUT)
            if r.status_code == 404:
                return None
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f"HTTP {r.status_code}")
            if r.status_code != 200:
                raise SystemExit(f"HTTP {r.status_code} from {r.url}\n{r.text[:500]}")
            return r.json()
        except (requests.RequestException, ValueError) as e:
            if attempt == attempts:
                raise
            wait = 2**attempt
            print(f"    retry {attempt} in {wait}s: {e!r}"[:200], flush=True)
            time.sleep(wait)


def find_live(names):
    """First (version, name, field list) that answers a $top=1 call."""
    for version in VERSIONS:
        for name in names:
            body = get(f"{BASE}/{version}/{name}", {"$top": 1})
            found = bool(body and body.get(name))
            print(f"  {version}/{name}: {'live' if found else 'not available'}", flush=True)
            if found:
                return version, name, list(body[name][0])
    raise SystemExit(f"No live endpoint for {names}")


def load_partial(part):
    """Drop an incomplete last line, then return the ids already saved, in order."""
    if not part.exists():
        return []
    ids, good_end, dropped = [], 0, 0
    with part.open("rb") as f:
        for line in f:
            if not line.endswith(b"\n"):
                dropped = len(line)
                break
            ids.append(json.loads(line)["id"])
            good_end += len(line)
    if dropped:
        os.truncate(part, good_end)
    unique = len(set(ids)) == len(ids)
    ordered = all(a < b for a, b in zip(ids, ids[1:]))
    print(f"RESUME: {len(ids):,} complete rows kept, {dropped:,} bytes of incomplete "
          f"last line dropped, unique={unique}, sorted={ordered}", flush=True)
    if not (unique and ordered):
        raise SystemExit(f"{part} has duplicate or unsorted ids; not resuming")
    return ids


def download(ds):
    print(f"\n=== {ds['out']} ===", flush=True)
    if (RAW / ds["out"]).exists():
        print("already complete, skipping", flush=True)
        return
    version, name, fields = find_live(ds["names"])
    print(f"LIVE: {version}/{name}")
    print(f"FIELDS ({len(fields)}): {', '.join(fields)}", flush=True)

    state_field = next((f for f in ds["state_fields"] if f in fields), None)
    if state_field is None:
        raise SystemExit(f"No known state field in: {fields}")
    if len(ds["states"]) == 1:
        where = f"{state_field} eq '{ds['states'][0]}'"
    else:
        where = f"{state_field} in ({','.join(repr(s) for s in ds['states'])})"
    print(f"FILTER: {where}", flush=True)

    url = f"{BASE}/{version}/{name}"
    count = get(url, {"$top": 1, "$select": "id", "$filter": where, "$count": "true"})
    expected = count["metadata"]["count"]
    print(f"API reports {expected:,} matching rows", flush=True)
    if not expected:
        raise SystemExit(f"0 rows for '{where}'; check field names above")

    # Write to .part and rename, so an interrupted run never looks complete.
    part = RAW / (ds["out"] + ".part")
    saved = load_partial(part)
    ids = set(saved)
    rows, last_id = len(saved), saved[-1] if saved else None
    if last_id is not None:
        print(f"Continuing after id {last_id}", flush=True)
    with part.open("a", encoding="utf-8") as f:
        while True:
            body = get(url, {
                "$top": PAGE_SIZE,
                "$metadata": "off",
                "$filter": where if last_id is None else f"{where} and id gt {last_id}",
                "$orderby": "id",
            })
            if body is None:
                raise SystemExit(f"404 mid-download after id {last_id}")
            page = body[name] if isinstance(body, dict) else body
            if not page:
                break
            page_ids = [row["id"] for row in page]
            if page_ids != sorted(set(page_ids)) or (last_id is not None and page_ids[0] <= last_id):
                raise SystemExit(f"Page after id {last_id} is not strictly ascending")
            f.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in page)
            f.flush()
            ids.update(page_ids)
            rows += len(page)
            last_id = page_ids[-1]
            print(f"  {rows:,} / {expected:,}", flush=True)

    print(f"Total {rows:,} rows, {len(ids):,} distinct ids, expected {expected:,}", flush=True)
    if rows != expected or len(ids) != rows:
        raise SystemExit(f"Row check failed; partial file kept at {part}")
    part.replace(RAW / ds["out"])


if __name__ == "__main__":
    RAW.mkdir(parents=True, exist_ok=True)
    for ds in DATASETS:
        download(ds)
