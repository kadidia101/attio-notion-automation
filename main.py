import os
import requests
import time
import datetime
import json
import random

from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

from queue import Queue
NOTION_WRITE_QUEUE = Queue()

NOTION_SEMAPHORE = threading.Semaphore(1) 

# =========================
# Load secrets from environment
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]

DATABASES = {
    "tasks": os.environ.get("NOTION_DB_TASKS"),
    "deals": os.environ.get("NOTION_DB_DEALS"),
    "campaigns": os.environ.get("NOTION_DB_CAMPAIGNS")
}

## Caches
NOTION_USER_CACHE = {}
ATTIO_MEMBER_CACHE = {}
NOTION_SCHEMA_CACHE = {}
NOTION_PAGE_MAP = {}   # { database_id: { attio_id: page_id } }

CACHE_LOCK = threading.Lock()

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

def get_attio_objects(object_type, limit=200):
    if object_type == "tasks":
        all_tasks = []
        offset = 0

        while True:
            url = f"https://api.attio.com/v2/tasks?limit={limit}&offset={offset}"
            resp = requests.get(url, headers=HEADERS_ATTIO, timeout=60)
            resp.raise_for_status()

            batch = resp.json().get("data", [])
            all_tasks.extend(batch)

            if len(batch) < limit:
                break

            offset += limit

        return all_tasks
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
    if database_id in NOTION_SCHEMA_CACHE:
        return NOTION_SCHEMA_CACHE[database_id]

    url = f"https://api.notion.com/v1/databases/{database_id}"
    response = requests.get(url, headers=HEADERS)
    response.raise_for_status()

    props = {k: v["type"] for k, v in response.json()["properties"].items()}
    NOTION_SCHEMA_CACHE[database_id] = props
    return props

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

def notion_request(method, url, headers=None, json=None):
    for attempt in range(5):
        with NOTION_SEMAPHORE:
            response = requests.request(
                method,
                url,
                headers=headers,
                json=json
            )

        if response.status_code != 429:
            response.raise_for_status()
            return response

        wait = (2 ** attempt) + random.random()
        print(f"[WARN] Notion 429 — retrying in {wait:.2f}s")
        time.sleep(wait)

    raise Exception("Notion rate limit exceeded after retries")

def load_existing_notion_pages(database_id, attio_id_prop="Record ID"):
    pages_by_attio_id = {}
    has_more = True
    cursor = None

    while has_more:
        payload = {"page_size": 100}
        if cursor:
            payload["start_cursor"] = cursor

        res = notion_request(
            "POST",
            f"https://api.notion.com/v1/databases/{database_id}/query",
            headers=NOTION_HEADERS,
            json=payload
        ).json()

        for page in res["results"]:
            props = page["properties"]
            if attio_id_prop in props and props[attio_id_prop]["rich_text"]:
                attio_id = props[attio_id_prop]["rich_text"][0]["text"]["content"]
                pages_by_attio_id[attio_id] = page

        has_more = res["has_more"]
        cursor = res.get("next_cursor")

    print(f"[DEBUG] Cached {len(pages_by_attio_id)} existing Notion pages")
    return pages_by_attio_id

def safe_update_page(page_id, properties):
    for attempt in range(5):
        try:
            with NOTION_SEMAPHORE:
                response = requests.patch(
                    f"https://api.notion.com/v1/pages/{page_id}",
                    headers=HEADERS,
                    json={"properties": properties},
                    timeout=120  # add timeout to avoid hanging
                )

            if response.status_code == 429:  # rate limit
                wait = (2 ** attempt) + random.random()
                print(f"[WARN] Notion 429 — retrying in {wait:.2f}s")
                time.sleep(wait)
                continue
            elif response.status_code >= 500:  # server error / 504
                wait = (2 ** attempt) + random.random()
                print(f"[WARN] Notion 5xx — retrying in {wait:.2f}s")
                time.sleep(wait)
                continue

            response.raise_for_status()
            return response.json()

        except requests.exceptions.RequestException as e:
            print(f"[WARN] Notion request failed: {e}")
            time.sleep((2 ** attempt) + random.random())

    raise Exception(f"Notion update failed for page {page_id} after retries")


def safe_create_page(database_id, properties):
    for attempt in range(5):
        try:
            with NOTION_SEMAPHORE:
                response = requests.post(
                    "https://api.notion.com/v1/pages",
                    headers=HEADERS,
                    json={"parent": {"database_id": database_id}, "properties": properties},
                    timeout=30
                )

            if response.status_code == 429:
                wait = (2 ** attempt) + random.random()
                print(f"[WARN] Notion 429 — retrying in {wait:.2f}s")
                time.sleep(wait)
                continue
            elif response.status_code >= 500:
                wait = (2 ** attempt) + random.random()
                print(f"[WARN] Notion 5xx — retrying in {wait:.2f}s")
                time.sleep(wait)
                continue

            response.raise_for_status()
            return response.json()

        except requests.exceptions.RequestException as e:
            print(f"[WARN] Notion create failed: {e}")
            time.sleep((2 ** attempt) + random.random())

    raise Exception(f"Notion create failed for database {database_id} after retries")

def safe_notion_request(method, url, headers=None, json=None, retries=5, backoff=2):
    for attempt in range(retries):
        try:
            with NOTION_SEMAPHORE:  # ensure only 1 concurrent Notion request if needed
                response = requests.request(method, url, headers=headers, json=json, timeout=60)
            
            if response.status_code == 429:  # rate limit
                wait = (2 ** attempt) + random.random()
                print(f"[WARN] Notion 429 — retrying in {wait:.2f}s")
                time.sleep(wait)
                continue
            
            response.raise_for_status()
            return response

        except requests.exceptions.ReadTimeout:
            wait = backoff * (attempt + 1)
            print(f"[WARN] Notion request timed out, retrying in {wait}s (attempt {attempt+1})")
            time.sleep(wait)
            continue
        except requests.exceptions.RequestException as e:
            print(f"[ERROR] Notion request failed: {e}")
            if attempt == retries - 1:
                raise e
            time.sleep(backoff * (attempt + 1))

def build_notion_properties(obj, notion_props, object_type):
    properties = {}
    values = obj.get("values", {})
    
    mapping = FIELD_MAPPING.get(object_type, {})

    for slug, notion_name in mapping.items():
        # --- Special case for tasks record_id ---
        if object_type == "tasks" and slug == "record_id":
            task_id = obj.get("id", {}).get("task_id")
            if task_id:
                properties[notion_name] = {"rich_text": [{"text": {"content": task_id}}]}
            continue
        print(f"\n[DEBUG] Processing field: slug='{slug}' → notion='{notion_name}'")
    
        # First, get the raw value from top-level or 'values'
        if "values" in obj and slug in obj["values"]:
            entries = obj["values"][slug]
            print(f"[DEBUG] Pulled from obj['values']: {entries}")
            if not isinstance(entries, list):
                entries = [entries]
            first_entry = entries[0] if entries else None
            value = None
    
            if first_entry:
                attr_type = first_entry.get("attribute_type")
                if attr_type == "actor-reference":
                    # People field
                    member_ids = extract_workspace_member_ids(obj, slug)
                    print(f"[DEBUG] Attio workspace_member_ids: {member_ids}")
                    people = []
                    for member_id in member_ids:
                        email = get_attio_workspace_member_email(member_id)
                        print(f"[DEBUG] Attio member {member_id} → email={email}")
                        notion_user_id = get_notion_user_id_by_email(email)
                        print(f"[DEBUG] Email {email} → Notion user id={notion_user_id}")
                        if notion_user_id:
                            people.append({"id": notion_user_id})
                    if people:
                        properties[notion_name] = {"people": people}
                    continue  # done with this slug
                elif attr_type == "text":
                    value = first_entry.get("value")
                elif attr_type == "timestamp":
                    value = first_entry.get("value")  # ISO 8601 string
                elif attr_type == "status" or attr_type == "select":
                    value = first_entry.get("status", {}).get("title") or first_entry.get("option", {}).get("title")
                elif attr_type == "multi-select":
                    options = first_entry.get("options", [])
                    value = [o.get("title") for o in options]
    
        elif slug in obj:
            value = obj[slug]
            print(f"[DEBUG] Pulled from top-level obj: {value}")
        else:
            value = None
            print(f"[DEBUG] Could not find value for slug '{slug}'")
    
        if value is None or notion_name not in notion_props:
            continue
            
        prop_type = notion_props[notion_name]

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
        # people
        elif prop_type == "people":
            print(f"[DEBUG] Resolving PEOPLE for slug='{slug}'")
        
            # Show raw data from Attio for debugging
            raw_data = obj.get(slug, obj.get("values", {}).get(slug, []))
            print(f"[DEBUG] Raw {slug} data: {raw_data}")
        
            # Extract workspace member IDs from top-level or values
            member_ids = extract_workspace_member_ids(obj, slug)
            print(f"[DEBUG] Attio workspace_member_ids: {member_ids}")
        
            people = []
            for member_id in member_ids:
                email = get_attio_workspace_member_email(member_id)
                print(f"[DEBUG] Attio member {member_id} → email={email}")
        
                notion_user_id = get_notion_user_id_by_email(email)
                print(f"[DEBUG] Email {email} → Notion user id={notion_user_id}")
        
                if notion_user_id:
                    people.append({"id": notion_user_id})
        
            print(f"[DEBUG] Final Notion people payload for slug='{slug}': {people}")
        
            # Only set the property if there are valid people
            if people:
                properties[notion_name] = {"people": people}
            else:
                print(f"[DEBUG] No valid Notion users found for slug='{slug}'")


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


def get_attio_workspace_member_email(workspace_member_id):
    if workspace_member_id in ATTIO_MEMBER_CACHE:
        return ATTIO_MEMBER_CACHE[workspace_member_id]

    url = f"https://api.attio.com/v2/workspace_members/{workspace_member_id}"
    response = requests.get(url, headers=HEADERS_ATTIO)

    if response.status_code != 200:
        ATTIO_MEMBER_CACHE[workspace_member_id] = None
        return None

    email = response.json().get("data", {}).get("email_address")
    ATTIO_MEMBER_CACHE[workspace_member_id] = email
    return email



def get_notion_user_id_by_email(email):
    if not email:
        return None

    if email in NOTION_USER_CACHE:
        return NOTION_USER_CACHE[email]

    url = "https://api.notion.com/v1/users"
    response = requests.get(url, headers=HEADERS)
    response.raise_for_status()

    for user in response.json().get("results", []):
        person = user.get("person")
        if person and person.get("email") == email:
            NOTION_USER_CACHE[email] = user["id"]
            return user["id"]

    NOTION_USER_CACHE[email] = None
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

def preload_notion_pages(database_id, id_property="Attio ID"):
    """
    Fetch all existing Notion pages for a database and store in NOTION_PAGE_MAP.
    Maps Attio ID → Notion page ID.
    """
    print(f"[INFO] Preloading Notion pages for database {database_id}")
    NOTION_PAGE_MAP[database_id] = {}

    cursor = None
    while True:
        payload = {"page_size": 100}
        if cursor:
            payload["start_cursor"] = cursor

        response = requests.post(
            f"https://api.notion.com/v1/databases/{database_id}/query",
            headers=HEADERS,
            json=payload
        )
        response.raise_for_status()
        data = response.json()

        for page in data["results"]:
            prop = page["properties"].get(id_property)
            if prop and prop.get("rich_text"):
                value = prop["rich_text"][0]["text"]["content"].strip()
                NOTION_PAGE_MAP[database_id][value] = page["id"]

        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    print(f"[INFO] Loaded {len(NOTION_PAGE_MAP[database_id])} existing pages")


def find_notion_page_by_attio_id(database_id, attio_id):
    if database_id not in NOTION_PAGE_MAP:
        preload_notion_pages(database_id, id_property="Attio ID")
    page_id = NOTION_PAGE_MAP[database_id].get(attio_id)
    if page_id:
        return {"id": page_id}
    return None


def process_single_record(obj, object_type, notion_props, database_id):
    id_obj = obj.get("id", {})
    record_id = (
        id_obj.get("task_id")
        if object_type == "tasks"
        else id_obj.get("record_id")
    )

    if not record_id:
        return

    properties = build_notion_properties(obj, notion_props, object_type)

    page_id = NOTION_PAGE_MAP[database_id].get(record_id)

    if page_id:
        update_notion_page(page_id, properties)
        print(f"Updated {object_type}: {record_id}")
    else:
        page = create_notion_item(database_id, properties)
        NOTION_PAGE_MAP[database_id][record_id] = page["id"]
        print(f"Created {object_type}: {record_id}")


# -------------------- Lock helpers --------------------
RECORD_LOCKS = {}
LOCKS_LOCK = threading.Lock()

def get_record_lock(record_id):
    with LOCKS_LOCK:
        if record_id not in RECORD_LOCKS:
            RECORD_LOCKS[record_id] = threading.Lock()
        return RECORD_LOCKS[record_id]

# -------------------- Single object processing --------------------

def notion_writer():
    while True:
        item = NOTION_WRITE_QUEUE.get()
        if item is None:
            break

        action = item["action"]

        try:
            if action == "update":
                update_notion_page(item["page_id"], item["properties"])
            elif action == "create":
                page = create_notion_item(item["database_id"], item["properties"])
                NOTION_PAGE_MAP[item["database_id"]][item["record_id"]] = page["id"]
        except Exception as e:
            print(f"[ERROR] Notion write failed: {e}")
        finally:
            time.sleep(0.4)  # ← critical
            NOTION_WRITE_QUEUE.task_done()

def process_single_object(obj, object_type, notion_props, database_id):
    id_obj = obj.get("id", {})
    record_id = (
        id_obj.get("task_id") if object_type == "tasks" else id_obj.get("record_id")
    )

    if not record_id:
        print(f"[WARN] {object_type} missing record ID")
        return

    # Build properties
    properties = build_notion_properties(obj, notion_props, object_type)

    # Check if page already exists in Notion
    existing_page = find_notion_page_by_attio_id(database_id, record_id)

    try:
        if existing_page:
            safe_notion_request(
                "PATCH",
                f"https://api.notion.com/v1/pages/{existing_page['id']}",
                headers=HEADERS,
                json={"properties": properties}
            )
            print(f"[UPDATED] {object_type}: {record_id}")
        else:
            resp = safe_notion_request(
                "POST",
                "https://api.notion.com/v1/pages",
                headers=HEADERS,
                json={
                    "parent": {"database_id": database_id},
                    "properties": properties
                }
            )
            page_id = resp.json()["id"]
            NOTION_PAGE_MAP[database_id][record_id] = page_id
            print(f"[CREATED] {object_type}: {record_id}")

    except Exception as e:
        print(f"[ERROR] {object_type} record failed: {record_id} → {e}")

def sync_object(object_type):
    start_time = time.time()
    print(f"[INFO] Starting sync for {object_type}")

    # Fetch Attio objects
    objects = get_attio_objects(object_type)
    database_id = DATABASES[object_type]
    notion_props = get_notion_properties(database_id)

    print(f"[INFO] {object_type}: fetched {len(objects)} objects")

    # Preload Notion pages for this database
    if database_id not in NOTION_PAGE_MAP:
        preload_notion_pages(database_id, id_property="Attio ID")

    # Parallel processing of individual records
    max_workers = min(5, len(objects)) or 1
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [
            executor.submit(process_single_object, obj, object_type, notion_props, database_id)
            for obj in objects
        ]
        for future in as_completed(futures):
            try:
                future.result()
            except Exception as e:
                print(f"[ERROR] {object_type} record failed during execution → {e}")

    elapsed = round(time.time() - start_time, 2)
    print(f"[DONE] {object_type} sync completed in {elapsed}s")

# =========================
# Meetings-specific functions
# =========================

def get_all_meetings():
    url = "https://api.attio.com/v2/meetings"
    response = requests.get(url, headers=HEADERS_ATTIO)
    response.raise_for_status()
    return response.json().get("data", [])

# =========================
# Parallel sync loop
# =========================

def sync_all_types():
    object_types = list(DATABASES.keys())

    # Use ThreadPoolExecutor to run multiple syncs in parallel
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(object_types)) as executor:
        futures = {}
        for obj_type in object_types:
            futures[executor.submit(sync_object, obj_type)] = obj_type

        for future in concurrent.futures.as_completed(futures):
            obj_type = futures[future]
            try:
                future.result()
                print(f"[DONE] {obj_type} sync completed")
            except Exception as e:
                print(f"[ERROR] {obj_type} sync failed: {e}")

def lambda_handler(event, context):
    print("[INFO] Lambda sync started")

    # Only syncing tasks + deals for now
    object_types = ["tasks", "deals"]

    # ThreadPoolExecutor to run multiple object types in parallel
    with ThreadPoolExecutor(max_workers=len(object_types)) as executor:
        futures = {executor.submit(sync_object, obj_type): obj_type for obj_type in object_types}

        for future in as_completed(futures):
            obj_type = futures[future]
            try:
                future.result()
                print(f"[DONE] {obj_type} sync completed")
            except Exception as e:
                print(f"[ERROR] {obj_type} sync failed: {e}")

    print("[INFO] Lambda sync completed")
    return {"statusCode": 200, "body": "Sync completed"}
