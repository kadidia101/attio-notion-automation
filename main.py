import os
import requests
import datetime

# =========================
# Load secrets from environment
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]

DATABASES = {
    "tasks": os.environ["NOTION_DB_TASKS"],
    "companies": os.environ["NOTION_DB_COMPANIES"],
    "deals": os.environ["NOTION_DB_DEALS"],
    "campaigns": os.environ["NOTION_DB_CAMPAIGNS"]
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
    headers = HEADERS_ATTIO
    if object_type == "tasks":
        url = f"https://api.attio.com/v2/tasks?limit={limit}"
        response = requests.get(url, headers=headers)
        response.raise_for_status()
        return response.json().get("data", [])
    else:
        url = f"https://api.attio.com/v2/objects/{object_type}/records/query"
        payload = {"limit": limit, "offset": 0}
        all_records = []

        while True:
            response = requests.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json().get("data", [])
            all_records.extend(data)

            if len(data) < limit:
                break
            payload["offset"] += limit

        return all_records

def get_notion_properties(database_id):
    """Return existing property names and their types."""
    url = f"https://api.notion.com/v1/databases/{database_id}"
    response = requests.get(url, headers=HEADERS)
    response.raise_for_status()
    data = response.json()
    return {k: v["type"] for k, v in data["properties"].items()}

def add_notion_property(database_id, name, attio_value):
    """
    Create a property in the Notion database based on the Attio field value type.
    """
    # Determine Notion type
    if isinstance(attio_value, list):
        prop_type = "multi_select"
    elif isinstance(attio_value, (int, float)):
        prop_type = "number"
    elif isinstance(attio_value, str):
        prop_type = "rich_text"
    elif isinstance(attio_value, dict):
        prop_type = "rich_text"
    else:
        prop_type = "rich_text"

    # Title exception
    if name.lower() == "name":
        prop_type = "title"
    if "date" in name.lower():
        prop_type = "date"

    payload = {
        "properties": {
            name: {"type": prop_type}
        }
    }

    url = f"https://api.notion.com/v1/databases/{database_id}"
    response = requests.patch(url, headers=HEADERS, json=payload)
    response.raise_for_status()
    print(f"Created property '{name}' of type '{prop_type}' in database {database_id}")

def build_notion_properties(attio_obj, notion_props, database_id):
    """
    Map Attio object fields to Notion properties.
    Create missing properties if needed.
    """
    properties = {}

    for key, value in attio_obj.items():
        if value is None:
            continue

        # Find or create property
        prop_name = None
        for nprop in notion_props.keys():
            if nprop.lower() == key.lower():
                prop_name = nprop
                break

        if not prop_name:
            # Property does not exist → create it
            add_notion_property(database_id, key, value)
            notion_props = get_notion_properties(database_id)  # refresh
            prop_name = key

        prop_type = notion_props[prop_name]

        # Map value to property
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
                pass

    return properties

def create_notion_item(database_id, properties):
    url = "https://api.notion.com/v1/pages"
    payload = {"parent": {"database_id": database_id}, "properties": properties}

    # Debug
    print("Sending payload to Notion:")
    print(payload)

    response = requests.post(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("ERROR FROM NOTION:")
        print(response.text)

    response.raise_for_status()
    return response.json()

# =========================
# Sync function
# =========================

def sync_object(object_type):
    objects = get_attio_objects(object_type)
    notion_props = get_notion_properties(DATABASES[object_type])

    for obj in objects:
        properties = build_notion_properties(obj, notion_props, DATABASES[object_type])
        if properties:
            create_notion_item(DATABASES[object_type], properties)

# =========================
# Main
# =========================

def main():
    for obj_type in DATABASES.keys():
        print(f"Syncing {obj_type}...")
        sync_object(obj_type)
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
