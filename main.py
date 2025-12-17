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

def build_notion_properties(obj, notion_props, object_type):
    properties = {}

    for slug, notion_name, prop_type in notion_props:
        # Extract raw value safely
        if object_type == "deals" and "values" in obj:
            raw_list = obj["values"].get(slug, [])
        else:
            raw_list = obj.get(slug, [])

        print(f"[DEBUG] Processing field: slug='{slug}' → notion='{notion_name}'")
        print(f"[DEBUG] Raw extracted value for '{slug}': {raw_list}")

        # Skip if empty
        if not raw_list:
            continue

        # Helper to safely get first element from list
        def first_dict_value(lst, key="value"):
            if isinstance(lst, list) and lst:
                first = lst[0]
                if isinstance(first, dict):
                    return first.get(key)
                return str(first)
            return None

        if prop_type == "title":
            value = first_dict_value(raw_list)
            if value is not None:
                properties[notion_name] = {"title": [{"text": {"content": value}}]}

        elif prop_type == "select":
            value = None
            if isinstance(raw_list, list):
                first = raw_list[0]
                if isinstance(first, dict):
                    # status type (deals) or select type (tasks)
                    value = first.get("status", {}).get("title") or first.get("name") or first.get("value")
                else:
                    value = str(first)
            if value:
                properties[notion_name] = {"select": {"name": value}}

        elif prop_type == "multi_select":
            values = []
            if isinstance(raw_list, list):
                for item in raw_list:
                    if isinstance(item, dict):
                        name = item.get("name") or item.get("value") or item.get("status", {}).get("title")
                        if name:
                            values.append({"name": name})
                    else:
                        values.append({"name": str(item)})
            if values:
                properties[notion_name] = {"multi_select": values}

        elif prop_type == "date":
            value = first_dict_value(raw_list)
            if value:
                properties[notion_name] = {"date": {"start": value}}

        elif prop_type == "url":
            value = first_dict_value(raw_list)
            if value:
                properties[notion_name] = {"url": value}

        elif prop_type == "people":
            print(f"[DEBUG] Resolving PEOPLE for slug='{slug}'")
            member_ids = []

            # tasks-style: list of dicts with referenced_actor_id
            if isinstance(raw_list, list):
                for item in raw_list:
                    if isinstance(item, dict):
                        # actor-reference for deals
                        if item.get("referenced_actor_type") == "workspace-member":
                            member_ids.append(item.get("referenced_actor_id"))
                        # tasks may store differently
                        elif item.get("workspace_member_id"):
                            member_ids.append(item.get("workspace_member_id"))

            print(f"[DEBUG] Attio workspace_member_ids: {member_ids}")

            people = []
            for member_id in member_ids:
                email = get_attio_workspace_member_email(member_id)
                print(f"[DEBUG] Attio member {member_id} → email={email}")
                notion_user_id = get_notion_user_id_by_email(email)
                print(f"[DEBUG] Email {email} → Notion user id={notion_user_id}")
                if notion_user_id:
                    people.append({"id": notion_user_id})

            print(f"[DEBUG] Final Notion people payload: {people}")
            if people:
                properties[notion_name] = {"people": people}

        elif prop_type == "rich_text":
            value = first_dict_value(raw_list)
            if value:
                properties[notion_name] = {"rich_text": [{"text": {"content": value}}]}

        else:
            # fallback: just store string
            value = first_dict_value(raw_list)
            if value:
                properties[notion_name] = {"rich_text": [{"text": {"content": str(value)}}]}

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

def sync_object(object_type):
    objects = get_attio_objects(object_type)
    notion_props = get_notion_properties(DATABASES[object_type])

    print(f"[DEBUG] Notion properties for {object_type}: {notion_props}")

    for obj in objects:
        if object_type == "companies" and "categories" in obj:
            print("\n========== RAW ATTIO CATEGORIES ==========")
            print(obj["categories"])
            print("=========================================\n")

        # Extract correct record_id
        id_obj = obj.get("id", {})
        if object_type == "tasks":
            record_id = id_obj.get("task_id") if isinstance(id_obj, dict) else str(id_obj)
        else:
            record_id = id_obj.get("record_id") if isinstance(id_obj, dict) else str(id_obj)

        if not record_id:
            print(f"[WARNING] {object_type} missing record ID: {obj}")
            continue

        properties = {}

        # Safely iterate over notion_props
        for item in notion_props:
            if not isinstance(item, (list, tuple)) or len(item) != 3:
                print(f"[WARNING] Skipping malformed notion_prop: {item}")
                continue

            slug, notion_name, prop_type = item

            # Call your existing function to build this property
            try:
                prop_value = build_notion_property(obj, slug, notion_name, prop_type, object_type)
                if prop_value is not None:
                    properties.update(prop_value)
            except Exception as e:
                print(f"[ERROR] Failed processing property {slug} for {object_type} {record_id}: {e}")

        if not properties:
            print(f"[DEBUG] No properties extracted for {object_type} {record_id}, skipping.")
            continue

        existing_page = find_notion_page_by_attio_id(DATABASES[object_type], record_id)
        if existing_page:
            print(f"[DEBUG] Properties for {object_type} {record_id}: {properties}")
            update_notion_page(existing_page["id"], properties)
            print(f"[INFO] Updated {object_type}: {record_id}")
        else:
            create_notion_item(DATABASES[object_type], properties)
            print(f"[INFO] Created {object_type}: {record_id}")

# =========================
# Continuous sync loop
# =========================
ATTRIBUTE_OPTION_MAP = {
    "companies": get_attio_attribute_option_map("companies"),
    # add later if needed:
    # "deals": get_attio_attribute_option_map("deals"),
}

def main_continuous():
    sleep_minutes = 15  # adjust interval as needed
    while True:
        print(f"\n=== Starting sync at {datetime.datetime.utcnow().isoformat()} ===")
        try:
            #for obj_type in DATABASES.keys():
            #    print(f"Syncing {obj_type}...")
            #    sync_object(obj_type)
            #print(f"=== Sync completed at {datetime.datetime.utcnow().isoformat()} ===")
            for obj_type in DATABASES.keys():
                if obj_type in ["tasks"]:
                    print("Skipping tasks...")
                    continue
                print(f"Syncing {obj_type}...")
                sync_object(obj_type)
        except Exception as e:
            print(f"Error during sync: {e}")

        print(f"Sleeping for {sleep_minutes} minutes...\n")
        time.sleep(sleep_minutes * 60)

if __name__ == "__main__":
    main_continuous()
