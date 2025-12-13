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
# Attio request with retry
# =========================
def attio_request_with_retry(method, url, headers=None, json=None, retries=3, backoff=5):
    for attempt in range(1, retries + 1):
        try:
            if method.lower() == "get":
                resp = requests.get(url, headers=headers)
            elif method.lower() == "post":
                resp = requests.post(url, headers=headers, json=json)
            else:
                raise ValueError("Unsupported method")
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.HTTPError as e:
            if resp.status_code >= 500:
                print(f"Attio server error ({resp.status_code}) on attempt {attempt}, retrying in {backoff}s...")
                time.sleep(backoff * attempt)
            else:
                raise e
    raise Exception(f"Attio request failed after {retries} attempts: {url}")

# =========================
# Helper functions
# =========================
def get_attio_objects(object_type, limit=100):
    if object_type == "tasks":
        url = f"https://api.attio.com/v2/tasks?limit={limit}"
        return attio_request_with_retry("get", url, headers=HEADERS_ATTIO).get("data", [])
    else:
        url = f"https://api.attio.com/v2/objects/{object_type}/records/query"
        payload = {"limit": limit, "offset": 0}
        all_records = []

        while True:
            data = attio_request_with_retry("post", url, headers=HEADERS_ATTIO, json=payload).get("data", [])
            all_records.extend(data)
            if len(data) < limit:
                break
            payload["offset"] += limit

        return all_records

def get_notion_properties(database_id):
    url = f"https://api.notion.com/v1/databases/{database_id}"
    resp = requests.get(url, headers=HEADERS)
    resp.raise_for_status()
    return {k: v["type"] for k, v in resp.json()["properties"].items()}

def build_notion_properties(obj, notion_props, object_type):
    properties = {}

    for prop_name, prop_type in notion_props.items():
        value = obj.get(prop_name)

        # Skip if no value
        if value is None:
            continue

        # Handle Select fields
        if prop_type == "select":
            # Special case: Completed column
            if prop_name.lower() == "completed" and isinstance(value, bool):
                properties[prop_name] = {"select": {"name": "Completed" if value else "Not Completed"}}
            else:
                # If value is a dict, try to extract 'title' or 'name'
                if isinstance(value, dict):
                    name = value.get("title") or value.get("name") or str(value)
                else:
                    name = str(value)
                properties[prop_name] = {"select": {"name": name}}

        # Handle Multi-select fields
        elif prop_type == "multi_select":
            options = []
            if isinstance(value, list):
                for v in value:
                    if isinstance(v, dict):
                        # If it's a record reference, use target_record_id
                        options.append({"name": str(v.get("target_record_id", v.get("title", "Unknown")))})
                    else:
                        options.append({"name": str(v)})
            else:
                options.append({"name": str(value)})
            properties[prop_name] = {"multi_select": options}

        # Handle Date fields
        elif prop_type == "date":
            properties[prop_name] = {"date": {"start": str(value)}}

        # Handle URL fields
        elif prop_type == "url":
            if str(value).startswith("http"):
                properties[prop_name] = {"url": str(value)}

        # Handle text/number fields
        elif prop_type == "text":
            properties[prop_name] = {"rich_text": [{"text": {"content": str(value)}}]}
        elif prop_type == "number":
            properties[prop_name] = {"number": float(value)}

    return properties


def create_notion_item(database_id, properties):
    try:
        resp = requests.post(
            "https://api.notion.com/v1/pages",
            headers=HEADERS,
            json={"parent": {"database_id": database_id}, "properties": properties}
        )
        resp.raise_for_status()
        return resp.json()
    except requests.exceptions.HTTPError as e:
        print(f"ERROR FROM NOTION (create): {resp.text}")
        raise e

def update_notion_item(page_id, properties):
    try:
        resp = requests.patch(
            f"https://api.notion.com/v1/pages/{page_id}",
            headers=HEADERS,
            json={"properties": properties}
        )
        resp.raise_for_status()
        return resp.json()
    except requests.exceptions.HTTPError as e:
        print(f"ERROR UPDATING NOTION PAGE: {resp.text}")
        raise e

def find_notion_page_by_record_id(database_id, record_id):
    # Query database for Record ID
    url = f"https://api.notion.com/v1/databases/{database_id}/query"
    payload = {"filter": {"property": "Record ID", "rich_text": {"equals": str(record_id)}}}
    try:
        resp = requests.post(url, headers=HEADERS, json=payload)
        resp.raise_for_status()
        results = resp.json().get("results", [])
        return results[0] if results else None
    except requests.exceptions.HTTPError as e:
        print(f"ERROR querying Notion database: {resp.text}")
        return None

def sync_object(object_type):
    try:
        objects = get_attio_objects(object_type)
        notion_props = get_notion_properties(DATABASES[object_type])

        for obj in objects:
            # Extract record_id for uniqueness
            id_info = obj.get("id") or {}
            record_id = id_info.get("task_id") or id_info.get("record_id") or id_info.get("object_id")
            if not record_id:
                print(f"WARNING: {object_type} missing ID: {obj}")
                continue

            properties = build_notion_properties(obj, notion_props, object_type)
            if not properties:
                continue

            existing_page = find_notion_page_by_record_id(DATABASES[object_type], record_id)
            if existing_page:
                update_notion_item(existing_page["id"], properties)
                print(f"Updated {object_type}: {record_id}")
            else:
                create_notion_item(DATABASES[object_type], properties)
                print(f"Created {object_type}: {record_id}")

    except Exception as e:
        print(f"Error syncing {object_type}: {e}")

# =========================
# Continuous main
# =========================
def main_continuous():
    sleep_minutes = 15
    while True:
        print(f"\n=== Starting sync at {datetime.datetime.utcnow().isoformat()} ===")
        for obj_type in DATABASES.keys():
            sync_object(obj_type)
        print(f"=== Sync completed at {datetime.datetime.utcnow().isoformat()} ===")
        print(f"Sleeping for {sleep_minutes} minutes...\n")
        time.sleep(sleep_minutes * 60)

if __name__ == "__main__":
    main_continuous()
