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
# Field mapping: Attio field -> Notion property
# =========================
FIELD_MAPPING = {
    "deals": {
        "name": "Deal",            # Notion title
        "stage": "Deal Stage",     # Notion select
        "value": "Deal Value"      # Notion number
    }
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
    url = f"https://api.attio.com/v2/objects/{object_type}/records/query"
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
    data = response.json()
    return {k: v["type"] for k, v in data["properties"].items()}

def build_notion_properties(attio_obj, notion_props, object_type):
    properties = {}
    missing_fields = []

    mapping = FIELD_MAPPING.get(object_type, {})

    # Skip the top-level 'id'
    skip_keys = ["id"]

    # -----------------------
    # Handle top-level fields
    # -----------------------
    for key, value in attio_obj.items():
        if key in skip_keys or value is None or key == "values":
            continue

        prop_name = mapping.get(key, key)
        if prop_name not in notion_props:
            missing_fields.append(key)
            continue

        prop_type = notion_props[prop_name]

        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(value)}}]}
        elif prop_type == "rich_text":
            properties[prop_name] = {"rich_text": [{"text": {"content": str(value)}}]}
        elif prop_type == "select":
            properties[prop_name] = {"select": {"name": str(value)}}
        elif prop_type == "multi_select":
            if isinstance(value, list):
                options = [{"name": str(v)} for v in value]
            else:
                options = [{"name": str(value)}]
            properties[prop_name] = {"multi_select": options}
        elif prop_type == "number":
            try:
                properties[prop_name] = {"number": float(value)}
            except:
                continue
        elif prop_type == "date":
            properties[prop_name] = {"date": {"start": str(value)}}
        elif prop_type == "url":
            properties[prop_name] = {"url": str(value)}

    # -----------------------
    # Handle 'values' sub-fields if present
    # -----------------------
    values = attio_obj.get("values", {})
    for key, prop_name in mapping.items():
        if key not in values or not values[key]:
            continue

        first_entry = values[key][0] if isinstance(values[key], list) else values[key]
        val = first_entry.get("value") or first_entry.get("text") or str(first_entry)

        if prop_name not in notion_props:
            missing_fields.append(key)
            continue

        prop_type = notion_props[prop_name]

        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(val)}}]}
        elif prop_type == "rich_text":
            properties[prop_name] = {"rich_text": [{"text": {"content": str(val)}}]}
        elif prop_type == "select":
            properties[prop_name] = {"select": {"name": str(val)}}
        elif prop_type == "multi_select":
            if isinstance(val, list):
                options = [{"name": str(v)} for v in val]
            else:
                options = [{"name": str(val)}]
            properties[prop_name] = {"multi_select": options}
        elif prop_type == "number":
            try:
                properties[prop_name] = {"number": float(val)}
            except:
                continue
        elif prop_type == "date":
            properties[prop_name] = {"date": {"start": str(val)}}
        elif prop_type == "url":
            properties[prop_name] = {"url": str(val)}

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
    deals = get_attio_objects("deals")
    notion_props = get_notion_properties(DATABASES["deals"])

    for deal in deals:
        properties = build_notion_properties(deal, notion_props, "deals")
        if properties:
            create_notion_item(DATABASES["deals"], properties)
        else:
            print(f"Skipping deal {deal.get('id', 'unknown')} — no matching properties in Notion")

# =========================
# Main
# =========================
def main():
    print("Syncing deals...")
    sync_deals()
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
