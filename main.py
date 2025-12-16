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
        "assignees": "Assignees",
        "created_by_actor": "Created By",
        "created_at": "Created At",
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
    "emails": {
        "email_name": "Email Name",
        "web_url": "URLs",
        "record_id": "Attio ID",
        "created_by": "Created By"
    },
    "calls": {
        "title": "Call Title",                   # top-level title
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

def get_attio_objects(object_type, limit=50, updated_since=None):
    url = f"https://api.attio.com/v2/tasks?limit={limit}" if object_type == "tasks" else f"https://api.attio.com/v2/objects/{object_type}/records/query"
    
    payload = {"limit": limit, "offset": 0}
    if updated_since:
        payload["updated_after"] = updated_since

    all_records = []
    while True:
        response = requests.get(url, headers=HEADERS_ATTIO) if object_type == "tasks" else requests.post(url, headers=HEADERS_ATTIO, json=payload)
        response.raise_for_status()
        data = response.json().get("data", [])
        all_records.extend(data)
        if len(data) < limit:
            break
        if object_type != "tasks":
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

def build_person_relation(attio_person):
    """
    Build Notion people relation
    """
    if not attio_person or not isinstance(attio_person, dict):
        return []
    # Notion needs the ID of the person page. Here we assume person already exists in Notion DB
    # For simplicity, we use the name text as relation placeholder
    name = attio_person.get("name")
    if not name:
        return []
    return [{"name": name}]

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

        # Handle person linking for tasks/deals
        if slug in ["assignees", "deal_owner"]:
            if isinstance(value, list):
                value = [build_person_relation(v) for v in value]
            else:
                value = build_person_relation(value)
            if value:
                properties[notion_name] = {"people": value}
            continue

        # title
        if prop_type == "title":
            properties[notion_name] = {"title": [{"text": {"content": str(value)[:2000]}}]}
        # rich_text
        elif prop_type == "rich_text":
            properties[notion_name] = {"rich_text": [{"text": {"content": str(value)[:2000]}}]}
        # select
        elif prop_type == "select":
            # handle Attio status objects
            if isinstance(value, dict) and "status" in value:
                value = value["status"].get("title")
            # handle completed flag
            elif slug == "is_completed":
                value = "Completed" if value else "Not Completed"
            properties[notion_name] = {"select": {"name": str(value)}}
        # multi_select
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

        # number
        elif prop_type == "number":
            try:
                properties[notion_name] = {"number": float(value)}
            except:
                continue
        # date
        elif prop_type == "date":
            properties[notion_name] = {"date": {"start": str(value)}}
        # url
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

def update_notion_page(page_id, properties):
    url = f"https://api.notion.com/v1/pages/{page_id}"
    payload = {"properties": properties}
    response = requests.patch(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("ERROR UPDATING NOTION PAGE:")
        print(response.text)
    response.raise_for_status()
    return response.json()
    
def get_all_notion_pages(database_id):
    """Fetch all pages from a Notion database and return as a list."""
    all_pages = []
    url = f"https://api.notion.com/v1/databases/{database_id}/query"
    payload = {"page_size": 100}  # max 100 per request
    while True:
        response = requests.post(url, headers=HEADERS, json=payload)
        response.raise_for_status()
        data = response.json()
        all_pages.extend(data.get("results", []))
        cursor = data.get("next_cursor")
        if not cursor:
            break
        payload["start_cursor"] = cursor
    return all_pages

def sync_object(object_type, updated_since=None):
    start_time = time.time()
    print(f"\n--- Starting sync for {object_type} ---")

    # 1️⃣ Fetch Attio objects
    t0 = time.time()
    objects = get_attio_objects(object_type, updated_since=updated_since)
    t1 = time.time()
    print(f"Fetched {len(objects)} {object_type} from Attio in {t1-t0:.2f} sec")

    if not objects:
        print(f"No {object_type} to sync.")
        return

    # 2️⃣ Get Notion properties
    t2 = time.time()
    notion_props = get_notion_properties(DATABASES[object_type])
    t3 = time.time()
    print(f"Fetched Notion properties in {t3-t2:.2f} sec")

    # 3️⃣ Decide whether to fetch existing Notion pages
    first_run = updated_since is None
    attio_id_to_page = {}

    if not first_run:
        t4 = time.time()
        existing_pages = get_all_notion_pages(DATABASES[object_type])
        t5 = time.time()
        print(f"Fetched {len(existing_pages)} existing pages from Notion in {t5-t4:.2f} sec")

        for page in existing_pages:
            attio_id_prop = page["properties"].get("Attio ID", {}).get("rich_text", [])
            if attio_id_prop:
                attio_id = attio_id_prop[0]["text"]["content"]
                attio_id_to_page[attio_id] = page["id"]
    else:
        print("First run detected — skipping existing pages fetch to speed up sync.")

    # 4️⃣ Loop through Attio objects
    for i, obj in enumerate(objects, 1):
        t_obj_start = time.time()

        # Extract record_id
        id_obj = obj.get("id", {})
        record_id = id_obj.get("task_id") if object_type == "tasks" else id_obj.get("record_id")
        if not record_id:
            print(f"WARNING: {object_type} missing record ID: {obj}")
            continue

        # Build Notion properties
        t_prop_start = time.time()
        properties = build_notion_properties(obj, notion_props, object_type)
        t_prop_end = time.time()
        if not properties:
            continue

        # Check if page exists
        page_id = attio_id_to_page.get(record_id)
        t_api_start = time.time()
        if page_id:
            update_notion_page(page_id, properties)
            action = "Updated"
        else:
            create_notion_item(DATABASES[object_type], properties)
            action = "Created"
        t_api_end = time.time()

        t_obj_end = time.time()
        print(f"{i}/{len(objects)}: {action} {object_type} {record_id} "
              f"(properties build: {t_prop_end-t_prop_start:.2f}s, API call: {t_api_end-t_api_start:.2f}s, total: {t_obj_end-t_obj_start:.2f}s)")

    total_time = time.time() - start_time
    print(f"--- Finished sync for {object_type} in {total_time:.2f} sec ---\n")


# =========================
# Last sync storage
# =========================
#LAST_SYNC_FILE = "last_sync.json"

#def load_last_sync():
 #   if os.path.exists(LAST_SYNC_FILE):
  #      with open(LAST_SYNC_FILE) as f:
   #         return json.load(f)
   # return {}

#def save_last_sync(last_sync):
 #   with open(LAST_SYNC_FILE, "w") as f:
  #      json.dump(last_sync, f)
# =========================
# Continuous sync loop
# =========================
# =========================
# Continuous sync loop
# =========================
LAST_SYNC_FILE = "last_sync.json"
def main_continuous():
    sleep_minutes = 15  # adjust interval as needed

    while True:
        print(f"\n=== Starting sync at {datetime.datetime.utcnow().isoformat()} ===")
        # --- Load last sync safely ---
        last_sync = {}  # default empty dict
        if os.path.exists(LAST_SYNC_FILE):
            try:
                with open(LAST_SYNC_FILE, "r") as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        last_sync = data
                    else:
                        print("last_sync.json invalid, using empty dict")
            except Exception as e:
                print(f"Failed to load last_sync.json ({e}), using empty dict")

        # --- Sync each object type ---
        for obj_type in DATABASES.keys():
            updated_since = last_sync.get(obj_type)
            if updated_since:
                print(f"Syncing {obj_type} incrementally since {updated_since}")
                sync_object(obj_type, updated_since=updated_since)
            else:
                print(f"Syncing {obj_type} FULL (first run)")
                sync_object(obj_type)  # fetch all

            # Update last sync timestamp
            last_sync[obj_type] = datetime.datetime.utcnow().isoformat()

        # --- Save last_sync file after all object types ---
        with open(LAST_SYNC_FILE, "w") as f:
            json.dump(last_sync, f)

        print(f"=== Sync completed at {datetime.datetime.utcnow().isoformat()} ===")
        print(f"Sleeping for {sleep_minutes} minutes...\n")
        time.sleep(sleep_minutes * 60)

if __name__ == "__main__":
    main_continuous()
