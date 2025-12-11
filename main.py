import os
import requests
import datetime

# =========================
# Load secrets from environment
# =========================
ATTIO_API_KEY = os.environ["ATTIO_API_KEY"]
NOTION_TOKEN = os.environ["NOTION_TOKEN"]

# Notion Database IDs for each object
DATABASES = {
    "tasks": os.environ["NOTION_DB_TASKS"],
    "people": os.environ["NOTION_DB_PEOPLE"],
    "companies": os.environ["NOTION_DB_COMPANIES"],
    "deals": os.environ["NOTION_DB_DEALS"],
    "campaigns": os.environ["NOTION_DB_CAMPAIGNS"]
}

# =========================
# Headers
# =========================
HEADERS_NOTION = {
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

def get_attio_objects(object_type):
    url = f"https://api.attio.com/v1/{object_type}"
    response = requests.get(url, headers=HEADERS_ATTIO)
    response.raise_for_status()
    return response.json()["data"]

def create_notion_item(database_id, properties):
    payload = {
        "parent": {"database_id": database_id},
        "properties": properties
    }
    response = requests.post("https://api.notion.com/v1/pages", headers=HEADERS_NOTION, json=payload)
    response.raise_for_status()
    return response.json()

# =========================
# Mapping and syncing functions
# =========================

def sync_tasks():
    tasks = get_attio_objects("tasks")
    for task in tasks:
        properties = {
            "Name": {"title": [{"text": {"content": task.get("name", "")}}]},
            "Status": {"select": {"name": task.get("status", "Not Started")}},
            "Due Date": {"date": {"start": task.get("due_date")}},
            "Notes": {"rich_text": [{"text": {"content": task.get("notes", "")}}]}
        }
        create_notion_item(DATABASES["tasks"], properties)

def sync_people():
    people = get_attio_objects("people")
    for person in people:
        properties = {
            "Name": {"title": [{"text": {"content": person.get("name", "")}}]},
            "Email": {"rich_text": [{"text": {"content": person.get("email", "")}}]},
            "Company": {"rich_text": [{"text": {"content": person.get("company", "")}}]},
            "Tags": {"multi_select": [{"name": tag} for tag in person.get("tags", [])]}
        }
        create_notion_item(DATABASES["people"], properties)

def sync_companies():
    companies = get_attio_objects("companies")
    for company in companies:
        properties = {
            "Name": {"title": [{"text": {"content": company.get("name", "")}}]},
            "Industry": {"rich_text": [{"text": {"content": company.get("industry", "")}}]},
            "Website": {"rich_text": [{"text": {"content": company.get("website", "")}}]}
        }
        create_notion_item(DATABASES["companies"], properties)

def sync_deals():
    deals = get_attio_objects("deals")
    for deal in deals:
        properties = {
            "Name": {"title": [{"text": {"content": deal.get("name", "")}}]},
            "Amount": {"rich_text": [{"text": {"content": str(deal.get("amount", ""))}}]},
            "Stage": {"select": {"name": deal.get("stage", "Unknown")}},
            "Company": {"rich_text": [{"text": {"content": deal.get("company", "")}}]}
        }
        create_notion_item(DATABASES["deals"], properties)

def sync_campaigns():
    campaigns = get_attio_objects("campaigns")
    for campaign in campaigns:
        properties = {
            "Name": {"title": [{"text": {"content": campaign.get("name", "")}}]},
            "Start Date": {"date": {"start": campaign.get("start_date")}},
            "End Date": {"date": {"start": campaign.get("end_date")}},
            "Budget": {"rich_text": [{"text": {"content": str(campaign.get("budget", ""))}}]}
        }
        create_notion_item(DATABASES["campaigns"], properties)

# =========================
# Main sync function
# =========================

def main():
    sync_tasks()
    sync_people()
    sync_companies()
    sync_deals()
    sync_campaigns()
    print(f"Sync completed at {datetime.datetime.utcnow().isoformat()}")

if __name__ == "__main__":
    main()
