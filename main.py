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
    },
    "deals": {
        "name": "Deal",
        "stage": "Deal Stage",
        "value": "Deal Value",
        "created_at": "Created At",
        "web_url": "Website",
        "owner": "Deal Owner",   # Person
        "record_id": "Attio ID",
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
# Attio helpers
# =========================
def get_attio_objects(object_type, since_iso, limit=50):
    if object_type == "tasks":
        r = requests.get(
            "https://api.attio.com/v2/tasks",
            headers=HEADERS_ATTIO,
            params={"limit": limit, "created_after": since_iso},
        )
        r.raise_for_status()
        return r.json().get("data", [])

    url = f"https://api.attio.com/v2/objects/{object_type}/records/query"
    payload = {
        "limit": limit,
        "offset": 0,
        "sort": [{"attribute": "created_at", "direction": "desc"}],
        "filter": {
            "attribute": "created_at",
            "operator": "gte",
            "value": since_iso,
        },
    }

    records = []
    while True:
        r = requests.post(url, headers=HEADERS_ATTIO, json=payload)
        r.raise_for_status()
        data = r.json().get("data", [])
        records.extend(data)
        if len(data) < limit:
            break
        payload["offset"] += limit

    return records

def extract_attio_owner_email(obj):
    owner = obj.get("owner")
    if not owner or not isinstance(owner, dict):
        return None

    if owner.get("email"):
        return owner["email"].lower()

    actor = owner.get("actor")
    if isinstance(actor, dict):
        return actor.get("email")

    return None

# =========================
# Notion helpers
# =========================
def get_notion_properties(database_id):
    r = requests.get(
        f"https://api.notion.com/v1/databases/{database_id}",
        headers=HEADERS,
    )
    r.raise_for_status()
    return {k: v["type"] for k, v in r.json()["properties"].items()}

def get_recent_notion_pages(database_id, since_iso):
    pages = []
    payload = {
        "filter": {
            "property": "Created At",
            "date": {"on_or_after": since_iso},
        },
        "page_size": 100,
    }

    while True:
        r = requests.post(
            f"https://api.notion.com/v1/databases/{database_id}/query",
            headers=HEADERS,
            json=payload,
        )
        r.raise_for_status()
        data = r.json()
        pages.extend(data["results"])
        if not data.get("has_more"):
            break
        payload["start_cursor"] = data["next_cursor"]

    return pages

def build_attio_id_lookup(pages):
    lookup = {}
    for page in pages:
        prop = page["properties"].get("Attio ID")
        if prop and prop["type"] == "rich_text" and prop["rich_text"]:
            lookup[prop["rich_text"][0]["plain_text"]] = page["id"]
    return lookup

# =========================
# Property builders
# =========================
def extract_value(values, slug):
    entries = values.get(slug, [])
    if not entries:
        return None
    entry = entries[0]
    t = entry.get("attribute_type")

    if t in ("status", "select"):
        return entry.get("status", {}).get("title") or entry.get("option", {}).get("title")
    if t == "timestamp":
        return entry.get("value")
    if t == "currency":
        v = entry.get("currency_value")
        return v.get("amount") if isinstance(v, dict) else v
    return entry.get("value")

def build_notion_properties(obj, notion_props, object_type):
    properties = {}
    values = obj.get("values", {})
    mapping = FIELD_MAPPING[object_type]

    owner_email = None
    if object_type == "deals":
        owner_email = extract_attio_owner_email(obj)

    for slug, notion_name in mapping.items():

        # ---- Deal Owner (Person) ----
        if object_type == "deals" and notion_name == "Deal Owner":
            if owner_email:
                properties["Deal Owner"] = {
                    "people": [{"email": owner_email}]
                }
            continue

        value = obj.get(slug) or extract_value(values, slug)
        if value is None or notion_name not in notion_props:
            continue

        prop_type = notion_props[notion_name]

        if prop_type == "title":
            properties[notion_name] = {
                "title": [{"text": {"content": str(value)[:2000]}}]
            }
        elif prop_type == "rich_text":
            properties[notion_name] = {
                "rich_text": [{"text": {"content": str(value)[:2000]}}]
            }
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
        # =========================
        # GUARANTEE TITLE PROPERTY
        # =========================
        has_title = any(
            prop_type == "title" and prop_name in properties
            for prop_name, prop_type in notion_props.items()
        )
    
        if not has_title:
            # sensible fallback order
            fallback_title = (
                obj.get("content_plaintext")
                or obj.get("name")
                or obj.get("role")
                or f"{object_type.capitalize()} {obj.get('id', {}).get('record_id', '')}"
            )
    
            for prop_name, prop_type in notion_props.items():
                if prop_type == "title":
                    properties[prop_name] = {
                        "title": [
                            {
                                "text": {
                                    "content": str(fallback_title)[:2000]
                                }
                            }
                        ]
                    }
                    break

    return properties

def create_notion_item(database_id, properties):
    r = requests.post(
        "https://api.notion.com/v1/pages",
        headers=HEADERS,
        json={"parent": {"database_id": database_id}, "properties": properties},
    )

    if r.status_code >= 400:
        print("\n❌ NOTION CREATE ERROR")
        print(r.text)
        print("Payload:", properties, "\n")

    r.raise_for_status()


def update_notion_page(page_id, properties):
    r = requests.patch(
        f"https://api.notion.com/v1/pages/{page_id}",
        headers=HEADERS,
        json={"properties": properties},
    )
    r.raise_for_status()

# =========================
# Sync engine
# =========================
def sync_object(object_type):
    since_iso = (
        datetime.datetime.utcnow() - datetime.timedelta(minutes=20)
    ).isoformat()

    attio_objects = get_attio_objects(object_type, since_iso)
    notion_props = get_notion_properties(DATABASES[object_type])
    notion_pages = get_recent_notion_pages(DATABASES[object_type], since_iso)
    lookup = build_attio_id_lookup(notion_pages)

    for obj in attio_objects:
        id_obj = obj.get("id", {})
        record_id = (
            id_obj.get("task_id")
            if object_type == "tasks"
            else id_obj.get("record_id")
        )
        if not record_id:
            continue

        properties = build_notion_properties(obj, notion_props, object_type)
        if not properties:
            continue

        if record_id in lookup:
            update_notion_page(lookup[record_id], properties)
            print(f"Updated {object_type}: {record_id}")
        else:
            create_notion_item(DATABASES[object_type], properties)
            print(f"Created {object_type}: {record_id}")

# =========================
# Main loop
# =========================
def main():
    sleep_minutes = 15
    while True:
        print(f"\n=== Sync start {datetime.datetime.utcnow().isoformat()} ===")
        for obj_type in DATABASES:
            print(f"Syncing {obj_type}...")
            sync_object(obj_type)
        print("=== Sync complete ===")
        time.sleep(sleep_minutes * 60)

if __name__ == "__main__":
    main()
