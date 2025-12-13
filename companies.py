import os
import requests
import datetime

# =========================
# Load secrets from environment
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]

# Notion Database ID for companies
DATABASES = {
    "companies": os.environ["NOTION_DB_COMPANIES"]
}

# =========================
# Field mapping: Attio field -> Notion property
# =========================
FIELD_MAPPING_COMPANIES = {
    "name": "Company",
    "categories": "Categories",   # select
    "linkedin": "LinkedIn",       # text
    "twitter": "Twitter",         # text
    "web_url": "Domains",         # url/text
    "description": "Description", # text
    "created_at": "Created At"    # date
}

FIELD_MAPPING = {
    "companies": FIELD_MAPPING_COMPANIES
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

def extract_values(attio_obj):
    """
    Flatten the 'values' field in Attio company objects into a simple dictionary.
    """
    result = {}
    if "values" in attio_obj:
        for attr_name, attr_list in attio_obj["values"].items():
            if not attr_list:
                continue
            # Take the first value for simplicity
            value_entry = attr_list[0]
            # Use 'value' if it exists, else skip
            if "value" in value_entry:
                result[attr_name] = value_entry["value"]
    return result

def build_notion_properties(attio_obj, notion_props, object_type):
    """
    Build Notion properties from an Attio object.

    attio_obj: dict from Attio API
    notion_props: dict of existing Notion properties {name: type}
    object_type: "companies", "deals", etc.
    """
    properties = {}
    missing_fields = []

    # Mapping Attio fields to Notion properties
    mapping = FIELD_MAPPING.get(object_type, {})

    # Skip unwanted top-level fields
    skip_fields = ["id", "assignees", "linked_records"]
    
    for key, value in attio_obj.items():
        if key in skip_fields or value is None:
            continue

        # Map field name
        prop_name = mapping.get(key, key)
        if prop_name not in notion_props:
            missing_fields.append(key)
            continue

        prop_type = notion_props[prop_name]

        # Handle basic types
        if prop_type == "title":
            properties[prop_name] = {"title": [{"text": {"content": str(value)}}]}
        elif prop_type == "rich_text":
            properties[prop_name] = {"rich_text": [{"text": {"content": str(value)}}]}
        elif prop_type == "number":
            try:
                properties[prop_name] = {"number": float(value)}
            except:
                continue
        elif prop_type == "date":
            properties[prop_name] = {"date": {"start": str(value)}}
        elif prop_type == "select":
            properties[prop_name] = {"select": {"name": str(value)}}
        elif prop_type == "multi_select":
            if isinstance(value, list):
                options = []
                for v in value:
                    if isinstance(v, dict):
                        options.append({"name": str(v.get("name", v.get("value", "Unknown")))})
                    else:
                        options.append({"name": str(v)})
                properties[prop_name] = {"multi_select": options}
            else:
                properties[prop_name] = {"multi_select": [{"name": str(value)}]}
        else:
            continue

    # Handle 'values' field separately for companies
    if object_type == "companies" and "values" in attio_obj:
        for field_key in ["categories", "linkedin", "twitter", "web_url", "description", "created_at"]:
            field_values = attio_obj["values"].get(field_key, [])
            if not field_values:
                continue

            prop_name = mapping.get(field_key, field_key)
            if prop_name not in notion_props:
                missing_fields.append(field_key)
                continue

            if field_key == "created_at":
                # Usually timestamp
                val = field_values[0].get("value") if isinstance(field_values[0], dict) else str(field_values[0])
                properties[prop_name] = {"date": {"start": str(val)}}
            else:
                # text or select fields
                vals = []
                for v in field_values:
                    if isinstance(v, dict):
                        if "name" in v:
                            vals.append(str(v["name"]))
                        elif "value" in v:
                            vals.append(str(v["value"]))
                    else:
                        vals.append(str(v))
                val_str = ", ".join(vals)
                prop_type = notion_props[prop_name]
                if prop_type in ["rich_text", "title"]:
                    properties[prop_name] = {"rich_text": [{"text": {"content": val_str}}]}
                elif prop_type == "multi_select":
                    options = [{"name": v} for v in vals]
                    properties[prop_name] = {"multi_select": options}

    if missing_fields:
        print(f"Missing properties in Notion for fields: {missing_fields}")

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

def sync_companies():
    companies = get_attio_objects("companies")
    notion_props = get_notion_properties(DATABASES["companies"])

    for company in companies:
        properties = build_notion_properties(company, notion_props, "companies")
        if properties:
            create_notion_item(DATABASES["companies"], properties)
        else:
            print(f"Skipping company {company.get('object_id', 'unknown')} — no matching properties in Notion")

# =========================
# Main
# =========================

def main():
    print("Syncing companies...")
    sync_companies()
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
