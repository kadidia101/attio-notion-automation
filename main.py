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
# Caches
# =========================
WORKSPACE_MEMBER_EMAIL_CACHE = {}
NOTION_USER_CACHE = {}

# =========================
# Helper functions
# =========================

def get_attio_objects(object_type, limit=50):
    print(f"[DEBUG] Fetching Attio objects for {object_type}")
    if object_type == "tasks":
        url = f"https://api.attio.com/v2/tasks?limit={limit}"
        resp = requests.get(url, headers=HEADERS_ATTIO)
        resp.raise_for_status()
        return resp.json().get("data", [])

    url = f"https://api.attio.com/v2/objects/{object_type}/records/query"
    payload = {"limit": limit, "offset": 0}
    all_records = []

    while True:
        resp = requests.post(url, headers=HEADERS_ATTIO, json=payload)
        resp.raise_for_status()
        data = resp.json().get("data", [])
        all_records.extend(data)

        print(f"[DEBUG] Retrieved {len(data)} records (total {len(all_records)})")

        if len(data) < limit:
            break
        payload["offset"] += limit

    return all_records


def get_notion_properties(database_id):
    url = f"https://api.notion.com/v1/databases/{database_id}"
    resp = requests.get(url, headers=HEADERS)
    resp.raise_for_status()
    return {k: v["type"] for k, v in resp.json()["properties"].items()}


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
        cv = entry.get("currency_value")
        if isinstance(cv, dict):
            return cv.get("amount")
        return cv
    return entry.get("value")

# =========================
# Workspace member helpers
# =========================

def get_attio_workspace_member(workspace_member_id):
    try:
        print(f"[DEBUG] Fetching workspace member {workspace_member_id}")
        url = f"https://api.attio.com/v2/workspace_members/{workspace_member_id}"
        resp = requests.get(url, headers=HEADERS_ATTIO)
        resp.raise_for_status()
        return resp.json().get("data", {})
    except Exception as e:
        print(f"[ERROR] Workspace member fetch failed: {e}")
        return None


def get_workspace_member_email(workspace_member_id):
    if workspace_member_id in WORKSPACE_MEMBER_EMAIL_CACHE:
        return WORKSPACE_MEMBER_EMAIL_CACHE[workspace_member_id]

    member = get_attio_workspace_member(workspace_member_id)
    email = member.get("email_address") if member else None
    WORKSPACE_MEMBER_EMAIL_CACHE[workspace_member_id] = email
    return email


def find_notion_user_by_email(email):
    if not email:
        return None

    if email in NOTION_USER_CACHE:
        return NOTION_USER_CACHE[email]

    resp = requests.get("https://api.notion.com/v1/users", headers=HEADERS)
    resp.raise_for_status()

    for user in resp.json().get("results", []):
        if user.get("person", {}).get("email") == email:
            NOTION_USER_CACHE[email] = user["id"]
            return user["id"]

    NOTION_USER_CACHE[email] = None
    return None

# =========================
# Build Notion properties
# =========================

def build_notion_properties(obj, notion_props, object_type):
    properties = {}
    values = obj.get("values", {})
    mapping = FIELD_MAPPING.get(object_type, {})

    for slug, notion_name in mapping.items():
        value = obj.get(slug) if slug in obj else extract_value(values, slug)
        if value is None or notion_name not in notion_props:
            continue

        prop_type = notion_props[notion_name]

        # ---- PERSON FIELDS ----
        if object_type == "tasks" and slug in ["assignees", "created_by_actor"]:
            people = []
            if isinstance(value, list):
                for actor in value:
                    actor_id = actor.get("id")
                    actor_type = actor.get("type")
                    
                    if actor_type != "workspace-member" or not actor_id:
                        print(f"[DEBUG] Skipping actor (type={actor_type}, id={actor_id})")
                        continue
                    
                    email = get_workspace_member_email(actor_id)
                    uid = find_notion_user_by_email(email)
                    if uid:
                        people.append({"id": uid})
            elif isinstance(value, dict):
                email = get_workspace_member_email(value.get("id"))
                uid = find_notion_user_by_email(email)
                if uid:
                    people.append({"id": uid})

            if people:
                properties[notion_name] = {"people": people}
            continue

        if object_type == "deals" and slug == "deal_owner":
            email = get_workspace_member_email(value.get("id"))
            uid = find_notion_user_by_email(email)
            if uid:
                properties[notion_name] = {"people": [{"id": uid}]}
            continue

        # ---- STANDARD FIELDS ----
        if prop_type == "title":
            properties[notion_name] = {"title": [{"text": {"content": str(value)[:2000]}}]}
        elif prop_type == "rich_text":
            properties[notion_name] = {"rich_text": [{"text": {"content": str(value)[:2000]}}]}
        elif prop_type == "select":
            properties[notion_name] = {"select": {"name": str(value)}}
        elif prop_type == "multi_select":
            options = []
        
            # Ensure value is a list
            values_list = value if isinstance(value, list) else [value]
        
            for v in values_list:
                # For Attio-style select objects
                if isinstance(v, dict) and "option" in v and isinstance(v["option"], dict):
                    title = v["option"].get("title", "Unknown")
                # Fallback for other dicts (like tasks)
                elif isinstance(v, dict):
                    title = v.get("title") or v.get("target_record_id") or "Unknown"
                else:
                    title = str(v)
        
                title = str(title).strip()
                if title:
                    options.append({"name": title})
        
            # Only assign if there’s something to send
            if options:
                properties[notion_name] = {"multi_select": options}
        elif prop_type == "number":
            try:
                properties[notion_name] = {"number": float(value)}
            except:
                pass
        elif prop_type == "date":
            properties[notion_name] = {"date": {"start": str(value)}}
        elif prop_type == "url" and isinstance(value, str):
            properties[notion_name] = {"url": value}

    return properties

# =========================
# Notion CRUD
# =========================

def create_notion_item(database_id, properties):
    payload = {"parent": {"database_id": database_id}, "properties": properties}
    resp = requests.post("https://api.notion.com/v1/pages", headers=HEADERS, json=payload)
    resp.raise_for_status()
    return resp.json()


def find_notion_page_by_attio_id(database_id, attio_id):
    payload = {"filter": {"property": "Attio ID", "rich_text": {"equals": attio_id}}}
    resp = requests.post(f"https://api.notion.com/v1/databases/{database_id}/query",
                          headers=HEADERS, json=payload)
    resp.raise_for_status()
    results = resp.json().get("results", [])
    return results[0] if results else None


def update_notion_page(page_id, properties):
    resp = requests.patch(f"https://api.notion.com/v1/pages/{page_id}",
                          headers=HEADERS, json={"properties": properties})
    resp.raise_for_status()
    return resp.json()

# =========================
# Sync logic
# =========================

def sync_object(object_type):
    print(f"[INFO] Syncing {object_type}")
    objects = get_attio_objects(object_type)
    notion_props = get_notion_properties(DATABASES[object_type])

    for obj in objects:
        id_obj = obj.get("id", {})
        record_id = (
            id_obj.get("task_id") if object_type == "tasks"
            else id_obj.get("record_id")
        )

        if not record_id:
            continue

        properties = build_notion_properties(obj, notion_props, object_type)
        if not properties:
            continue

        existing = find_notion_page_by_attio_id(DATABASES[object_type], record_id)
        if existing:
            update_notion_page(existing["id"], properties)
        else:
            create_notion_item(DATABASES[object_type], properties)

# =========================
# Main loop
# =========================

def main_continuous():
    while True:
        print(f"\n=== Sync started {datetime.datetime.utcnow().isoformat()} ===")
        try:
            for obj_type in DATABASES:
                sync_object(obj_type)
        except Exception as e:
            print(f"[ERROR] Sync failed: {e}")
        print("=== Sync finished ===\n")
        time.sleep(15 * 60)

if __name__ == "__main__":
    main_continuous()
