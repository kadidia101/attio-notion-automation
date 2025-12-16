import os
import requests
import time
import datetime

# =========================
# Secrets
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]

DATABASES = {
    "tasks": os.environ.get("NOTION_DB_TASKS"),
    "deals": os.environ.get("NOTION_DB_DEALS"),
    "campaigns": os.environ.get("NOTION_DB_CAMPAIGNS"),
}

# =========================
# Field mapping
# =========================
FIELD_MAPPING = {
    "tasks": {
        "content_plaintext": "Content",
        "is_completed": "Completed?",
        "deadline_at": "Due Date",
        "linked_records": "Linked Records",
        "assignees": "Assignees",
        "created_by_actor": "Created By",
        "created_at": "Created At",
        "record_id": "Attio ID",
        "assignees": "Assigned To"
    },
    "deals": {
        "name": "Deal",
        "stage": "Deal Stage",
        "value": "Deal Value",
        "created_at": "Created At",
        "web_url": "Website",
        "owner": "Deal Owner",   # Person
        "record_id": "Attio ID",
        "segment": "Segment" #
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
        "record_id": "Attio ID",
    },
}

# =========================
# Headers
# =========================
HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": "2022-06-28",
    "Content-Type": "application/json",
}

HEADERS_ATTIO = {
    "Authorization": f"Bearer {ATTIO_API_KEY}",
}

# =========================
# Helper functions
# =========================

def get_attio_objects(object_type, limit=50):
    if object_type == "tasks":
        url = f"https://api.attio.com/v2/tasks?limit={limit}"
        r = requests.get(url, headers=HEADERS_ATTIO)
        r.raise_for_status()
        return r.json().get("data", [])
    else:
        url = f"https://api.attio.com/v2/objects/{object_type}/records/query"
        payload = {"limit": limit, "offset": 0, "sort": [{"attribute": "created_at", "direction": "desc"}]}
        all_records = []

        while True:
            r = requests.post(url, headers=HEADERS_ATTIO, json=payload)
            r.raise_for_status()
            data = r.json().get("data", [])
            all_records.extend(data)
            if len(data) < limit:
                break
            payload["offset"] += limit
        return all_records

# =========================
# Person helpers
# =========================

def extract_person_email(obj):
    if not isinstance(obj, dict):
        return None
    if obj.get("email"):
        return obj["email"].lower()
    actor = obj.get("actor")
    if isinstance(actor, dict) and actor.get("email"):
        return actor["email"].lower()
    return None

def extract_task_assignee_emails(task):
    emails = []
    for a in task.get("assignees", []):
        email = extract_person_email(a)
        if email:
            emails.append(email)
    return emails

def extract_task_creator_email(task):
    return extract_person_email(task.get("created_by_actor"))

def extract_deal_owner_email(deal):
    return extract_person_email(deal.get("owner"))

# =========================
# Notion helpers
# =========================

def get_notion_properties(database_id):
    r = requests.get(f"https://api.notion.com/v1/databases/{database_id}", headers=HEADERS)
    r.raise_for_status()
    return {k: v["type"] for k, v in r.json()["properties"].items()}

def find_notion_page_by_attio_id(database_id, attio_id):
    payload = {
        "filter": {
            "property": "Attio ID",
            "rich_text": {"equals": attio_id}
        }
    }
    r = requests.post(f"https://api.notion.com/v1/databases/{database_id}/query", headers=HEADERS, json=payload)
    r.raise_for_status()
    results = r.json().get("results", [])
    return results[0] if results else None

def create_notion_item(database_id, properties):
    r = requests.post(f"https://api.notion.com/v1/pages", headers=HEADERS, json={"parent": {"database_id": database_id}, "properties": properties})
    if r.status_code >= 400:
        print("❌ NOTION CREATE ERROR")
        print(r.text)
        print("Payload:", properties)
    r.raise_for_status()

def update_notion_page(page_id, properties):
    r = requests.patch(f"https://api.notion.com/v1/pages/{page_id}", headers=HEADERS, json={"properties": properties})
    if r.status_code >= 400:
        print("❌ NOTION UPDATE ERROR")
        print(r.text)
        print("Payload:", properties)
    r.raise_for_status()
    
def extract_value(values, slug):
    """
    Extracts the value of a given slug from Attio record values.
    Handles select, status, timestamp, currency, and default types.
    """
    entries = values.get(slug, [])
    if not entries:
        return None

    entry = entries[0]
    attr_type = entry.get("attribute_type")

    # ---- STATUS / SELECT ----
    if attr_type in ("status", "select"):
        return entry.get("status", {}).get("title") or entry.get("option", {}).get("title")

    # ---- TIMESTAMP / DATE ----
    if attr_type == "timestamp":
        return entry.get("value")

    # ---- CURRENCY / NUMBER ----
    if attr_type == "currency":
        if isinstance(entry.get("currency_value"), (int, float)):
            return entry.get("currency_value")
        if isinstance(entry.get("currency_value"), dict):
            return entry["currency_value"].get("amount")
        return None

    # ---- DEFAULT ----
    return entry.get("value")

# =========================
# Build properties
# =========================

def build_notion_properties(obj, notion_props, object_type):
    properties = {}
    values = obj.get("values", {})
    mapping = FIELD_MAPPING[object_type]

    # Extract emails for tasks and deals
    task_assignees = extract_task_assignee_emails(obj) if object_type=="tasks" else []
    task_creator = extract_task_creator_email(obj) if object_type=="tasks" else None
    deal_owner = extract_deal_owner_email(obj) if object_type=="deals" else None

    for slug, notion_name in mapping.items():
        # --- Person fields ---
        if object_type=="tasks" and notion_name=="Assigned To":
            if task_assignees:
                properties["Assigned To"] = {"people": [{"email": e} for e in task_assignees]}
                print(f"DEBUG Assigned To: {task_assignees}")
            continue
        if object_type=="tasks" and notion_name=="Created By":
            if task_creator:
                properties["Created By"] = {"people": [{"email": task_creator}]}
                print(f"DEBUG Created By: {task_creator}")
            continue
        if object_type=="deals" and notion_name=="Deal Owner":
            if deal_owner:
                properties["Deal Owner"] = {"people": [{"email": deal_owner}]}
                print(f"DEBUG Deal Owner: {deal_owner}")
            continue

        # --- Regular fields ---
        value = obj.get(slug) or extract_value(values, slug)
        if value is None or notion_name not in notion_props:
            continue
        prop_type = notion_props[notion_name]
        if prop_type=="title":
            properties[notion_name] = {"title":[{"text":{"content":str(value)[:2000]}}]}
        elif prop_type=="rich_text":
            properties[notion_name] = {"rich_text":[{"text":{"content":str(value)[:2000]}}]}
        elif prop_type == "select":
            # handle Attio status objects
            if isinstance(value, dict) and "status" in value:
                value = value["status"].get("title")
            # handle completed flag
                elif slug == "is_completed":
                value = "Completed" if value else "Not Completed"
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
        elif prop_type=="number":
            try: properties[notion_name] = {"number":float(value)}
            except: pass
        elif prop_type=="date":
            properties[notion_name] = {"date":{"start":str(value)}}
        elif prop_type=="url" and isinstance(value,str):
            properties[notion_name] = {"url":value}

    # --- Guarantee title ---
    has_title = any(prop_type=="title" and prop_name in properties for prop_name, prop_type in notion_props.items())
    if not has_title:
        fallback = obj.get("content_plaintext") or obj.get("name") or f"{object_type} {obj.get('id',{}).get('record_id','')}"
        for prop_name, prop_type in notion_props.items():
            if prop_type=="title":
                properties[prop_name] = {"title":[{"text":{"content":str(fallback)[:2000]}}]}
                break

    # Always include Attio ID
    if "Attio ID" in notion_props and "Attio ID" not in properties:
        record_id = obj.get("id",{}).get("record_id") or obj.get("id",{}).get("task_id")
        if record_id: properties["Attio ID"] = {"rich_text":[{"text":{"content":str(record_id)}}]}

    return properties

# =========================
# Sync logic
# =========================

def sync_object(object_type):
    notion_props = get_notion_properties(DATABASES[object_type])
    attio_objects = get_attio_objects(object_type)
    print(f"DEBUG {object_type} count: {len(attio_objects)}")

    for obj in attio_objects:
        id_obj = obj.get("id",{})
        record_id = id_obj.get("task_id") if object_type=="tasks" else id_obj.get("record_id")
        if not record_id:
            print(f"WARNING: missing record ID: {obj}")
            continue

        existing_page = find_notion_page_by_attio_id(DATABASES[object_type], str(record_id))
        properties = build_notion_properties(obj, notion_props, object_type)
        if not properties:
            print(f"WARNING: no properties built for {record_id}")
            continue

        if existing_page:
            print(f"DEBUG Updating {object_type} {record_id}")
            print("DEBUG existing Notion page properties:", existing_page["properties"])
            update_notion_page(existing_page["id"], properties)
        else:
            print(f"DEBUG Creating {object_type} {record_id}")
            create_notion_item(DATABASES[object_type], properties)

# =========================
# Main loop
# =========================
def main():
    sleep_minutes = 1
    while True:
        print(f"\n=== Sync start {datetime.datetime.utcnow().isoformat()} ===")
        for obj_type in DATABASES:
            print(f"Syncing {obj_type}...")
            sync_object(obj_type)
        print("=== Sync complete ===")
        time.sleep(sleep_minutes * 60)

if __name__ == "__main__":
    main()
