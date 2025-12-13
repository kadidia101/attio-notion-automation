import os
import requests
import datetime

# =========================
# Load secrets
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]

DATABASES = {
    "deals": os.environ["NOTION_DB_DEALS"]
}

# =========================
# Field mapping: Attio field -> Notion property
# =========================
FIELD_MAPPING_DEALS = {
    "name": "Deal",            # title
    "stage": "Deal Stage",     # select
    "value": "Deal Value",     # number
    "web_url": "Web URL",      # url
    "created_at": "Created At" # date
}

FIELD_MAPPING = {
    "deals": FIELD_MAPPING_DEALS
}

# =========================
# Headers
# =========================
HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": "2022-06-28",
    "Content-Type": "application/json"
}

HEADERS_ATTIO = {
    "Authorization": f"Bearer {ATTIO_API_KEY}"
}

# =========================
# Helper functions
# =========================
def get_attio_objects(object_type, limit=100):
    url = f"https://api.attio.com/v2/objects/deals/records/query"
    payload = {"limit": limit, "offset": 0}
    all_records = []
    while True:
        response = requests.post(url, headers=HEADERS_ATTIO, json=payload)
        response.raise_for_status()
        data = response.json().get("data", [])
        all_records.extend(data)
        if len(data) < limit:
            break
        payload["offset"] += limit
    print(f"Fetched {len(all_records)} deals from Attio")
    return all_records

def get_notion_properties(database_id):
    url = f"https://api.notion.com/v1/databases/{database_id}"
    response = requests.get(url, headers=HEADERS)
    response.raise_for_status()
    data = response.json()
    return {k: v["type"] for k, v in data["properties"].items()}

def build_notion_properties(attio_obj, notion_props, object_type):
    properties = {}
    missing_fields = []

    mapping = FIELD_MAPPING.get(object_type, {})

    # Top-level fields
    for key in ["name", "created_at", "web_url"]:
        value = attio_obj.get(key)
        if not value:
            continue
        prop_name = mapping.get(key, key)
        if prop_name not in notion_props:
            missing_fields.append(key)
            continue
        prop_type = notion_props[prop_name]
        # Handle types
        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(value)}}]}
        elif prop_type == "rich_text":
            value = str(value)
            if len(value) > 2000:
                value = value[:2000]
            properties[prop_name] = {"rich_text": [{"text": {"content": value}}]}
        elif prop_type == "number":
            try:
                properties[prop_name] = {"number": float(value)}
            except:
                continue
        elif prop_type == "url":
            properties[prop_name] = {"url": str(value)}
        elif prop_type == "date":
            properties[prop_name] = {"date": {"start": str(value)}}

    # Values fields
    values = attio_obj.get("values", {})
    for field_name, items in values.items():
        if not items:
            continue
        prop_name = mapping.get(field_name)
        if not prop_name:
            continue
        if prop_name not in notion_props:
            missing_fields.append(field_name)
            continue
        prop_type = notion_props[prop_name]
        item = items[0]  # take the first item for simplicity
        value = None
        if "value" in item:
            value = item["value"]
        elif "status" in item:
            value = item["status"]["title"]
        elif "url" in item:
            value = item["url"]
        if not value:
            continue

        # Assign to Notion based on type
        if prop_type == "select":
            properties[prop_name] = {"select": {"name": str(value)}}
        elif prop_type == "number":
            try:
                properties[prop_name] = {"number": float(value)}
            except:
                continue
        elif prop_type == "rich_text":
            value = str(value)
            if len(value) > 2000:
                value = value[:2000]
            properties[prop_name] = {"rich_text": [{"text": {"content": value}}]}
        elif prop_type == "url":
            properties[prop_name] = {"url": str(value)}
        elif prop_type == "date":
            properties[prop_name] = {"date": {"start": str(value)}}

    if missing_fields:
        print(f"Missing properties in Notion for fields: {missing_fields}")

    return properties

def create_notion_item(database_id, properties):
    url = "https://api.notion.com/v1/pages"
    payload = {"parent": {"database_id": database_id}, "properties": properties}
    response = requests.post(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("ERROR FROM NOTION:")
        print(response.text)
    response.raise_for_status()
    return response.json()

# =========================
# Sync
# =========================
def sync_deals():
    deals = get_attio_objects("deals")
    notion_props = get_notion_properties(DATABASES["deals"])
    for deal in deals:
        print(f"Processing deal {deal.get('id', 'unknown')}")
        print("\n--- Attio values breakdown ---")
        for v in deal.get("values", []):
            attr = v.get("attribute", {})
            print({
                "slug": attr.get("slug"),
                "type": v.get("attribute_type"),
                "value": v.get("value")
            })
        print("--- end values ---\n")

        properties = build_notion_properties(deal, notion_props, "deals")
        if properties:
            create_notion_item(DATABASES["deals"], properties)
        else:
            print(f"Skipping deal {deal.get('id', 'unknown')} — no matching properties")

# =========================
# Main
# =========================
def main():
    print("Syncing deals...")
    sync_deals()
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
