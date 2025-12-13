import os
import requests
import datetime

# =========================
# Load secrets from environment
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]

DATABASES = {
    "deals": os.environ["NOTION_DB_DEALS"]
}

# =========================
# Field mapping: Attio -> Notion
# =========================
FIELD_MAPPING_DEALS = {
    "name": "Deal",
    "stage": "Deal Stage",   # Notion select
    "value": "Deal Value",   # Notion number
    "created_at": "Created At",
    "web_url": "Website"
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
def get_attio_deals(limit=100):
    url = "https://api.attio.com/v2/objects/deals/records/query"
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

    return all_records

def get_notion_properties(database_id):
    url = f"https://api.notion.com/v1/databases/{database_id}"
    response = requests.get(url, headers=HEADERS)
    response.raise_for_status()
    return {k: v["type"] for k, v in response.json()["properties"].items()}

def build_notion_properties(deal, notion_props):
    properties = {}
    missing_fields = []

    for key, prop_name in FIELD_MAPPING_DEALS.items():
        value = deal.get(key)

        # If not found, look inside 'values'
        if value is None and "values" in deal:
            for v in deal["values"]:
                if isinstance(v, dict):
                    # Some attributes may have nested 'value'
                    if key in v:
                        value = v[key]
                        break
                    elif "attribute_type" in v and v.get("value") and v.get("name") == key:
                        value = v["value"]
                        break
                # skip if v is a string or unexpected type

        if value is None:
            missing_fields.append(key)
            continue

        if prop_name not in notion_props:
            missing_fields.append(key)
            continue

        prop_type = notion_props[prop_name]

        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(value)}}]}
        elif prop_type == "rich_text":
            properties[prop_name] = {"rich_text": [{"text": {"content": str(value)[:2000]}}]}  # truncate
        elif prop_type == "number":
            try:
                properties[prop_name] = {"number": float(value)}
            except:
                continue
        elif prop_type == "select":
            properties[prop_name] = {"select": {"name": str(value)}}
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

def sync_deals():
    deals = get_attio_deals()
    notion_props = get_notion_properties(DATABASES["deals"])

    for deal in deals:
        print(f"Processing deal {deal.get('record_id')}")
        properties = build_notion_properties(deal, notion_props)
        if properties:
            create_notion_item(DATABASES["deals"], properties)
        else:
            print(f"Skipping deal {deal.get('record_id')} — no matching properties in Notion")

# =========================
# Main
# =========================
def main():
    print("Syncing deals...")
    sync_deals()
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
