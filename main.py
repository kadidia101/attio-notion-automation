import os
import requests
import time
import datetime
import hashlib
import json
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
        "title": "Call Title",        # obj["title"]
        "status": "Status",           # obj["status"]
        "record_id": "Attio ID",      # obj["id"]["meeting_id"]
        "web_url": "Call Recording Links",  # obj["web_url"]
        "participants": "Participants",     # obj["participants"] → emails
        "start": "Start",             # obj["start"]["datetime"]
        "end": "End"                  # obj["end"]["datetime"]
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
# Define fields to track per object type
FIELDS_TO_TRACK = {
    "tasks": ["content_plaintext", "is_completed", "deadline_at", "assignees", "linked_records", "record_id", "created_by_actor", "created_at", "record_id"],
    "deals": ["name", "stage", "value", "created_at", "web_url", "owner", "segment", "record_id"],
    "emails": ["email_name", "web_url", "record_id", "created_by"],
    "calls": ["title", "web_url", "record_id", "status", "created_at"]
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
    """Fetch Attio objects for tasks/deals/emails/campaigns"""
    if object_type == "tasks":
        url = f"https://api.attio.com/v2/tasks?limit={limit}"
        response = requests.get(url, headers=HEADERS_ATTIO)
        response.raise_for_status()
        return response.json().get("data", [])
    elif object_type in ["deals", "emails", "campaigns"]:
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
    else:
        raise ValueError(f"Use `get_call_recordings()` for calls, not {object_type}")

def get_meetings(limit=50):
    """Fetch all meetings from Attio"""
    url = f"https://api.attio.com/v2/meetings?limit={limit}"
    response = requests.get(url, headers=HEADERS_ATTIO)
    response.raise_for_status()
    return response.json().get("data", [])

def get_call_recordings(meeting_id):
    """Fetch all call recordings for a specific meeting"""
    url = f"https://api.attio.com/v2/meetings/{meeting_id}/call_recordings"
    response = requests.get(url, headers=HEADERS_ATTIO)
    response.raise_for_status()
    return response.json().get("data", [])

def get_notion_properties(database_id):
    url = f"https://api.notion.com/v1/databases/{database_id}"
    response = requests.get(url, headers=HEADERS)
    response.raise_for_status()
    data = response.json()
    return {k: v["type"] for k, v in data["properties"].items()}
    
def get_attio_attribute_option_map(object_type):
    """
    Returns:
    {
      "categories": {
        "option_id_1": "B2B",
        "option_id_2": "B2C"
      }
    }
    """
    url = f"https://api.attio.com/v2/objects/{object_type}/attributes"
    response = requests.get(url, headers=HEADERS_ATTIO)
    response.raise_for_status()

    option_map = {}

    for attr in response.json().get("data", []):
        slug = attr.get("slug")
        options = attr.get("options", [])

        if slug and options:
            option_map[slug] = {
                opt["id"]: opt["title"]
                for opt in options
                if "id" in opt and "title" in opt
            }

    return option_map
    
def extract_value(values, slug):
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

def build_notion_properties(meeting_obj, notion_props, object_type="calls"):
    """
    Build Notion properties from a meeting object.
    Handles title, web_url, status, record_id, participants, start/end dates.
    """
    properties = {}
    
    mapping = FIELD_MAPPING.get(object_type, {})

    for slug, notion_name in mapping.items():
        value = None

        # Extract the correct field from the meeting object
        if slug == "title":
            value = meeting_obj.get("title")
        elif slug == "status":
            value = meeting_obj.get("status")
        elif slug == "record_id":
            value = meeting_obj.get("id", {}).get("meeting_id")
        elif slug == "web_url":
            value = meeting_obj.get("web_url")
        elif slug == "participants":
            value = meeting_obj.get("participants", [])
        elif slug == "start":
            value = meeting_obj.get("start", {}).get("datetime")
        elif slug == "end":
            value = meeting_obj.get("end", {}).get("datetime")

        print(f"[DEBUG] slug='{slug}' → notion_name='{notion_name}', value={value}")

        if value is None or notion_name not in notion_props:
            continue

        prop_type = notion_props[notion_name]

        # --- Mapping to Notion property types ---
        if prop_type == "title":
            properties[notion_name] = {"title": [{"text": {"content": str(value)[:2000]}}]}
        elif prop_type == "rich_text":
            properties[notion_name] = {"rich_text": [{"text": {"content": str(value)[:2000]}}]}
        elif prop_type == "multi_select" or prop_type == "url":
            # For web_url and participants
            if slug == "web_url":
                links = [value] if isinstance(value, str) else value
                rich_text_entries = [{"text": {"content": link}} for link in links if link]
                if rich_text_entries:
                    properties[notion_name] = {"rich_text": rich_text_entries}
            elif slug == "participants":
                people = []
                for p in value:
                    email = p.get("email_address")
                    notion_user_id = get_notion_user_id_by_email(email)
                    if notion_user_id:
                        people.append({"id": notion_user_id})
                if people:
                    properties[notion_name] = {"people": people}
        elif prop_type == "date":
            if slug == "start" and "End" in mapping.values():
                # Handle start/end as separate date properties
                properties[notion_name] = {"date": {"start": str(value)}}
            elif slug == "end":
                properties[notion_name] = {"date": {"end": str(value)}}
        elif prop_type == "select":
            properties[notion_name] = {"select": {"name": str(value)}}
        elif prop_type == "number":
            try:
                properties[notion_name] = {"number": float(value)}
            except:
                continue

    return properties


def sync_meetings():
    """
    Sync all meetings and their calls to Notion.
    """
    meetings = get_meetings()
    notion_props = get_notion_properties(DATABASES["calls"])

    for meeting in meetings:
        meeting_id = meeting.get("id", {}).get("meeting_id")
        if not meeting_id:
            continue

        # Fetch call recordings for this meeting
        try:
            calls_data = get_call_recordings(meeting_id)
        except Exception as e:
            print(f"[ERROR] Could not fetch calls for meeting {meeting_id}: {e}")
            calls_data = []

        # Attach call links and status to the meeting object for Notion mapping
        if calls_data:
            call_links = [c.get("web_url") for c in calls_data if c.get("web_url")]
            statuses = [c.get("status") for c in calls_data if c.get("status")]
            meeting["web_url"] = call_links if call_links else None
            meeting["status"] = statuses[0] if statuses else None
        else:
            meeting["web_url"] = None
            meeting["status"] = None

        properties = build_notion_properties(meeting, notion_props, "calls")
        properties["Attio Hash"] = {"rich_text": [{"text": {"content": compute_object_hash(meeting, FIELDS_TO_TRACK.get("calls", []))}}]}

        # Check if page exists
        existing_page = find_notion_page_by_attio_id(DATABASES["calls"], meeting_id)

        if existing_page:
            update_notion_page(existing_page["id"], properties)
            print(f"Updated meeting: {meeting_id}")
        else:
            create_notion_item(DATABASES["calls"], properties)
            print(f"Created meeting: {meeting_id}")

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
    payload = {
        "filter": {
            "property": "Attio ID",
            "rich_text": {
                "equals": attio_id
            }
        }
    }
    response = requests.post(url, headers=HEADERS, json=payload)
    response.raise_for_status()
    results = response.json().get("results", [])
    return results[0] if results else None

def get_attio_workspace_member_email(workspace_member_id):
    url = f"https://api.attio.com/v2/workspace_members/{workspace_member_id}"
    response = requests.get(url, headers=HEADERS_ATTIO)
    if response.status_code != 200:
        print(f"[ERROR] Could not fetch workspace member {workspace_member_id}: {response.text}")
        return None
    data = response.json().get("data", {})
    return data.get("email_address")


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
    
def extract_workspace_member_ids(obj, slug):
    ids = []

    # Check top-level fields (like assignees for tasks)
    if slug in obj:
        members = obj.get(slug, [])
        if isinstance(members, dict):  # single object
            members = [members]
        for actor in members:
            if actor.get("referenced_actor_type") == "workspace-member":
                ids.append(actor.get("referenced_actor_id"))

    # Check values (for deals owner, tasks assignees can be here too)
    values = obj.get("values", {})
    entries = values.get(slug, [])
    for entry in entries:
        if entry.get("attribute_type") == "actor-reference" and entry.get("referenced_actor_type") == "workspace-member":
            ids.append(entry.get("referenced_actor_id"))

    print(f"[DEBUG] Extracted workspace_member_ids for {slug}: {ids}")
    return ids

def resolve_attio_people(obj, slug):
    """
    Resolve an Attio workspace-member slug into Notion people property
    """
    ids = extract_workspace_member_ids(obj, slug)
    people = []

    for member_id in ids:
        email = get_attio_workspace_member_email(member_id)
        print(f"[DEBUG] Attio member {member_id} → email={email}")

        notion_user_id = get_notion_user_id_by_email(email)
        print(f"[DEBUG] Email {email} → Notion user id={notion_user_id}")

        if notion_user_id:
            people.append({"id": notion_user_id})
        else:
            print(f"[DEBUG] No Notion user found for {email}")

    print(f"[DEBUG] Final Notion people payload for slug='{slug}': {people}")
    return people


def update_notion_page(page_id, properties):
    url = f"https://api.notion.com/v1/pages/{page_id}"
    payload = {"properties": properties}
    response = requests.patch(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("ERROR UPDATING NOTION PAGE:")
        print(response.text)
    response.raise_for_status()
    return response.json()

def compute_object_hash(obj, fields_to_track):
    relevant_data = {k: obj.get(k) for k in fields_to_track}
    serialized = json.dumps(relevant_data, sort_keys=True)
    return hashlib.md5(serialized.encode()).hexdigest()
    

def sync_object(object_type):
    objects = get_attio_objects(object_type)
    notion_props = get_notion_properties(DATABASES[object_type])

    for obj in objects:
        # Extract record_id
        id_obj = obj.get("id", {})
        if object_type == "tasks":
            record_id = id_obj.get("task_id") if isinstance(id_obj, dict) else str(id_obj)
        elif object_type == "calls":
            record_id = id_obj.get("meeting_id") if isinstance(id_obj, dict) else str(id_obj)
        else:
            record_id = id_obj.get("record_id") if isinstance(id_obj, dict) else str(id_obj)

        if not record_id:
            print(f"WARNING: {object_type} missing record ID: {obj}")
            continue

        # --- Compute hash using global FIELDS_TO_TRACK ---
        fields_to_track = FIELDS_TO_TRACK.get(object_type, [])
        current_hash = compute_object_hash(obj, fields_to_track)

        # --- Check existing page ---
        existing_page = find_notion_page_by_attio_id(DATABASES[object_type], record_id)

        # Get last stored hash safely
        last_hash = None
        if existing_page:
            last_hash_prop = existing_page.get("properties", {}).get("Attio Hash", {})
            last_hash_text = last_hash_prop.get("rich_text", [])
            if last_hash_text:
                last_hash = last_hash_text[0]["text"]["content"]

        # Skip update if nothing changed
        if last_hash == current_hash:
            print(f"SKIP {object_type} {record_id}: no changes since last sync")
            continue

        # Build properties normally
        properties = build_notion_properties(obj, notion_props, object_type)
        properties["Attio Hash"] = {"rich_text": [{"text": {"content": current_hash}}]}

        # Update or create
        if existing_page:
            update_notion_page(existing_page["id"], properties)
            print(f"Updated {object_type}: {record_id}")
        else:
            create_notion_item(DATABASES[object_type], properties)
            print(f"Created {object_type}: {record_id}")

    last_sync_time = datetime.datetime.utcnow().isoformat() + "Z"

    update_notion_page(
        page_id = "2c494200236a802e9c0ed08ca06a8994",  # <- paste the page ID you copied here
        properties={
            "Date": {"date": {"start": last_sync_time}},
            "Summary": {"rich_text": [{"text": {"content": f"{len(objects)} items synced"}}]}
        }
    )
    print(f"[DEBUG] Updated last sync timestamp on page: {last_sync_time}")



# =========================
# Continuous sync loop
# =========================
def main_continuous():
    sleep_minutes = 15  # adjust interval as needed
    SKIP_OBJECTS = ["tasks", "deals", "campaigns", "emails"]  # objects to skip in the main loop

    while True:
        print(f"\n=== Starting sync at {datetime.datetime.utcnow().isoformat()} ===")
        try:
            # Sync all object types except skipped ones and calls
            for obj_type in DATABASES.keys():
                if obj_type in SKIP_OBJECTS:
                    print(f"Skipping {obj_type}...")
                    continue
                if obj_type == "calls":
                    continue
                print(f"Syncing {obj_type}...")
                sync_object(obj_type)

            # Sync calls separately
            print("Syncing calls...")
            sync_meetings()

            print(f"=== Sync completed at {datetime.datetime.utcnow().isoformat()} ===")
        except Exception as e:
            print(f"Error during sync: {e}")

        print(f"Sleeping for {sleep_minutes} minutes...\n")
        time.sleep(sleep_minutes * 60)


if __name__ == "__main__":
    main_continuous()
