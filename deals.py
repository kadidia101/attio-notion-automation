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
        "value": "Deal Value",      # Notion number
        "web_url": "Domains",
        "created_at": "Created At"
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

    for key, value in attio_obj.items():
        # Skip id and null values
        if value is None or key in ["id", "assignees"]:
            continue

        # Map field name
        prop_name = mapping.get(key, key)

        if prop_name not in notion_props:
            missing_fields.append(key)
            continue

        prop_type = notion_props[prop_name]

        # Handle status field
        if key == "status" and isinstance(value, dict):
            status_title = value.get("status", {}).get("title")
            if not status_title:
                status_title = "Unknown"
            value = status_title

        # Handle 'values' dictionary for created_at, web_url, etc.
        if key == "values" and isinstance(value, dict):
            # Extract created_at
            if "created_at" in value:
                created_val_list = value["created_at"]
                if created_val_list and isinstance(created_val_list, list):
                    created_val = created_val_list[0].get("value")
                    prop_name_created = mapping.get("created_at", "Created At")
                    if prop_name_created in notion_props and notion_props[prop_name_created] == "date":
                        properties[prop_name_created] = {"date": {"start": created_val}}
            # Extract web_url
            if "web_url" in value:
                web_val_list = value["web_url"]
                if web_val_list and isinstance(web_val_list, list):
                    web_val = web_val_list[0].get("value")
                    prop_name_web = mapping.get("web_url", "Web URL")
                    if prop_name_web in notion_props:
                        properties[prop_name_web] = {"url": web_val}
            continue  # skip sending raw 'values' field

        # Handle property types
        if prop_type == "title":
            val_str = str(value)[:2000]  # truncate if >2000
            properties[prop_name] = {"title": [{"text": {"content": val_str}}]}
        elif prop_type == "rich_text":
            val_str = str(value)[:2000]
            properties[prop_name] = {"rich_text": [{"text": {"content": val_str}}]}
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
