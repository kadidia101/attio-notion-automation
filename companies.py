import os
import requests
import datetime

# =========================
# Load secrets from environment
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]

DATABASES = {
    "companies": os.environ["NOTION_DB_COMPANIES"]
}

# =========================
# Field mapping: Attio field -> Notion property
# =========================
FIELD_MAPPING = {
    "companies": {
        "attio_id": "Attio ID",        # text
        "name": "Company",             # title
        "categories": "Categories",    # multi_select
        "linkedin": "LinkedIn",        # text
        "twitter": "Twitter",          # text
        "web_url": "Domains",          # url/text
        "description": "Description",  # rich_text, max 2000 chars
        "created_at": "Created At"     # date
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

def get_attio_objects(object_type, limit=100):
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

def build_notion_properties(company, notion_props):
    properties = {}
    mapping = FIELD_MAPPING["companies"]

    for key, prop_name in mapping.items():
        value = company.get(key) or None
        if value is None:
            continue

        prop_type = notion_props.get(prop_name)

        if not prop_type:
            print(f"Missing property in Notion: {prop_name}")
            continue

        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(value)}}]}
        elif prop_type == "rich_text":
            text_val = str(value)
            if len(text_val) > 2000:
                text_val = text_val[:2000]
            properties[prop_name] = {"rich_text": [{"text": {"content": text_val}}]}
        elif prop_type == "multi_select":
            if isinstance(value, list):
                options = [{"name": str(v)} for v in value]
            else:
                options = [{"name": str(value)}]
            properties[prop_name] = {"multi_select": options}
        elif prop_type == "select":
            properties[prop_name] = {"select": {"name": str(value)}}
        elif prop_type == "date":
            properties[prop_name] = {"date": {"start": str(value)}}
        elif prop_type == "number":
            try:
                properties[prop_name] = {"number": float(value)}
            except:
                continue
        else:
            # text, url, etc
            properties[prop_name] = {"rich_text": [{"text": {"content": str(value)}}]}

    return properties

def create_or_update_notion_company(attio_id, properties):
    # Query if company already exists
    query_payload = {
        "filter": {
            "property": "Attio ID",
            "rich_text": {
                "equals": str(attio_id)
            }
        }
    }

    response = requests.post(
        f"https://api.notion.com/v1/databases/{DATABASES['companies']}/query",
        headers=HEADERS,
        json=query_payload
    )
    response.raise_for_status()
    results = response.json().get("results", [])

    if results:
        # Update the first page
        page_id = results[0]["id"]
        url = f"https://api.notion.com/v1/pages/{page_id}"
        response = requests.patch(url, headers=HEADERS, json={"properties": properties})
        response.raise_for_status()
        print(f"Updated company {attio_id}")
    else:
        # Create new page
        url = "https://api.notion.com/v1/pages"
        payload = {"parent": {"database_id": DATABASES["companies"]}, "properties": properties}
        response = requests.post(url, headers=HEADERS, json=payload)
        response.raise_for_status()
        print(f"Created company {attio_id}")

# =========================
# Sync function
# =========================

def sync_companies():
    companies = get_attio_objects("companies")
    notion_props = get_notion_properties(DATABASES["companies"])

    for company in companies:
        attio_id = company.get("attio_id")
        if not attio_id:
            continue
        properties = build_notion_properties(company, notion_props)
        create_or_update_notion_company(attio_id, properties)

# =========================
# Main
# =========================

def main():
    print("Syncing companies...")
    sync_companies()
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
