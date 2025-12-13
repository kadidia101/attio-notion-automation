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
    """
    Build Notion properties from a single Attio deal object.
    Extracts top-level fields and fields inside `values`.
    """
    properties = {}
    missing_fields = []

    # ---- Top-level fields ----
    top_fields = ["created_at", "web_url"]
    for key in top_fields:
        if key not in attio_obj:
            continue
        if key == "created_at":
            prop_name = "Created At"
            prop_type = notion_props.get(prop_name)
            properties[prop_name] = {"date": {"start": str(attio_obj[key])}}
        elif key == "web_url":
            prop_name = "Website"
            prop_type = notion_props.get(prop_name)
            properties[prop_name] = {"rich_text": [{"text": {"content": str(attio_obj[key])}}]}

    # ---- Values fields ----
    for v in attio_obj.get("values", []):
        field = v.get("name")
        val = v.get("value")
        if field not in FIELD_MAPPING_DEALS:
            continue

        prop_name = FIELD_MAPPING_DEALS[field]
        prop_type = notion_props.get(prop_name)

        if val is None:
            continue

        # --- Map types ---
        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(val)[:2000]}}]}
        elif prop_type == "rich_text":
            properties[prop_name] = {"rich_text": [{"text": {"content": str(val)[:2000]}}]}
        elif prop_type == "number":
            try:
                properties[prop_name] = {"number": float(val)}
            except:
                print(f"Warning: cannot convert {field} value to number: {val}")
        elif prop_type == "select":
            # For stage/status, val may be a dict with title
            if isinstance(val, dict) and "title" in val:
                val = val["title"]
            properties[prop_name] = {"select": {"name": str(val)}}
        elif prop_type == "date":
            properties[prop_name] = {"date": {"start": str(val)}}
        else:
            # fallback as text
            properties[prop_name] = {"rich_text": [{"text": {"content": str(val)[:2000]}}]}

    # ---- Debug output ----
    expected_fields = list(FIELD_MAPPING_DEALS.keys())
    attio_fields_found = [f.get("name") for f in attio_obj.get("values", [])] + list(attio_obj.keys())
    missing_fields = [f for f in expected_fields if f not in attio_fields_found]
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
