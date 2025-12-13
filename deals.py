import os
import requests
import datetime

# =========================
# Load secrets
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]
NOTION_DB_DEALS = os.environ["NOTION_DB_DEALS"]

# =========================
# Field mapping
# Attio attribute slug -> Notion property name
# =========================
FIELD_MAPPING_DEALS = {
    "name": "Deal",                 # title
    "stage": "Deal Stage",          # select
    "value": "Deal Value",          # number
    "created_at": "Created At",     # date
    "web_url": "Website"            # url
}

DEBUG = True

# =========================
# Headers
# =========================
HEADERS_ATTIO = {
    "Authorization": f"Bearer {ATTIO_API_KEY}",
    "Content-Type": "application/json"
}

HEADERS_NOTION = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": "2022-06-28",
    "Content-Type": "application/json"
}

# =========================
# Attio API
# =========================
def get_attio_deals(limit=100):
    url = "https://api.attio.com/v2/objects/deals/records/query"
    payload = {"limit": limit, "offset": 0}
    records = []

    while True:
        response = requests.post(url, headers=HEADERS_ATTIO, json=payload)
        response.raise_for_status()
        batch = response.json().get("data", [])
        records.extend(batch)

        if len(batch) < limit:
            break
        payload["offset"] += limit

    print(f"Fetched {len(records)} deals from Attio")
    return records

# =========================
# Notion helpers
# =========================
def get_notion_properties():
    url = f"https://api.notion.com/v1/databases/{NOTION_DB_DEALS}"
    response = requests.get(url, headers=HEADERS_NOTION)
    response.raise_for_status()
    data = response.json()
    return {k: v["type"] for k, v in data["properties"].items()}

def create_notion_page(properties):
    payload = {
        "parent": {"database_id": NOTION_DB_DEALS},
        "properties": properties
    }

    response = requests.post(
        "https://api.notion.com/v1/pages",
        headers=HEADERS_NOTION,
        json=payload
    )

    if response.status_code >= 400:
        print("ERROR FROM NOTION:")
        print(response.text)

    response.raise_for_status()

# =========================
# Core logic
# =========================
def extract_value(values, slug):
    entries = values.get(slug, [])
    if not entries:
        return None

    entry = entries[0]
    attr_type = entry.get("attribute_type")

    # ---- STATUS (Deal Stage) ----
    if attr_type == "status":
        return entry.get("status", {}).get("title")

    # ---- CURRENCY (Deal Value) ----
    if attr_type == "currency":
        # Case 1: currency_value is a number (DEALS)
        if isinstance(entry.get("currency_value"), (int, float)):
            return entry.get("currency_value")

        # Case 2: currency_value is an object (COMPANIES / others)
        if isinstance(entry.get("currency_value"), dict):
            return entry["currency_value"].get("amount")

        return None

    # ---- TIMESTAMP ----
    if attr_type == "timestamp":
        return entry.get("value")

    # ---- DEFAULT ----
    return entry.get("value")

def build_notion_properties(deal, notion_props):
    properties = {}
    missing = []

    values = deal.get("values", {})

    if DEBUG:
        print("\n--- Debugging field mapping ---")
        print("Attio fields:", list(deal.keys()))
        print("Notion properties:", list(notion_props.keys()))

    for slug, notion_name in FIELD_MAPPING_DEALS.items():
        # top-level fields
        if slug in deal:
            value = deal.get(slug)
        else:
            value = extract_value(values, slug)

        if value is None:
            missing.append(slug)
            continue

        if notion_name not in notion_props:
            missing.append(slug)
            continue

        prop_type = notion_props[notion_name]

        # title
        if prop_type == "title":
            properties[notion_name] = {
                "title": [{"text": {"content": str(value)[:2000]}}]
            }

        # select
        elif prop_type == "select":
            properties[notion_name] = {
                "select": {"name": str(value)}
            }

        # number
        elif prop_type == "number":
            try:
                properties[notion_name] = {"number": float(value)}
            except:
                continue

        # date
        elif prop_type == "date":
            properties[notion_name] = {
                "date": {"start": str(value)}
            }

        # url
        elif prop_type == "url":
            if isinstance(value, str) and value.startswith("http"):
                properties[notion_name] = {"url": value}

    if DEBUG:
        print("Missing properties in Notion for fields:", missing)
        print("--- End debug ---\n")

    return properties

# =========================
# Sync
# =========================
def sync_deals():
    deals = get_attio_deals()
    notion_props = get_notion_properties()

    for deal in deals:
        print(f"Processing deal {deal.get('record_id')}")

        if DEBUG:
            print("\n--- Attio values breakdown ---")
            for slug, entries in deal.get("values", {}).items():
                print(slug, "=>", entries)
            print("--- end values ---\n")

        props = build_notion_properties(deal, notion_props)

        if props:
            create_notion_page(props)
        else:
            print(f"Skipping deal {deal.get('record_id')} — no usable properties")

# =========================
# Main
# =========================
def main():
    print("Syncing deals...")
    sync_deals()
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
