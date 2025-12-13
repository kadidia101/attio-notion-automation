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
FIELD_MAPPING_DEALS = {
    "name": "Deal",             # Notion title
    "stage": "Deal Stage",      # Notion select
    "value": "Deal Value",      # Notion number
    "created_at": "Created At", # Notion date
    "web_url": "Website"        # Notion url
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

def truncate_text(text, max_length=2000):
    if not isinstance(text, str):
        text = str(text)
    return text[:max_length]

def build_notion_properties(attio_obj, notion_props):
    properties = {}
    missing_fields = []

    for key, value in attio_obj.items():
        if value is None or key == "id":
            continue

        prop_name = FIELD_MAPPING_DEALS.get(key, key)
        if prop_name not in notion_props:
            missing_fields.append(key)
            continue

        prop_type = notion_props[prop_name]

        # Map values based on Notion type
        try:
            if prop_type == "title":
                properties[prop_name] = {"title": [{"text": {"content": truncate_text(value)}}]}
            elif prop_type == "rich_text":
                properties[prop_name] = {"rich_text": [{"text": {"content": truncate_text(value)}}]}
            elif prop_type == "select":
                # Convert dicts to string if necessary
                if isinstance(value, dict) and "title" in value:
                    value = value["title"]
                properties[prop_name] = {"select": {"name": str(value)}}
            elif prop_type == "number":
                properties[prop_name] = {"number": float(value)}
            elif prop_type == "date":
                if isinstance(value, dict) and "value" in value:
                    value = value["value"]
                properties[prop_name] = {"date": {"start": str(value)}}
            elif prop_type == "url":
                properties[prop_name] = {"url": str(value)}
            elif prop_type == "multi_select":
                # Convert list of strings/dicts to Notion multi_select options
                options = []
                if isinstance(value, list):
                    for v in value:
                        if isinstance(v, dict):
                            options.append({"name": str(v.get("title", "Unknown"))})
                        else:
                            options.append({"name": str(v)})
                else:
                    options = [{"name": str(value)}]
                properties[prop_name] = {"multi_select": options}
        except Exception as e:
            print(f"Skipping field {key}: {e}")
            continue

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

def debug_field_mapping(attio_obj, notion_props):
    print("\n--- Debugging field mapping ---")
    print("Attio fields:", list(attio_obj.keys()))
    print("Notion properties:", list(notion_props.keys()))
    print("Mapping checks:")
    for key in attio_obj.keys():
        prop_name = FIELD_MAPPING_DEALS.get(key, key)
        if prop_name in notion_props:
            print(f"✅ Attio '{key}' -> Notion '{prop_name}'")
        else:
            print(f"❌ Attio '{key}' -> Notion '{prop_name}' missing")
    print("--- End debug ---\n")

def sync_deals():
    deals = get_attio_objects("deals")
    notion_props = get_notion_properties(DATABASES["deals"])

    for deal in deals:
        debug_field_mapping(deal, notion_props)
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
