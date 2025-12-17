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
        "is_completed": "Completed?",       # Notion select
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

def get_attio_people_lookup():
    """
    Returns a dict: Attio person record ID -> list of emails
    """
    people_lookup = {}
    url = "https://api.attio.com/v2/objects/people/records/query"
    payload = {"limit": 100, "offset": 0}

    while True:
        response = requests.post(url, headers=HEADERS_ATTIO, json=payload)
        response.raise_for_status()
        data = response.json().get("data", [])

        for person in data:
            # Attio person ID (string)
            record_id = person.get("id", {}).get("record_id")
            if not record_id:
                continue

            # Collect all emails
            emails = []
            for e in person.get("values", {}).get("email_addresses", []):
                email = e.get("email_address")
                if email:
                    emails.append(email)

            if emails:
                people_lookup[record_id] = emails

        if len(data) < payload["limit"]:
            break
        payload["offset"] += payload["limit"]

    return people_lookup


def get_notion_users():
    """
    Return dict mapping Notion user email -> Notion user ID.
    """
    email_to_id = {}
    url = "https://api.notion.com/v1/users"
    while url:
        response = requests.get(url, headers=HEADERS)
        response.raise_for_status()
        data = response.json()
        for user in data.get("results", []):
            if "person" in user and user["person"].get("email"):
                email_to_id[user["person"]["email"]] = user["id"]
        cursor = data.get("next_cursor")
        url = f"https://api.notion.com/v1/users?start_cursor={cursor}" if cursor else None
    return email_to_id

def build_notion_properties(obj, notion_props, object_type, people_lookup=None, attio_people=None):
    properties = {}
    values = obj.get("values", {})
    mapping = FIELD_MAPPING.get(object_type, {})

    for slug, notion_name in mapping.items():
        if slug in obj:
            value = obj[slug]
        else:
            value = extract_value(values, slug)

        if value is None or notion_name not in notion_props:
            continue

        prop_type = notion_props[notion_name]

        # --- handle people linking ---
        # inside build_notion_properties
        if slug in ["assignees", "deal_owner", "created_by_actor"]:
            notion_people = []
            values_list = value if isinstance(value, list) else [value]
        
            for v in values_list:
                email = None
                name = None
                attio_id = None
        
                if isinstance(v, dict):
                    # Attio gives us referenced_actor_id
                    attio_id = v.get("id") or v.get("referenced_actor_id")
                    if attio_id:
                        emails = attio_people_lookup.get(attio_id, [])
                        for e in emails:
                            if e in notion_users_lookup:
                                notion_people.append({"id": notion_users_lookup[e]})
                                print(f"[DEBUG] Linking {slug} via email: {e}")
                    # fallback if no id
                    email = v.get("email")
                    name = v.get("name")
        
                # fallback by email/name directly
                if email and email in notion_users_lookup:
                    notion_people.append({"id": notion_users_lookup[email]})
                    print(f"[DEBUG] Linking {slug} via email: {email}")
                elif name and name in notion_users_lookup:
                    notion_people.append({"id": notion_users_lookup[name]})
                    print(f"[DEBUG] Linking {slug} via name: {name}")
        
            if notion_people:
                properties[notion_name] = {"people": notion_people}
                print(f"[DEBUG] Assigned {notion_name} property: {properties[notion_name]}")


        # --- handle other property types ---
        elif prop_type == "title":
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

def create_notion_item(database_id, properties):
    url = "https://api.notion.com/v1/pages"
    payload = {"parent": {"database_id": database_id}, "properties": properties}
    response = requests.post(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("ERROR FROM NOTION (create):")
        print(response.text)
    response.raise_for_status()
    return response.json()

def find_notion_page_by_attio_id(database_id, attio_id):
    url = f"https://api.notion.com/v1/databases/{database_id}/query"
    payload = {"filter": {"property": "Attio ID", "rich_text": {"equals": attio_id}}}
    response = requests.post(url, headers=HEADERS, json=payload)
    response.raise_for_status()
    results = response.json().get("results", [])
    return results[0] if results else None

def update_notion_page(page_id, properties):
    url = f"https://api.notion.com/v1/pages/{page_id}"
    payload = {"properties": properties}
    response = requests.patch(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("ERROR UPDATING NOTION PAGE:")
        print(response.text)
    response.raise_for_status()
    return response.json()

def sync_object(object_type):
    """
    Syncs objects from Attio to Notion for a given object type.
    Handles people linking via Attio person ID -> email -> Notion user ID.
    """
    print(f"[INFO] Starting sync for {object_type}...")

    # Fetch lookups once per sync
    attio_people_lookup = get_attio_people_lookup()  # Attio person ID -> list of emails
    notion_users_lookup = get_notion_users()         # email -> Notion user ID
    notion_props = get_notion_properties(DATABASES[object_type])
    objects = get_attio_objects(object_type)

    for obj in objects:
        # Extract Attio record ID
        id_obj = obj.get("id", {})
        if object_type == "tasks":
            record_id = id_obj.get("task_id") if isinstance(id_obj, dict) else str(id_obj)
        else:
            record_id = id_obj.get("record_id") if isinstance(id_obj, dict) else str(id_obj)

        if not record_id:
            print(f"[WARNING] {object_type} missing record ID: {obj}")
            continue

        # Build properties, including people
        properties = build_notion_properties(
            obj,
            notion_props,
            object_type,
            people_lookup=notion_users_lookup,
            attio_people_lookup=attio_people_lookup
        )

        # Always include Attio ID in Notion
        if "Attio ID" in notion_props:
            properties["Attio ID"] = {"rich_text": [{"text": {"content": record_id}}]}

        if not properties:
            print(f"[DEBUG] No properties to update for {record_id}")
            continue

        # Check if page exists
        existing_page = find_notion_page_by_attio_id(DATABASES[object_type], record_id)
        if existing_page:
            update_notion_page(existing_page["id"], properties)
            print(f"[INFO] Updated {object_type}: {record_id}")
        else:
            create_notion_item(DATABASES[object_type], properties)
            print(f"[INFO] Created {object_type}: {record_id}")

# =========================
# Continuous sync loop
# =========================
def main_continuous():
    sleep_minutes = 15
    while True:
        print(f"\n=== Starting sync at {datetime.datetime.utcnow().isoformat()} ===")
        try:
            people_lookup = get_notion_users()
            attio_people = get_attio_people_lookup()
            for obj_type in DATABASES.keys():
                print(f"Syncing {obj_type}...")
                sync_object(obj_type, people_lookup, attio_people)
            print(f"=== Sync completed at {datetime.datetime.utcnow().isoformat()} ===")
        except Exception as e:
            print(f"Error during sync: {e}")
        print(f"Sleeping for {sleep_minutes} minutes...\n")
        time.sleep(sleep_minutes * 60)

if __name__ == "__main__":
    main_continuous()
