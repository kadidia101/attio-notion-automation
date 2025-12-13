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
        "name": "Company",
        "categories": "Categories",  # select
        "linkedin": "LinkedIn",      # text
        "twitter": "Twitter",        # text
        "web_url": "Domains",        # url
        "description": "Description",# text
        "created_at": "Created At"   # date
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
def get_attio_companies(limit=100):
    url = "https://api.attio.com/v2/objects/companies/records/query"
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

    values = attio_obj.get("values", {})

    for key, prop_name in FIELD_MAPPING["companies"].items():
        val = values.get(key)
        if not val or prop_name not in notion_props:
            missing_fields.append(key)
            continue

        # Use the first value if it's a list
        if isinstance(val, list) and len(val) > 0:
            val = val[0].get("value") if isinstance(val[0], dict) else val[0]

        prop_type = notion_props[prop_name]

        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(val)}}]}
        elif prop_type == "rich_text":
            text_val = str(val)
            if len(text_val) > 2000:
                text_val = text_val[:2000]
            properties[prop_name] = {"rich_text": [{"text": {"content": text_val}}]}
        elif prop_type == "multi_select":
            options = [{"name": str(v)} for v in val] if isinstance(val, list) else [{"name": str(val)}]
            properties[prop_name] = {"multi_select": options}
        elif prop_type == "select":
            properties[prop_name] = {"select": {"name": str(val)}}
        elif prop_type == "date":
            properties[prop_name] = {"date": {"start": str(val)}}
        elif prop_type == "url":
            properties[prop_name] = {"url": str(val)}
        elif prop_type == "number":
            try:
                properties[prop_name] = {"number": float(val)}
            except:
                continue
        else:
            continue

    if missing_fields:
        print(f"Missing properties in Notion for fields: {missing_fields}")

    return properties

def create_or_update_notion_company(attio_id, properties):
    # Include Attio ID for tracking
    properties["Attio ID"] = {"rich_text": [{"text": {"content": attio_id}}]}

    database_id = DATABASES["companies"]

    # Check if page exists
    query_url = f"https://api.notion.com/v1/databases/{database_id}/query"
    query = {"filter": {"property": "Attio ID", "rich_text": {"equals": attio_id}}}
    response = requests.post(query_url, headers=HEADERS, json=query)
    response.raise_for_status()
    results = response.json().get("results", [])

    if results:
        # Update existing page
        page_id = results[0]["id"]
        update_url = f"https://api.notion.com/v1/pages/{page_id}"
        response = requests.patch(update_url, headers=HEADERS, json={"properties": properties})
        if response.status_code >= 400:
            print("ERROR UPDATING NOTION PAGE:", response.text)
        response.raise_for_status()
        return response.json()
    else:
        # Create new page
        create_url = "https://api.notion.com/v1/pages"
        payload = {"parent": {"database_id": database_id}, "properties": properties}
        response = requests.post(create_url, headers=HEADERS, json=payload)
        if response.status_code >= 400:
            print("ERROR CREATING NOTION PAGE:", response.text)
        response.raise_for_status()
        return response.json()

def sync_companies():
    print("Syncing companies...")
    notion_props = get_notion_properties(DATABASES["companies"])
    companies = get_attio_companies()

    for company in companies:
        properties = build_notion_properties(company, notion_props)
        attio_id = company.get("id") or company.get("record_id")
        if not properties:
            print(f"Skipping company {attio_id} — no matching properties in Notion")
            continue
        create_or_update_notion_company(attio_id, properties)

# =========================
# Main
# =========================
def main():
    sync_companies()
    print(f"Companies sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
