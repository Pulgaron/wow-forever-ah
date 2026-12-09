import base64
import datetime
import email.utils
import json
import os
import time
import urllib.error
import urllib.request

REGION = os.environ.get("WOW_REGION", "us")
RULESET_ID = os.environ.get("WOW_RULESET_ID", "1")   # 1 = PvP
HOUSE_ID = os.environ.get("WOW_HOUSE_ID", "113")     # 113 = Horde PvP
CLIENT_ID = os.environ["BLIZZARD_CLIENT_ID"].strip()
CLIENT_SECRET = os.environ["BLIZZARD_CLIENT_SECRET"].strip()

# Auto-mode: records ALL active AH commodities automatically (zero maintenance even across patches!)
# Plus individual (non-commodity) auctions for known Recipe/Pattern/Plan/Schematic/Gear IDs below:
EXTRA_INDIVIDUAL_IDS = {
    2555, 3395, 3737, 4609, 5486, 5642, 6044, 6045, 6046, 6661, 6892, 7678,
    7975, 7989, 9032, 9300, 9301, 9302, 10602, 10607, 12228, 12231, 12232,
    12239, 12240, 12639, 12640, 12696, 12699, 12725, 13478, 13480, 13490,
    13491, 13492, 13493, 13494, 13495, 13496, 13497, 13499, 13500, 13501,
    13518, 13520, 13521, 13522, 13939, 13940, 13941, 13942, 13945, 13946,
    13947, 13948, 13949, 14046, 14103, 14106, 14111, 14155, 14156, 14468,
    14483, 14484, 14492, 14497, 14510, 14526, 15050, 15051, 15052, 15062,
    15063, 15086, 15088, 15138, 15740, 15747, 15758, 15759, 15763, 15772,
    15776, 15781, 16042, 16046, 16047, 16050, 16051, 16110, 16111, 16221,
    16979, 16980, 16982, 16983, 16984, 17014, 17017, 17018, 17022, 17023,
    17025, 17051, 17062, 17709, 18046, 18264, 18267, 18283, 18290, 18407,
    18487, 18508, 18510, 18511, 18516, 18518, 18519, 18648, 18651, 19049,
    19050, 19169, 19209, 19331, 19332, 19682, 19683, 19684, 19764, 19765,
    19766, 20013, 20452, 20751, 20752, 20753, 20754, 20755, 20757, 20758,
    21025, 21099, 21219, 21340, 21341, 21342, 21357, 21358, 21371, 21547,
    22246, 22248, 22249, 22251, 22252, 22306, 22307, 22308, 22310, 22312,
    22385, 22388,
}

HISTORY_PATH = os.path.join("data", "history.json")
MAX_SNAPSHOTS = 336  # 14 full days of hourly data (2 complete weekly cycles)


def get_token() -> str:
    creds = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode("ascii")).decode("ascii")
    req = urllib.request.Request(
        "https://oauth.battle.net/token",
        data=b"grant_type=client_credentials",
        headers={
            "Authorization": f"Basic {creds}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))["access_token"]


def fetch_json_with_headers(url: str, token: str, max_retries: int = 3):
    for attempt in range(1, max_retries + 1):
        req = urllib.request.Request(
            url,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                last_mod = resp.headers.get("Last-Modified")
                return json.loads(resp.read().decode("utf-8")), last_mod
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504) or attempt == max_retries:
                raise
            wait = 2 ** (attempt - 1)
            print(f"HTTP {e.code} on attempt {attempt}/{max_retries}, retrying in {wait}s...")
            time.sleep(wait)
        except Exception:
            if attempt == max_retries:
                raise
            time.sleep(2 ** (attempt - 1))
    return {}, None


def fetch_json(url: str, token: str, max_retries: int = 3) -> dict:
    data, _ = fetch_json_with_headers(url, token, max_retries=max_retries)
    return data


def main():
    token = get_token()
    base = f"https://{REGION}.api.blizzard.com/data/wow/ruleset/{RULESET_ID}/auctions/{HOUSE_ID}"
    ns = f"namespace=dynamic-forever-{REGION}"

    # 1. ALL commodities (herbs, potions, elixirs, flasks, food, cloth, leather, bars, stones, dusts, oils, bombs, etc.)
    comm_data, comm_last_mod = fetch_json_with_headers(f"{base}/commodities?{ns}", token)
    comm_auctions = comm_data.get("auctions", [])

    # 2. Individual auctions (filtered to recipes/patterns/plans/crafted gear so JSON stays fast & compact)
    try:
        ind_auctions = fetch_json(f"{base}?{ns}", token).get("auctions", [])
    except Exception:
        ind_auctions = []

    grouped = {}
    for a in comm_auctions:
        iid = int(a.get("item", {}).get("id", 0))
        if iid <= 0:
            continue
        price = int(a.get("unit_price") or a.get("buyout") or 0)
        qty = int(a.get("quantity") or 1)
        tl = str(a.get("time_left") or "").upper()
        if price <= 0:
            continue
        grouped.setdefault(iid, []).append((price, qty, tl))

    for a in ind_auctions:
        iid = int(a.get("item", {}).get("id", 0))
        if iid not in EXTRA_INDIVIDUAL_IDS:
            continue
        buyout = int(a.get("buyout") or 0)
        unit_p = int(a.get("unit_price") or 0)
        qty = int(a.get("quantity") or 1)
        tl = str(a.get("time_left") or "").upper()
        price = unit_p if unit_p > 0 else (int(buyout / max(1, qty)) if buyout > 0 else 0)
        if price <= 0:
            continue
        grouped.setdefault(iid, []).append((price, qty, tl))

    # Stamp with Blizzard's official Last-Modified timestamp (converted to local TZ) so hours match Undermine 1:1
    now = datetime.datetime.now()
    if comm_last_mod:
        try:
            now = email.utils.parsedate_to_datetime(comm_last_mod).astimezone().replace(tzinfo=None)
        except Exception:
            now = datetime.datetime.now()
    dow = (now.weekday() + 1) % 7  # Sun=0..Sat=6
    prices_map = {}

    for iid, rows in grouped.items():
        rows.sort(key=lambda x: x[0])
        min_p = rows[0][0]
        total_q = sum(q for _, q, _ in rows)
        target_q = max(1, int(total_q * 0.15))
        acc = 0
        market_p = min_p
        tier_map = {}
        found_market = False
        for p, q, tl in rows:
            # Exclude SHORT (<30 min) listings from price tiers to filter expiring auctions
            if tl != "SHORT":
                tier_map[p] = tier_map.get(p, 0) + q
            acc += q
            if not found_market and acc >= target_q:
                market_p = p
                found_market = True
        entry = {"min": min_p, "market": market_p, "qty": total_q}
        if total_q >= 5 and tier_map:
            entry["levels"] = [[p, tier_map[p]] for p in sorted(tier_map.keys())[:6]]
        prices_map[str(iid)] = entry

    snap = {
        "ts": now.strftime("%Y-%m-%dT%H:%M:%S"),
        "dow": dow,
        "hour": now.hour,
        "source": "blizzard-cloud",
        "prices": prices_map,
    }

    os.makedirs("data", exist_ok=True)
    history = []
    if os.path.exists(HISTORY_PATH):
        try:
            with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, list):
                    history = loaded
        except Exception:
            history = []

    # Deduplicate by hour bucket (YYYY-MM-DDTHH)
    by_hour = {}
    for s in history:
        ts = s.get("ts", "")
        if ts:
            by_hour[ts[:13]] = s
    by_hour[snap["ts"][:13]] = snap

    merged = sorted(by_hour.values(), key=lambda x: x.get("ts", ""))
    if len(merged) > MAX_SNAPSHOTS:
        merged = merged[-MAX_SNAPSHOTS:]

    tmp_path = f"{HISTORY_PATH}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(merged, f, separators=(",", ":"))
    os.replace(tmp_path, HISTORY_PATH)

    print(
        f"Scan OK [{snap['ts']}] (Last-Modified={comm_last_mod}): {len(prices_map)} items recorded "
        f"(from {len(comm_auctions)} commodities + {len(ind_auctions)} individual). "
        f"Total hours stored: {len(merged)}"
    )


if __name__ == "__main__":
    main()
