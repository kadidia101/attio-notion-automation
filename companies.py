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
FIELD_MAPPING = {
    "tasks": {
        "content_plaintext": "Content",
        "is_completed": "Completed?",  # Notion select
        "deadline_at": "Due Date",
        "linked_records": "Linked Records",
        "created_by_actor": "Created By",
        "created_at": "Created At"
    },
    "companies": {
        "name": "Company",
        "categories": "Categories",  # select
        "linkedin": "LinkedIn",      # text
        "twitter": "Twitter",        # text
        "web_url": "Domains",        # url
        "description": "Description",# text
        "created_at": "Created At"   # date
    },
    "deals": {
        "name": "Deal",
        "stage": "Deal Stage",       # select
        "value": "Deal Value"        # number
    },
    "campaigns": {
        "name": "Campaign",
        "status": "Status",          # select
        "start_date": "Start Date",  # date
        "end_date": "End Date"       # date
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

def build_notion_properties(attio_obj, notion_props, object_type):
    properties = {}
    missing_fields = []

    mapping = FIELD_MAPPING.get(object_type, {})

    for key, value in attio_obj.items():
        # Skip nulls or internal IDs
        if value is None or key in ["id", "assignees", "linked_records"]:
            continue

        prop_name = mapping.get(key, key)

        if prop_name not in notion_props:
            missing_fields.append(key)
            continue

        prop_type = notion_props[prop_name]

        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(value)}}]}
        elif prop_type == "rich_text":
            text_val = str(value)
            if len(text_val) > 2000:  # Notion limit
                text_val = text_val[:2000]
            properties[prop_name] = {"rich_text": [{"text": {"content": text_val}}]}
        elif prop_type == "multi_select":
            if isinstance(value, list):
                options = [{"name": str(v)} for v in value]
            else:
                options = [{"name": str(value)}]
            properties[prop_name] = {"multi_select": options}
        elif prop_type == "select":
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
        elif prop_type == "url":
            properties[prop_name] = {"url": str(value)}
        else:
            continue

    if missing_fields:
        print(f"Missing properties in Notion for fields: {missing_fields}")

    return properties

def create_or_update_notion_item(database_id, attio_id, properties):
    # Include Attio ID for tracking
    properties["Attio ID"] = {"rich_text": [{"text": {"content": attio_id}}]}

    # Check if page exists
    query_url = f"https://api.notion.com/v1/databases/{database_id}/query"
    query = {"filter": {"property": "Attio ID", "rich_text": {"equals": attio_id}}}
    response = requests.post(query_url, headers=HEADERS, json=query)
    response.raise_for_status()
    results = response.json().get("results", [])

    if results:
        # Update existing page
        page_id = results[0]["id"]
        update_url = f"https://api.notion.com/v1/pages/{page_id}"
        response = requests.patch(update_url, headers=HEADERS, json={"properties": properties})
        if response.status_code >= 400:
            print("ERROR UPDATING NOTION PAGE:", response.text)
        response.raise_for_status()
        return response.json()
    else:
        # Create new page
        create_url = "https://api.notion.com/v1/pages"
        payload = {"parent": {"database_id": database_id}, "properties": properties}
        response = requests.post(create_url, headers=HEADERS, json=payload)
        if response.status_code >= 400:
            print("ERROR CREATING NOTION PAGE:", response.text)
        response.raise_for_status()
        return response.json()

def sync_object(object_type):
    print(f"Syncing {object_type}...")
    objects = get_attio_objects(object_type)
    notion_props = get_notion_properties(DATABASES[object_type])

    for obj in objects:
        properties = build_notion_properties(obj, notion_props, object_type)
        attio_id = obj.get("id") or obj.get("record_id")
        if not properties:
            print(f"Skipping {object_type} object {attio_id} — no matching properties in Notion")
            continue
        create_or_update_notion_item(DATABASES[object_type], attio_id, properties)

# =========================
# Main
# =========================
def main():
    for obj_type in ["tasks", "companies", "deals", "campaigns"]:
        sync_object(obj_type)
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
