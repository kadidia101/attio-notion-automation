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
# Field mapping: Attio slug -> Notion property
# =========================
FIELD_MAPPING_CAMPAIGNS = {
    "name": "Campaign",        # Notion title
    "status": "Status",        # Notion select
    "start_date": "Start Date",# Notion date
    "end_date": "End Date",    # Notion date
    "created_at": "Created At",# Notion date
    "web_url": "Website"       # Notion URL or text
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
def extract_value(values_list, attr_slug):
    """Extracts the first usable value from the list of value dicts."""
    if not values_list:
        return None

    for entry in values_list:
        if not isinstance(entry, dict):
            continue
        if entry.get("attribute_type") == "text" and "value" in entry:
            return entry["value"]
        if entry.get("attribute_type") == "status" and "status" in entry:
            return entry["status"].get("title")
        if entry.get("attribute_type") == "timestamp" and "value" in entry:
            return entry["value"]
        if entry.get("attribute_type") == "url" and "value" in entry:
            return entry["value"]
    return None

# =========================
# Build Notion properties
# =========================
def build_notion_properties(campaign, notion_props):
    properties = {}
    missing = []

    values = campaign.get("values", {})

    for slug, notion_name in FIELD_MAPPING_CAMPAIGNS.items():
        value = None

        # Top-level fields
        if slug in campaign:
            value = campaign.get(slug)

        # Values-based fields
        if value is None and slug in values:
            value = extract_value(values.get(slug, []), slug)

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
            else:
                properties[notion_name] = {"rich_text": [{"text": {"content": str(value)[:2000]}}]}

    if missing:
        print(f"Missing properties in Notion for fields: {missing}")

    return properties

# =========================
# Create Notion page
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
# Sync campaigns
# =========================
def sync_campaigns():
    campaigns = get_attio_campaigns()
    notion_props = get_notion_properties(DATABASES["campaigns"])

    for c in campaigns:
        print(f"\nProcessing campaign {c.get('record_id', 'unknown')}")

        # Debug: print top-level keys
        print("Top-level keys:", list(c.keys()))

        # Debug: print values breakdown
        print("\n--- Attio values breakdown ---")
        for slug, entries in c.get("values", {}).items():
            print(f"{slug}: {entries}")
        print("--- end values ---\n")

        props = build_notion_properties(c, notion_props)
        if props:
            create_notion_page(props)
        else:
            print(f"Skipping campaign {c.get('record_id', 'unknown')} — no usable properties")

# =========================
# Main
# =========================
def main():
    print("Syncing campaigns...")
    sync_campaigns()
    print(f"Done at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
