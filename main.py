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
    "deals": os.environ.get("NOTION_DB_DEALS"),
    "campaigns": os.environ.get("NOTION_DB_CAMPAIGNS"),
    "emails": os.environ.get("NOTION_DB_EMAILS"),
    "calls": os.environ.get("NOTION_DB_CALLS")
}

# =========================
# Field mapping: Attio field -> Notion property
# =========================
FIELD_MAPPING = {
    "tasks": {
        "content_plaintext": "Content",
        "is_completed": "Completed?",
        "deadline_at": "Due Date",
        "linked_records": "Linked Records",
        "assignees": "Assigned To",
        "created_by_actor": "Created By",
        "created_at": "Created At",
        "record_id": "Attio ID"
    },
    "deals": {
        "name": "Deal",
        "stage": "Deal Stage",
        "value": "Deal Value",
        "created_at": "Created At",
        "web_url": "Website",
        "deal_owner": "Deal Owner",
        "record_id": "Attio ID"
    },
    "emails": {
        "email_name": "Email Name",
        "web_url": "URLs",
        "record_id": "Attio ID",
        "created_by": "Created By"
    },
    "calls": {
        "title": "Call Title",
        "call_recording_id": "Call ID",
        "meeting_id": "Meeting ID",
        "workspace_id": "Workspace ID",
        "status": "Status",
        "created_by_actor": "Created By",
        "created_at": "Created At",
        "web_url": "URL"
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
        "record_id": "Attio ID"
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

def get_attio_objects(object_type, limit=50):
    print(f"[DEBUG] Fetching Attio objects for {object_type}...")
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
            print(f"[DEBUG] Fetched {len(data)} records (total so far: {len(all_records)})")

            if len(data) < limit:
                break
            payload["offset"] += limit

        return all_records

def get_notion_properties(database_id):
    print(f"[DEBUG] Getting Notion properties for database {database_id}")
    url = f"https://api.notion.com/v1/databases/{database_id}"
    response = requests.get(url, headers=HEADERS)
    response.raise_for_status()
    data = response.json()
    return {k: v["type"] for k, v in data["properties"].items()}

def get_attio_attribute_option_map(object_type):
    url = f"https://api.attio.com/v2/objects/{object_type}/attributes"
    response = requests.get(url, headers=HEADERS_ATTIO)
    response.raise_for_status()
    option_map = {}
    for attr in response.json().get("data", []):
        slug = attr.get("slug")
        options = attr.get("options", [])
        if slug and options:
            option_map[slug] = {opt["id"]: opt["title"] for opt in options if "id" in opt and "title" in opt}
    return option_map

def extract_value(values, slug):
    entries = values.get(slug, [])
    if not entries:
        return None
    entry = entries[0]
    attr_type = entry.get("attribute_type")
    if attr_type in ("status", "select"):
        return entry.get("status", {}).get("title") or entry.get("option", {}).get("title")
    if attr_type == "timestamp":
        return entry.get("value")
    if attr_type == "currency":
        if isinstance(entry.get("currency_value"), (int, float)):
            return entry.get("currency_value")
        if isinstance(entry.get("currency_value"), dict):
            return entry["currency_value"].get("amount")
        return None
    return entry.get("value")

# --------------------------
# Attio -> Notion person helpers
# --------------------------

def get_attio_person_email(record_id):
    try:
        print(f"[DEBUG] Fetching Attio person email for record_id={record_id}")
        url = f"https://api.attio.com/v2/objects/people/records/{record_id}"
        resp = requests.get(url, headers=HEADERS_ATTIO)
        resp.raise_for_status()
        data = resp.json().get("data", {})
        emails = data.get("values", {}).get("email_addresses", [])
        if emails:
            return emails[0].get("email_address")
    except Exception as e:
        print(f"[ERROR] Failed to fetch Attio person email: {e}")
    return None

def find_notion_user_by_email(email):
    print(f"[DEBUG] Searching Notion users for email={email}")
    url = "https://api.notion.com/v1/users"
    resp = requests.get(url, headers=HEADERS)
    resp.raise_for_status()
    users = resp.json().get("results", [])
    for u in users:
        if "person" in u and u["person"].get("email") == email:
            print(f"[DEBUG] Found Notion user id={u['id']} for email={email}")
            return u["id"]
    print(f"[DEBUG] Notion user not found for email={email}")
    return None

def link_person_property(email):
    user_id = find_notion_user_by_email(email)
    if user_id:
        return {"people": [{"id": user_id}]}
    return None

# --------------------------
# Build properties for Notion
# --------------------------
def build_notion_properties(obj, notion_props, object_type):
    properties = {}
    values = obj.get("values", {})
    mapping = FIELD_MAPPING.get(object_type, {})

    for slug, notion_name in mapping.items():
        # top-level field
        if slug in obj:
            value = obj[slug]
        else:
            value = extract_value(values, slug)

        if value is None or notion_name not in notion_props:
            continue

        prop_type = notion_props[notion_name]

        # -------- PERSON LINKING --------
        if object_type == "tasks" and slug in ["assignees", "created_by_actor"]:
            print(f"[DEBUG] Processing {slug} for object {obj.get('id')}")
            print(f"[DEBUG] Raw value: {value}")
            if isinstance(value, list):
                people_prop = {"people": []}
                for assignee in value:
                    record_id = assignee.get("id") or assignee.get("record_id")
                    if record_id:
                        email = get_attio_person_email(record_id)
                        if email:
                            user_id = find_notion_user_by_email(email)
                            if user_id:
                                people_prop["people"].append({"id": user_id})
                if people_prop["people"]:
                    properties[notion_name] = people_prop
            else:
                record_id = value.get("id") or value.get("record_id")
                if record_id:
                    email = get_attio_person_email(record_id)
                    prop = link_person_property(email)
                    if prop:
                        properties[notion_name] = prop
            continue

        if object_type == "deals" and slug == "deal_owner":
            record_id = value.get("id") or value.get("record_id")
            if record_id:
                email = get_attio_person_email(record_id)
                prop = link_person_property(email)
                if prop:
                    properties[notion_name] = prop
            continue

        # -------- OTHER PROPERTY TYPES --------
        if prop_type == "title":
            properties[notion_name] = {"title": [{"text": {"content": str(value)[:2000]}}]}
        elif prop_type == "rich_text":
            properties[notion_name] = {"rich_text": [{"text": {"content": str(value)[:2000]}}]}
        elif prop_type == "select":
            if isinstance(value, dict) and "status" in value:
                value = value["status"].get("title")
            elif slug == "is_completed":
                value = "Completed" if value else "Not Completed"
            properties[notion_name] = {"select": {"name": str(value)}}
        elif prop_type == "multi_select":
            options = []
            values_list = value if isinstance(value, list) else [value]
            for v in values_list:
                if isinstance(v, dict) and "option" in v and isinstance(v["option"], dict):
                    title = v["option"].get("title", "Unknown")
                elif isinstance(v, dict):
                    title = v.get("title") or v.get("target_record_id") or "Unknown"
                else:
                    title = str(v)
                title = str(title).strip()
                if title:
                    options.append({"name": title})
            if options:
                properties[notion_name] = {"multi_select": options}
        elif prop_type == "number":
            try:
                properties[notion_name] = {"number": float(value)}
            except:
                continue
        elif prop_type == "date":
            properties[notion_name] = {"date": {"start": str(value)}}
        elif prop_type == "url":
            if isinstance(value, str) and value.startswith("http"):
                properties[notion_name] = {"url": value}

    return properties

# --------------------------
# Notion CRUD helpers
# --------------------------
def create_notion_item(database_id, properties):
    url = "https://api.notion.com/v1/pages"
    payload = {"parent": {"database_id": database_id}, "properties": properties}
    response = requests.post(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("[ERROR] Notion create error:")
        print(response.text)
    response.raise_for_status()
    print(f"[DEBUG] Created page in Notion database {database_id}")
    return response.json()

def find_notion_page_by_attio_id(database_id, attio_id):
    url = f"https://api.notion.com/v1/databases/{database_id}/query"
    payload = {"filter": {"property": "Attio ID", "rich_text": {"equals": attio_id}}}
    response = requests.post(url, headers=HEADERS, json=payload)
    response.raise_for_status()
    results = response.json().get("results", [])
    if results:
        print(f"[DEBUG] Found existing Notion page for Attio ID {attio_id}")
        return results[0]
    return None

def update_notion_page(page_id, properties):
    url = f"https://api.notion.com/v1/pages/{page_id}"
    payload = {"properties": properties}
    response = requests.patch(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("[ERROR] Notion update error:")
        print(response.text)
    response.raise_for_status()
    print(f"[DEBUG] Updated Notion page {page_id}")
    return response.json()

# --------------------------
# Sync logic
# --------------------------
def sync_object(object_type):
    print(f"[DEBUG] Starting sync for {object_type}")
    objects = get_attio_objects(object_type)
    notion_props = get_notion_properties(DATABASES[object_type])

    for obj in objects:
        id_obj = obj.get("id", {})
        if object_type == "tasks":
            record_id = id_obj.get("task_id") if isinstance(id_obj, dict) else str(id_obj)
        else:
            record_id = id_obj.get("record_id") if isinstance(id_obj, dict) else str(id_obj)
        if not record_id:
            print(f"[WARNING] {object_type} missing record ID: {obj}")
            continue

        properties = build_notion_properties(obj, notion_props, object_type)
        if not properties:
            print(f"[DEBUG] No properties to update for {object_type} {record_id}")
            continue

        existing_page = find_notion_page_by_attio_id(DATABASES[object_type], record_id)
        if existing_page:
            update_notion_page(existing_page["id"], properties)
            print(f"[INFO] Updated {object_type} {record_id}")
        else:
            create_notion_item(DATABASES[object_type], properties)
            print(f"[INFO] Created {object_type} {record_id}")

# =========================
# Continuous sync loop
# =========================
ATTRIBUTE_OPTION_MAP = {
    "companies": get_attio_attribute_option_map("companies"),
}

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
            print(f"[ERROR] Error during sync: {e}")

        print(f"[INFO] Sleeping for {sleep_minutes} minutes...\n")
        time.sleep(sleep_minutes * 60)

if __name__ == "__main__":
    main_continuous()
