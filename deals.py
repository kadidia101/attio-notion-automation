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
    "name": "Deal",
    "stage": "Deal Stage",          # Notion select
    "value": "Deal Value",          # Notion number
    "web_url": "Deal URL",          # Notion url/text
    "created_at": "Created At"      # Notion date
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
    if object_type == "tasks":
        url = f"https://api.attio.com/v2/tasks?limit={limit}"
        response = requests.get(url, headers=HEADERS_ATTIO)
        response.raise_for_status()
        return response.json().get("data", [])
    else:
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

def extract_values(attio_obj):
    """
    Flatten the 'values' array so nested fields like 'web_url' are accessible
    """
    flat = {}
    for v in attio_obj.get("values", []):
        attr_type = v.get("attribute_type")
        key = v.get("name") or v.get("attribute_id")
        value = v.get("value")
        if value is not None:
            # Handle status field: extract title
            if attr_type == "status" and isinstance(value, dict):
                value = value.get("title", str(value))
            flat[key] = value
    return flat

def build_notion_properties(attio_obj, notion_props, object_type):
    properties = {}
    missing_fields = []

    mapping = FIELD_MAPPING.get(object_type, {})

    # Flatten values
    flat_obj = attio_obj.copy()
    flat_obj.update(extract_values(attio_obj))

    for key, value in flat_obj.items():
        if value is None or key in ["id"]:
            continue

        prop_name = mapping.get(key, key)
        if prop_name not in notion_props:
            missing_fields.append(key)
            continue

        prop_type = notion_props[prop_name]

        # Truncate text for Notion limits
        if isinstance(value, str) and len(value) > 2000:
            value = value[:2000]

        # Map to Notion property type
        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(value)}}]}
        elif prop_type == "rich_text":
            properties[prop_name] = {"rich_text": [{"text": {"content": str(value)}}]}
        elif prop_type == "multi_select":
            if isinstance(value, list):
                options = [{"name": str(v)} for v in value]
            else:
                options = [{"name": str(value)}]
            properties[prop_name] = {"multi_select": options}
        elif prop_type == "select":
            properties[prop_name] = {"select": {"name": str(value)}}
        elif prop_type == "date":
            properties[prop_name] = {"date": {"start": str(value)}}
        elif prop_type == "number":
            try:
                properties[prop_name] = {"number": float(value)}
            except:
                continue
        elif prop_type == "url":
            properties[prop_name] = {"url": str(value)}
        else:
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

def sync_deals():
    deals = get_attio_objects("deal")
    notion_props = get_notion_properties(DATABASES["deals"])

    for deal in deals:
        print(f"Processing deal {deal.get('record_id', deal.get('id'))}")
        properties = build_notion_properties(deal, notion_props, "deals")
        if properties:
            create_notion_item(DATABASES["deals"], properties)
        else:
            print(f"Skipping deal {deal.get('record_id', deal.get('id'))} — no matching properties in Notion")

# =========================
# Main
# =========================
def main():
    print("Syncing deals...")
    sync_deals()
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
