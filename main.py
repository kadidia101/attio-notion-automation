import os
import requests
import time
import datetime

# =========================
# Load secrets from environment
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]

DATABASES = {
    "tasks": os.environ.get("NOTION_DB_TASKS"),
    "companies": os.environ.get("NOTION_DB_COMPANIES"),
    "deals": os.environ.get("NOTION_DB_DEALS"),
    "campaigns": os.environ.get("NOTION_DB_CAMPAIGNS")
}

# =========================
# Field mapping: Attio field -> Notion property
# =========================
FIELD_MAPPING = {
    "tasks": {
       "content_plaintext": "Content",
        "is_completed": "Completed?",       # Notion select
        "deadline_at": "Due Date",
        "linked_records": "Linked Records",
        "assignees": "Assignees",
        "created_by_actor": "Created By",
        "created_at": "Created At",
        "record_id": "Attio ID"        # text
    },
    "companies": {
        "name": "Company",             # title
        "categories": "Categories",    # multi_select
        "linkedin": "LinkedIn",        # text
        "twitter": "Twitter",          # text
        "web_url": "Domains",          # url/text
        "description": "Description",  # rich_text, max 2000 chars
        "created_at": "Created At",     # date
        "record_id": "Attio ID"        # text
    },
    "deals": {
        "name": "Deal",                 # title
        "stage": "Deal Stage",          # select
        "value": "Deal Value",          # number
        "created_at": "Created At",     # date
        "web_url": "Website",            # url
        "record_id": "Attio ID"        # text
    },
    "campaigns": {
        "role": "Campaign",
        "status": "Status",
        "start_date": "Start Date",
        "end_date": "End Date",
        "created_at": "Created At",
        "web_url": "Website",
        "role": "Role",
        "country": "Country",
        "state": "State",
        "school_district": "School District",
        "sendemail": "Send Email",
        "emails": "Emails",
        "received_email": "Received Email",
        "campaign_link_views": "Campaign Link Views",
        "region": "Region",
        "institute_type": "Institute Type",
        "organization_type": "Organization Type",
        "record_id": "Attio ID"        # text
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
    """
    Builds a Notion properties dict from an Attio object.
    - Extracts record_id from the id dict for all object types.
    - Maps it to the Notion column 'Attio ID'.
    - Skips 'id' and 'assignees'.
    - Safely converts multi-select dicts to strings.
    """
    properties = {}
    missing_fields = []
    mapping = FIELD_MAPPING.get(object_type, {})

    skip_keys = ["id", "assignees"]

    # ==========================
    # Extract record ID for deduplication
    # ==========================
    id_obj = attio_obj.get("id")
    if object_type == "tasks":
        attio_id = id_obj.get("task_id") if isinstance(id_obj, dict) else str(id_obj)
    else:
        attio_id = id_obj.get("redord_id") if isinstance(id_obj, dict) else str(id_obj)

    if attio_id and "Attio ID" in notion_props:
        properties["Attio ID"] = {"rich_text": [{"text": {"content": attio_id}}]}
    else:
        print(f"WARNING: {object_type} missing ID for Attio ID mapping:", attio_obj)

    # ==========================
    # Generic field mapping
    # ==========================
    for key, value in attio_obj.items():
        if key in skip_keys or value is None or key == "values":
            continue

        prop_name = mapping.get(key, key)
        if prop_name not in notion_props:
            missing_fields.append(key)
            continue

        # Convert dict values to string if necessary
        if isinstance(value, dict):
            value = value.get("id") or value.get("record_id") or str(value)

        prop_type = notion_props[prop_name]

        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(value)}}]}
        elif prop_type == "rich_text":
            properties[prop_name] = {"rich_text": [{"text": {"content": str(value)}}]}
        elif prop_type == "select":
            properties[prop_name] = {"select": {"name": str(value)}}
        elif prop_type == "multi_select":
            options = []
            if isinstance(value, list):
                for v in value:
                    if isinstance(v, dict):
                        option_str = v.get("target_record_id") or v.get("id") or str(v)
                    else:
                        option_str = str(v)
                    options.append({"name": option_str})
            else:
                option_str = str(value)
                options = [{"name": option_str}]
            properties[prop_name] = {"multi_select": options}
        elif prop_type == "number":
            try:
                properties[prop_name] = {"number": float(value)}
            except:
                continue
        elif prop_type == "date":
            properties[prop_name] = {"date": {"start": str(value)}}
        elif prop_type == "url":
            properties[prop_name] = {"url": str(value)}

    # ==========================
    # Handle 'values' sub-fields
    # ==========================
    values = attio_obj.get("values", {})
    for key, prop_name in mapping.items():
        if key not in values or not values[key]:
            continue
        first_entry = values[key][0] if isinstance(values[key], list) else values[key]
        val = first_entry.get("value") or first_entry.get("text") or str(first_entry)

        if prop_name not in notion_props:
            missing_fields.append(key)
            continue

        prop_type = notion_props[prop_name]
        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(val)}}]}
        elif prop_type == "rich_text":
            properties[prop_name] = {"rich_text": [{"text": {"content": str(val)}}]}
        elif prop_type == "select":
            properties[prop_name] = {"select": {"name": str(val)}}
        elif prop_type == "multi_select":
            options = []
            if isinstance(val, list):
                for v in val:
                    if isinstance(v, dict):
                        option_str = v.get("target_record_id") or v.get("id") or str(v)
                    else:
                        option_str = str(v)
                    options.append({"name": option_str})
            else:
                option_str = str(val)
                options = [{"name": option_str}]
            properties[prop_name] = {"multi_select": options}
        elif prop_type == "number":
            try:
                properties[prop_name] = {"number": float(val)}
            except:
                continue
        elif prop_type == "date":
            properties[prop_name] = {"date": {"start": str(val)}}
        elif prop_type == "url":
            properties[prop_name] = {"url": str(val)}

    if missing_fields:
        print(f"Missing properties in Notion for fields: {missing_fields}")

    return properties

def find_notion_page_by_record_id(database_id, record_id):
    if not record_id:
        print("WARNING: Attio ID is empty, skipping query")
        return None

    url = f"https://api.notion.com/v1/databases/{database_id}/query"
    payload = {
        "filter": {
            "property": "Attio ID",
            "rich_text": {"equals": str(record_id)}
        }
    }

    response = requests.post(url, headers=HEADERS, json=payload)
    response.raise_for_status()
    results = response.json().get("results", [])
    return results[0] if results else None


def create_notion_item(database_id, properties):
    url = "https://api.notion.com/v1/pages"
    payload = {"parent": {"database_id": database_id}, "properties": properties}

    response = requests.post(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("ERROR FROM NOTION (create):")
        print(response.text)
    response.raise_for_status()
    return response.json()


def update_notion_item(page_id, properties):
    url = f"https://api.notion.com/v1/pages/{page_id}"
    payload = {"properties": properties}

    response = requests.patch(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("ERROR FROM NOTION (update):")
        print(response.text)
    response.raise_for_status()


def sync_object(object_type):
    """
    Syncs Attio objects to Notion, avoiding duplicates.
    - Extracts correct record_id (task_id for tasks, record_id for others)
    - Checks Notion for existing page with same Attio ID
    - Updates existing page or creates a new one
    """
    objects = get_attio_objects(object_type)
    notion_props = get_notion_properties(DATABASES[object_type])

    for obj in objects:
        # Extract the correct record_id for deduplication
        id_obj = obj.get("id", {})
        if object_type == "tasks":
            record_id = id_obj.get("task_id") if isinstance(id_obj, dict) else str(id_obj)
        else:
            record_id = id_obj.get("record_id") if isinstance(id_obj, dict) else str(id_obj)

        if not record_id:
            print(f"WARNING: {object_type} missing record ID: {obj}")
            continue

        # Build Notion properties (Attio ID is automatically included)
        properties = build_notion_properties(obj, notion_props, object_type)
        if not properties:
            continue

        # Check if page already exists in Notion
        existing_page = find_notion_page_by_record_id(
            DATABASES[object_type],
            record_id
        )

        if existing_page:
            update_notion_page(existing_page["id"], properties)
            print(f"Updated {object_type}: {record_id}")
        else:
            create_notion_item(DATABASES[object_type], properties)
            print(f"Created {object_type}: {record_id}")


# =========================
# Continuous runner
# =========================
def main_continuous():
    sleep_minutes = 15

    while True:
        print(f"\n=== Starting sync at {datetime.datetime.utcnow().isoformat()} ===")
        try:
            for obj_type in DATABASES.keys():
                print(f"Syncing {obj_type}...")
                sync_object(obj_type)
            print(f"=== Sync completed at {datetime.datetime.utcnow().isoformat()} ===")
        except Exception as e:
            print(f"Error during sync: {e}")

        print(f"Sleeping for {sleep_minutes} minutes...\n")
        time.sleep(sleep_minutes * 60)


if __name__ == "__main__":
    main_continuous()
