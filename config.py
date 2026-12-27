import os

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
UPI_ID = os.environ.get("UPI_ID", "jaadustore@upi")
SHOP_NAME = os.environ.get("SHOP_NAME", "Jaadu Store")
SUPPORT_USERNAME = os.environ.get("SUPPORT_USERNAME", "@jaaduios")
ADMIN_IDS = {int(x) for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
PORT = int(os.environ.get("PORT", "8080"))
DB_PATH = os.environ.get("DB_PATH", "store.db")
