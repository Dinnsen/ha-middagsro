"""Constants for the REMA 1000 integration."""

from datetime import timedelta
from typing import Final

DOMAIN: Final = "middagsro"
# A webshop's saved login (Nemlig.com's cookie, BilkaToGo's token), kept in the
# config entry in the password's place.
CONF_SESSION: Final = "session"
# REMA 1000's login session (site and cookies), kept so a restart needs no login.
CONF_REMA_SESSION: Final = "rema_session"
# The login helper's address (a Docker container on Home Assistant Container), if given.
CONF_LOGIN_HELPER: Final = "login_helper"

LIST_SCAN_INTERVAL: Final = timedelta(minutes=2)
OFFERS_SCAN_INTERVAL: Final = timedelta(hours=3)
RECEIPTS_SCAN_INTERVAL: Final = timedelta(hours=6)

STORAGE_VERSION: Final = 1

ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"
ATTR_QUERY: Final = "query"
ATTR_LIMIT: Final = "limit"
ATTR_ITEMS: Final = "items"
ATTR_PRODUCT_ID: Final = "product_id"
ATTR_NAME: Final = "name"
ATTR_AMOUNT: Final = "amount"
ATTR_CATALOG: Final = "catalog"
ATTR_SINCE: Final = "since"

SERVICE_SEARCH_PRODUCTS: Final = "search_products"
SERVICE_ADD_ITEMS: Final = "add_items"
SERVICE_GET_OFFERS: Final = "get_offers"
SERVICE_GENERATE_MEAL_PLAN: Final = "generate_meal_plan"
SERVICE_SEND_MEAL_PLAN: Final = "send_meal_plan"
SERVICE_REGISTER_PURCHASE: Final = "register_purchase"
SERVICE_ADD_TO_PANTRY: Final = "add_to_pantry"
SERVICE_GET_RECEIPTS: Final = "get_receipts"

# The recipe sites the family can choose (sites.py has their details).
SITE_IDS: Final = ("valdemarsro", "madensverden", "louisesmadblog", "dkkogebogen", "arla")
