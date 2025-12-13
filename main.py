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
# Field mapping: Attio field -> Notion property
# =========================
FIELD_MAPPING_TASKS = {
    "content_plaintext": "Content",
    "is_completed": "Completed",
    "deadline_at": "Due Date",
    "linked_records": "Linked Records",
    "assignees": "Assignees",
    "created_by_actor": "Created By",
    "created_at": "Created At"
}

# Add more mappings for other object types if needed
FIELD_MAPPING = {
    "tasks": FIELD_MAPPING_TASKS,
    # "companies": {...},
    # "deals": {...},
    # "campaigns": {...}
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
    """Return existing property names and their types for a Notion database."""
    url = f"https://api.notion.com/v1/databases/{database_id}"
    response = requests.get(url, headers=HEADERS)
    response.raise_for_status()
    data = response.json()
    return {k: v["type"] for k, v in data["properties"].items()}

def build_notion_properties(attio_obj, notion_props, object_type):
    """
    Map Attio object fields to existing Notion properties using FIELD_MAPPING.
    Logs fields that are missing in Notion.
    """
    properties = {}
    missing_fields = []

    mapping = FIELD_MAPPING.get(object_type, {})

    for key, value in attio_obj.items():
        if value is None:
            continue  # skip nulls

        # Map Attio field to Notion property if mapping exists
        prop_name = mapping.get(key, key)

        # Check if property exists in Notion
        if prop_name not in notion_props:
            missing_fields.append(key)
            continue

        prop_type = notion_props[prop_name]

        # Map value to property type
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

# =========================
# Sync function
# =========================

def sync_object(object_type):
    objects = get_attio_objects(object_type)
    notion_props = get_notion_properties(DATABASES[object_type])

    for obj in objects:
        properties = build_notion_properties(obj, notion_props, object_type)
        if properties:
            create_notion_item(DATABASES[object_type], properties)
        else:
            print(f"Skipping {object_type} object {obj.get('id', obj.get('task_id'))} — no matching properties in Notion")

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
