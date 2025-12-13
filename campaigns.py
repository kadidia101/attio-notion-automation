import os
import requests
import datetime

# =========================
# Secrets
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]

DATABASES = {
    "campaigns": os.environ["NOTION_DB_CAMPAIGNS"]
}

# =========================
# Field mapping
# =========================
FIELD_MAPPING_CAMPAIGNS = {
    "name": "Campaign",
    "status": "Status",
    "start_date": "Start Date",
    "end_date": "End Date",
    "created_at": "Created At",
    "web_url": "Website"
}

# =========================
# Headers
# =========================
HEADERS_ATTIO = {
    "Authorization": f"Bearer {ATTIO_API_KEY}"
}

HEADERS_NOTION = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": "2022-06-28",
    "Content-Type": "application/json"
}

# =========================
# Attio helpers
# =========================
def get_attio_campaigns(limit=100):
    url = "https://api.attio.com/v2/objects/campaigns/records/query"
    payload = {"limit": limit, "offset": 0}
    all_records = []

    while True:
        r = requests.post(url, headers=HEADERS_ATTIO, json=payload)
        r.raise_for_status()
        data = r.json().get("data", [])
        all_records.extend(data)

        if len(data) < limit:
            break

        payload["offset"] += limit

    print(f"Fetched {len(all_records)} campaigns from Attio")
    return all_records

# =========================
# Notion helpers
# =========================
def get_notion_properties(database_id):
    url = f"https://api.notion.com/v1/databases/{database_id}"
    r = requests.get(url, headers=HEADERS_NOTION)
    r.raise_for_status()
    props = r.json()["properties"]
    return {k: v["type"] for k, v in props.items()}

# =========================
# Value extraction
# =========================
def extract_value(values, slug):
    entries = values.get(slug, [])
    if not entries:
        return None

    entry = entries[0]
    attr_type = entry.get("attribute_type")

    if attr_type == "text":
        return entry.get("value")

    if attr_type == "status":
        return entry.get("status", {}).get("title")

    if attr_type == "timestamp":
        return entry.get("value")

    return entry.get("value")

# =========================
# Property builder
# =========================
def build_notion_properties(campaign, notion_props):
    properties = {}
    missing = []

    values = campaign.get("values", {})

    for slug, notion_name in FIELD_MAPPING_CAMPAIGNS.items():
        value = None

        # top-level fields
        if slug in campaign:
            value = campaign.get(slug)

        # values-based fields
        if value is None:
            value = extract_value(values, slug)

        if value is None:
            missing.append(slug)
            continue

        if notion_name not in notion_props:
            missing.append(slug)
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

        elif prop_type == "date":
            properties[notion_name] = {"date": {"start": str(value)}}

        elif prop_type == "url":
            if str(value).startswith("http"):
                properties[notion_name] = {"url": str(value)}

    if missing:
        print(f"Missing properties in Notion for fields: {missing}")

    return properties

# =========================
# Create page
# =========================
def create_notion_page(properties):
    url = "https://api.notion.com/v1/pages"
    payload = {
        "parent": {"database_id": DATABASES["campaigns"]},
        "properties": properties
    }

    r = requests.post(url, headers=HEADERS_NOTION, json=payload)
    if r.status_code >= 400:
        print("ERROR FROM NOTION:")
        print(r.text)
    r.raise_for_status()

# =========================
# Sync
# =========================
def sync_campaigns():
    campaigns = get_attio_campaigns("campaigns")
    notion_props = get_notion_properties(DATABASES["campaigns"])

    print(f"Fetched {len(campaigns)} campaigns from Attio")

    for campaign in campaigns:
        print(f"\nProcessing campaign {campaign.get('id', 'unknown')}")
        
        # Print raw values for debugging
        print("\n--- Attio values breakdown ---")
        for v in campaign.get("values", []):
            if isinstance(v, dict):
                attr = v.get("attribute", {})
                print({
                    "slug": attr.get("slug"),
                    "type": v.get("attribute_type"),
                    "value": v.get("value"),
                    "status": v.get("status"),
                    "currency_value": v.get("currency_value"),
                })
            else:
                print(v)
        print("--- end values ---\n")

        # After you see the values, you can then map them:
        properties = build_notion_properties(campaign, notion_props, "campaigns")
        if properties:
            create_notion_item(DATABASES["campaigns"], properties)
        else:
            print(f"Skipping campaign {campaign.get('id', 'unknown')} — no matching properties")

# =========================
# Main
# =========================
def main():
    print("Syncing campaigns...")
    sync_campaigns()
    print(f"Done at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
