import os
import requests
import time
import datetime
import hashlib
import json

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
# Field mapping: Attio → Notion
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
        "owner": "Deal Owner",
        "segment": "Segment",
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
        "record_id": "Attio ID",
        "start": "Call Date",
        "participants": "Participants",
        "web_url": "Call Recording Links"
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
# Fields to track for hash
# =========================
FIELDS_TO_TRACK = {
    "calls": ["title", "start", "end", "participants", "web_url"],
    "tasks": ["content_plaintext", "is_completed", "deadline_at", "assignees", "linked_records", "record_id"],
    "deals": ["name", "stage", "value", "created_at", "web_url", "owner", "segment", "record_id"],
    "emails": ["email_name", "web_url", "record_id", "created_by"],
    "campaigns": ["role", "status", "start_date", "end_date", "web_url", "record_id"]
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
def compute_object_hash(obj, fields_to_track):
    relevant_data = {k: obj.get(k) for k in fields_to_track}
    serialized = json.dumps(relevant_data, sort_keys=True)
    return hashlib.md5(serialized.encode()).hexdigest()

def get_attio_objects(object_type, limit=50):
    if object_type == "tasks":
        url = f"https://api.attio.com/v2/tasks?limit={limit}"
        response = requests.get(url, headers=HEADERS_ATTIO, timeout=15)
        response.raise_for_status()
        return response.json().get("data", [])

    elif object_type == "calls":
        url = f"https://api.attio.com/v2/meetings?limit={limit}"
        response = requests.get(url, headers=HEADERS_ATTIO, timeout=15)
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

def get_call_recordings(meeting_id):
    recordings = []
    url = f"https://api.attio.com/v2/meetings/{meeting_id}/call_recordings"
    while url:
        response = requests.get(url, headers=HEADERS_ATTIO)
        response.raise_for_status()
        data = response.json()
        for r in data.get("data", []):
            web_url = r.get("web_url")
            if web_url:
                recordings.append(web_url)
        next_cursor = data.get("pagination", {}).get("next_cursor")
        url = f"https://api.attio.com/v2/meetings/{meeting_id}/call_recordings?cursor={next_cursor}" if next_cursor else None
    return recordings

def get_notion_user_id_by_email(email):
    if not email:
        return None
    url = "https://api.notion.com/v1/users"
    response = requests.get(url, headers=HEADERS)
    response.raise_for_status()
    for user in response.json().get("results", []):
        person = user.get("person")
        if person and person.get("email") == email:
            return user["id"]
    return None

def create_notion_item(database_id, properties):
    url = "https://api.notion.com/v1/pages"
    payload = {"parent": {"database_id": database_id}, "properties": properties}
    response = requests.post(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("[ERROR] Notion create:", response.text)
    response.raise_for_status()
    return response.json()

def update_notion_page(page_id, properties):
    url = f"https://api.notion.com/v1/pages/{page_id}"
    payload = {"properties": properties}
    response = requests.patch(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("[ERROR] Notion update:", response.text)
    response.raise_for_status()
    return response.json()

def find_notion_page_by_attio_id(database_id, attio_id):
    url = f"https://api.notion.com/v1/databases/{database_id}/query"
    payload = {"filter": {"property": "Attio ID", "rich_text": {"equals": attio_id}}}
    response = requests.post(url, headers=HEADERS, json=payload)
    response.raise_for_status()
    results = response.json().get("results", [])
    return results[0] if results else None

def get_attio_workspace_member_email(member_id):
    url = f"https://api.attio.com/v2/workspace_members/{member_id}"
    response = requests.get(url, headers=HEADERS_ATTIO)
    if response.status_code != 200:
        return None
    return response.json().get("data", {}).get("email_address")

def build_notion_properties(obj, notion_props, object_type):
    properties = {}
    mapping = FIELD_MAPPING.get(object_type, {})

    for slug, notion_name in mapping.items():
        if notion_name not in notion_props:
            continue
        value = obj.get(slug) or obj.get("values", {}).get(slug)
        if not value:
            continue
        prop_type = notion_props[notion_name]

        if prop_type == "title":
            properties[notion_name] = {"title": [{"text": {"content": str(value)[:2000]}}]}
        elif prop_type == "rich_text":
            properties[notion_name] = {"rich_text": [{"text": {"content": str(value)[:2000]}}]}
        elif prop_type == "select":
            if slug == "is_completed":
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
        elif prop_type == "date":
            properties[notion_name] = {"date": {"start": str(value)}}
        elif prop_type == "url" and str(value).startswith("http"):
            properties[notion_name] = {"url": str(value)}
        elif prop_type == "number":
            try:
                properties[notion_name] = {"number": float(value)}
            except:
                continue

    # --- Compute hash ---
    fields_to_track = FIELDS_TO_TRACK.get(object_type, [])
    if fields_to_track and "Attio Hash" in notion_props:
        obj_hash = compute_object_hash(obj, fields_to_track)
        properties["Attio Hash"] = {"rich_text": [{"text": {"content": obj_hash}}]}

    return properties

# =========================
# Core sync function
# =========================
def sync_object(object_type):
    objects = get_attio_objects(object_type)
    notion_props = get_notion_properties(DATABASES[object_type])

    for obj in objects:
        record_id = obj.get("id", {}).get("meeting_id") if object_type == "calls" else obj.get("id", {}).get("record_id") or str(obj.get("id"))
        if not record_id:
            print(f"[WARNING] Missing record_id: {obj}")
            continue

        print(f"\n[DEBUG] Syncing {object_type} record_id={record_id}")

        existing_page = find_notion_page_by_attio_id(DATABASES[object_type], record_id)
        properties = build_notion_properties(obj, notion_props, object_type)

        # --- Compute Attio Hash ---
        if object_type == "calls":
            print(f"[DEBUG] Fetching call recordings for meeting {record_id}")
            obj["call_recordings"] = get_call_recordings(record_id)
            print(f"[DEBUG] Call recordings attached to obj: {obj['call_recordings']}")
        fields_to_track = FIELDS_TO_TRACK.get(object_type, [])
        current_hash = compute_object_hash(obj, fields_to_track)
        print(f"[DEBUG] Computed Attio Hash: {current_hash}")

        existing_hash = None
        if existing_page and "Attio Hash" in existing_page["properties"]:
            rich_text = existing_page["properties"]["Attio Hash"].get("rich_text", [])
            if rich_text:
                existing_hash = rich_text[0].get("text", {}).get("content")
        print(f"[DEBUG] Existing Attio Hash: {existing_hash}")

        # Skip update if nothing changed
        if existing_hash == current_hash:
            print(f"[INFO] {object_type} {record_id} unchanged, skipping update.")
            continue

        # Add/update hash in properties
        properties["Attio Hash"] = {"rich_text": [{"text": {"content": current_hash}}]}

        # --- Special handling for calls ---
        if object_type == "calls":
            # Combine start/end
            start_dt = obj.get("start", {}).get("datetime")
            end_dt = obj.get("end", {}).get("datetime")
            if start_dt:
                properties["Call Date"] = {"date": {"start": start_dt}}
                if end_dt:
                    properties["Call Date"]["date"]["end"] = end_dt
            print(f"[DEBUG] Call Date set: {properties.get('Call Date')}")

            # Participants
            people = []
            for p in obj.get("participants", []):
                email = p.get("email_address")
                notion_id = get_notion_user_id_by_email(email)
                if notion_id:
                    people.append({"id": notion_id})
            if people:
                properties["Participants"] = {"people": people}
            print(f"[DEBUG] Participants set: {properties.get('Participants')}")

            # Call recordings
            recordings = get_call_recordings(record_id)
            print(f"[DEBUG] Raw call recordings: {recordings}")
            if recordings and "Call Recording Links" in notion_props:
                if notion_props["Call Recording Links"] == "url":
                    properties["Call Recording Links"] = {"url": recordings[0]}
                    print(f"[DEBUG] Call Recording Link set as URL: {recordings[0]}")

        # --- Create or update ---
        try:
            if existing_page:
                print(f"[DEBUG] Updating existing Notion page: {existing_page['id']}")
                update_notion_page(existing_page["id"], properties)
                print(f"[INFO] Updated {object_type} {record_id}")
            else:
                print(f"[DEBUG] Creating new Notion page for {record_id}")
                create_notion_item(DATABASES[object_type], properties)
                print(f"[INFO] Created {object_type} {record_id}")
        except Exception as e:
            print(f"[ERROR] Failed to sync {object_type} {record_id}: {e}")

# =========================
# Continuous loop
# =========================
def main_continuous():
    sleep_minutes = 15
    while True:
        print(f"\n=== Starting sync at {datetime.datetime.utcnow().isoformat()} ===")
        try:
            for obj_type in DATABASES.keys():
                if obj_type in []:
                    print(f"Skipping {obj_type}...")
                    continue
                print(f"Syncing {obj_type}...")
                sync_object(obj_type)
        except Exception as e:
            print(f"[ERROR] during sync: {e}")
        print(f"Sleeping for {sleep_minutes} minutes...\n")
        time.sleep(sleep_minutes * 60)

if __name__ == "__main__":
    main_continuous()
