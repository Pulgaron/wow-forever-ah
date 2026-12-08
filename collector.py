import base64
import datetime
import json
import os
import urllib.parse
import urllib.request

REGION = os.environ.get("WOW_REGION", "us")
RULESET_ID = os.environ.get("WOW_RULESET_ID", "1")   # 1 = PvP
HOUSE_ID = os.environ.get("WOW_HOUSE_ID", "113")     # 113 = Horde PvP
CLIENT_ID = os.environ["BLIZZARD_CLIENT_ID"].strip()
CLIENT_SECRET = os.environ["BLIZZARD_CLIENT_SECRET"].strip()

# Tracked Alchemy Mats & Products (matches local app items.json)
TRACKED_ITEM_IDS = {
    13463, 13464, 13465, 13466, 13467, 13468, 8846, 13423, 7068,
    13452, 13454, 13446, 13444, 13447, 13457, 13510, 13512, 13511,
}

HISTORY_PATH = os.path.join("data", "history.json")
MAX_SNAPSHOTS = 720  # 30 days of hourly data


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


def fetch_commodities(token: str) -> list:
    url = (
        f"https://{REGION}.api.blizzard.com/data/wow/ruleset/{RULESET_ID}"
        f"/auctions/{HOUSE_ID}/commodities?namespace=dynamic-forever-{REGION}"
    )
    req = urllib.request.Request(
        url,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return data.get("auctions", [])


def main():
    token = get_token()
    auctions = fetch_commodities(token)

    grouped = {}
    for a in auctions:
        iid = int(a.get("item", {}).get("id", 0))
        if iid not in TRACKED_ITEM_IDS:
            continue
        price = int(a.get("unit_price") or a.get("buyout") or 0)
        qty = int(a.get("quantity") or 1)
        if price <= 0:
            continue
        grouped.setdefault(iid, []).append((price, qty))

    now = datetime.datetime.now()
    # Convert Python weekday (Mon=0..Sun=6) to JS/PowerShell DayOfWeek (Sun=0..Sat=6)
    dow = (now.weekday() + 1) % 7
    prices_map = {}

    for iid, rows in grouped.items():
        rows.sort(key=lambda x: x[0])
        min_p = rows[0][0]
        total_q = sum(q for _, q in rows)
        target_q = max(1, int(total_q * 0.15))
        acc = 0
        market_p = min_p
        for p, q in rows:
            acc += q
            if acc >= target_q:
                market_p = p
                break
        prices_map[str(iid)] = {"min": min_p, "market": market_p, "qty": total_q}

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

    history.append(snap)
    if len(history) > MAX_SNAPSHOTS:
        history = history[-MAX_SNAPSHOTS:]

    with open(HISTORY_PATH, "w", encoding="utf-8") as f:
        json.dump(history, f, separators=(",", ":"))

    print(f"Scan OK: {len(prices_map)} items matched out of {len(auctions)} listings. Total snapshots: {len(history)}")


if __name__ == "__main__":
    main()
