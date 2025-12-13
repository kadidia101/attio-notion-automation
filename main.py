import os
import requests
import datetime

# =========================
# Load secrets from environment
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]

DATABASES = {
    "tasks": os.environ["NOTION_DB_TASKS"]
}

# =========================
# Field mapping: Attio field -> Notion property
# =========================
FIELD_MAPPING_TASKS = {
    "content_plaintext": "Content",
    "is_completed": "Completed?",       # Notion select
    "deadline_at": "Due Date",
    "linked_records": "Linked Records",
    "assignees": "Assignees",
    "created_by_actor": "Created By",
    "created_at": "Created At"
}

FIELD_MAPPING = {
    "tasks": FIELD_MAPPING_TASKS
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
    url = f"https://api.attio.com/v2/tasks?limit={limit}"
    response = requests.get(url, headers=HEADERS_ATTIO)
    response.raise_for_status()
    data = response.json().get("data", [])

    # ---- DEBUG LINE ----
    print(f"Attio objects for {object_type}:")
    for obj in data:
        print(obj)

    return data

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
        if value is None or key == "id":
            continue

        # Map field name
        prop_name = mapping.get(key, key)

        if prop_name not in notion_props:
            missing_fields.append(key)
            continue

        prop_type = notion_props[prop_name]

        # Handle property types
        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(value)}}]}
        elif prop_type == "rich_text":
            properties[prop_name] = {"rich_text": [{"text": {"content": str(value)}}]}
        elif prop_type == "multi_select":
            if isinstance(value, list):
                options = []
                for v in value:
                    if isinstance(v, dict):
                        # Convert dicts to a string (use target_record_id)
                        options.append({"name": str(v.get("target_record_id", "Unknown"))})
                    else:
                        options.append({"name": str(v)})
            else:
                options = [{"name": str(value)}]
            properties[prop_name] = {"multi_select": options}
        elif prop_type == "multi_select" and key == "assignees":
            if isinstance(value, list):
                # Extract names from the objects
                options = [{"name": str(v.get("name", "Unknown"))} for v in value]
            else:
                options = [{"name": str(value)}]
            properties[prop_name] = {"multi_select": options}
        elif prop_type == "select":
            # Handle is_completed mapping
            if key == "is_completed":
                value = "Completed" if value else "Not Completed"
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

def sync_tasks():
    tasks = get_attio_objects("tasks")
    notion_props = get_notion_properties(DATABASES["tasks"])

    for task in tasks:
        properties = build_notion_properties(task, notion_props, "tasks")
        if properties:
            create_notion_item(DATABASES["tasks"], properties)
        else:
            print(f"Skipping task {task.get('task_id')} — no matching properties in Notion")

# =========================
# Main
# =========================

def main():
    print("Syncing tasks...")
    sync_tasks()
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
