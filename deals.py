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
    missing_fields = []

    # Attio ID
    attio_id = attio_obj.get("id")
    if "Attio ID" in notion_props:
        properties["Attio ID"] = {"rich_text": [{"text": {"content": str(attio_id)}}]}

    # Top-level fields
    name = attio_obj.get("name")
    if "Deal" in notion_props and name:
        properties["Deal"] = {"title": [{"text": {"content": str(name)}}]}

    # Extract values
    vals = attio_obj.get("values", {})

    # Created At
    if "created_at" in vals and vals["created_at"]:
        created_val = vals["created_at"][0].get("value")
        if "Created At" in notion_props:
            properties["Created At"] = {"date": {"start": str(created_val)}}

    # Web URL
    if "web_url" in vals and vals["web_url"]:
        web_val = vals["web_url"][0].get("value")
        if "Web URL" in notion_props:
            properties["Web URL"] = {"url": str(web_val)}

    # Deal Stage (status)
    if "status" in vals and vals["status"]:
        status_title = vals["status"][0]["status"]["title"]
        if "Deal Stage" in notion_props:
            properties["Deal Stage"] = {"select": {"name": status_title}}

    # Deal Value
    if "value" in vals and vals["value"]:
        value_num = vals["value"][0].get("value")
        if "Deal Value" in notion_props:
            try:
                properties["Deal Value"] = {"number": float(value_num)}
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
