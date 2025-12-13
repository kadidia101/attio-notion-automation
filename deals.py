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
    "name": "Deal",          # Notion title
    "stage": "Deal Stage",   # Notion select
    "value": "Deal Value",   # Notion number
    "created_at": "Created At", # Notion date
    "web_url": "Website"     # Notion url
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
    url = f"https://api.attio.com/v2/objects/{object_type}/records/query?limit={limit}"
    response = requests.get(url, headers=HEADERS_ATTIO)
    response.raise_for_status()
    data = response.json().get("data", [])
    print(f"Fetched {len(data)} {object_type} records from Attio")
    return data

def get_notion_properties(database_id):
    url = f"https://api.notion.com/v1/databases/{database_id}"
    response = requests.get(url, headers=HEADERS)
    response.raise_for_status()
    data = response.json()
    return {k: v["type"] for k, v in data["properties"].items()}

def build_notion_properties(deal, notion_props):
    properties = {}
    missing_fields = []

    # --- Top-level fields ---
    for key in ["created_at", "web_url"]:
        if key in deal:
            prop_name = FIELD_MAPPING_DEALS[key]
            if prop_name not in notion_props:
                missing_fields.append(key)
                continue

            prop_type = notion_props[prop_name]

            if key == "created_at" and prop_type == "date":
                properties[prop_name] = {"date": {"start": str(deal[key])}}
            elif key == "web_url" and prop_type == "url":
                properties[prop_name] = {"url": str(deal[key])}
            else:
                properties[prop_name] = {"rich_text": [{"text": {"content": str(deal[key])}}]}

    # --- Extract fields from values ---
    for v in deal.get("values", []):
        if isinstance(v, dict) and "attribute_type" in v:
            attr_type = v["attribute_type"]
            attr_name = v.get("name")
            if not attr_name:
                continue

            if attr_name not in FIELD_MAPPING_DEALS:
                continue

            prop_name = FIELD_MAPPING_DEALS[attr_name]
            if prop_name not in notion_props:
                missing_fields.append(attr_name)
                continue

            value = v.get("value")
            prop_type = notion_props[prop_name]

            if value is None:
                continue

            if prop_type == "title":
                properties[prop_name] = {"title": [{"text": {"content": str(value)}}]}
            elif prop_type == "rich_text":
                properties[prop_name] = {"rich_text": [{"text": {"content": str(value)[:2000]}}]}
            elif prop_type == "number":
                try:
                    properties[prop_name] = {"number": float(value)}
                except:
                    continue
            elif prop_type == "select":
                properties[prop_name] = {"select": {"name": str(value)}}
            elif prop_type == "multi_select":
                if isinstance(value, list):
                    options = [{"name": str(opt)} for opt in value]
                else:
                    options = [{"name": str(value)}]
                properties[prop_name] = {"multi_select": options}
            elif prop_type == "url":
                properties[prop_name] = {"url": str(value)}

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

    print("\n--- Debugging field mapping ---")
    print("Attio fields:", list(FIELD_MAPPING_DEALS.keys()))
    print("Notion properties:", list(notion_props.keys()))
    print("--- End debug ---\n")

    for deal in deals:
        print("Processing deal", deal.get("id"))
        properties = build_notion_properties(deal, notion_props)
        if properties:
            create_notion_item(DATABASES["deals"], properties)
        else:
            print(f"Skipping deal {deal.get('id')} — no matching properties in Notion")

# =========================
# Main
# =========================
def main():
    print("Syncing deals...")
    sync_deals()
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
