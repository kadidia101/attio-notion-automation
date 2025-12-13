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

    return data

def get_notion_properties(database_id):
    url = f"https://api.notion.com/v1/databases/{database_id}"
    response = requests.get(url, headers=HEADERS)
    response.raise_for_status()
    data = response.json()
    return {k: v["type"] for k, v in data["properties"].items()}

def build_notion_properties(attio_obj, notion_props):
    properties = {}
    for key, value in attio_obj.items():
        # Skip ID fields and linked_records
        if key in ["id", "linked_records", "workspace_id"]:
            continue
        if value is None:
            continue

        # Try to find a matching property in Notion (case-insensitive)
        prop_name = None
        for nprop in notion_props.keys():
            if nprop.lower() == key.lower():
                prop_name = nprop
                break
        if not prop_name:
            continue

        prop_type = notion_props[prop_name]

        # Map based on Notion property type
        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(value)}}]}
        elif prop_type == "rich_text":
            properties[prop_name] = {"rich_text": [{"text": {"content": str(value)}}]}
        elif prop_type == "multi_select" and key == "assignees":
            if isinstance(value, list):
                options = [{"name": str(v.get("full_name", "Unknown"))} for v in value]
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
