import os
import requests
import datetime

# =========================
# Load secrets from environment
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]

DATABASES = {
    "deals": os.environ["NOTION_DB_DEALS"]
}

# =========================
# Field mapping: Attio field -> Notion property
# =========================
FIELD_MAPPING_DEALS = {
    "name": "Deal",              # title
    "created_at": "Created At",  # date
    "web_url": "Web URL",         # url
    "status": "Deal Stage",       # select
    "value": "Deal Value",        # number
    "attio_id": "Attio ID"        # text/rich_text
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
def get_attio_objects(object_type, limit=100):
    url = f"https://api.attio.com/v2/objects/deals/records/query"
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

def build_notion_properties(attio_obj, notion_props):
    properties = {}
    
    # Attio ID
    attio_id = attio_obj.get("id")
    if "Attio ID" in notion_props and attio_id:
        properties["Attio ID"] = {"rich_text": [{"text": {"content": str(attio_id)}}]}

    # Top-level name
    name = attio_obj.get("name")
    if "Deal" in notion_props and name:
        properties["Deal"] = {"title": [{"text": {"content": str(name)}}]}

    # Values
    vals = attio_obj.get("values", {})

    # Created At
    created_items = vals.get("created_at", [])
    if "Created At" in notion_props and created_items:
        created_val = created_items[0].get("value")
        if created_val:
            properties["Created At"] = {"date": {"start": str(created_val)}}

    # Web URL
    web_items = vals.get("web_url", [])
    if "Web URL" in notion_props and web_items:
        web_val = web_items[0].get("value")
        if web_val:
            properties["Web URL"] = {"url": str(web_val)}

    # Deal Stage (status)
    status_items = vals.get("status", [])
    if "Deal Stage" in notion_props and status_items:
        status_dict = status_items[0].get("status")
        if status_dict and "title" in status_dict:
            properties["Deal Stage"] = {"select": {"name": status_dict["title"]}}

    # Deal Value
    value_items = vals.get("value", [])
    if "Deal Value" in notion_props and value_items:
        value_val = value_items[0].get("value")
        try:
            properties["Deal Value"] = {"number": float(value_val)}
        except:
            pass

    return properties

def create_notion_item(database_id, properties):
    url = "https://api.notion.com/v1/pages"
    payload = {"parent": {"database_id": database_id}, "properties": properties}
    response = requests.post(url, headers=HEADERS, json=payload)
    if response.status_code >= 400:
        print("ERROR FROM NOTION:")
        print(response.text)
    response.raise_for_status()
    return response.json()

def sync_deals():
    deals = get_attio_objects("deals")
    notion_props = get_notion_properties(DATABASES["deals"])

    for deal in deals:
        properties = build_notion_properties(deal, notion_props)
        if properties:
            create_notion_item(DATABASES["deals"], properties)
        else:
            print(f"Skipping deal {deal.get('id')} — no matching properties in Notion")

# =========================
# Main
# =========================
def main():
    print("Syncing deals...")
    sync_deals()
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
