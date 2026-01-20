"""
Legacy API configuration and endpoints.

API is "naked" - no authentication required.
"""

LEGACY_API_BASE_URL = "https://sport-objects.example/dbsync"

# Endpoints
ENDPOINTS = {
    'list': f"{LEGACY_API_BASE_URL}?list",
    'sport_object': f"{LEGACY_API_BASE_URL}?id={{id}}",
    'accommodation': f"{LEGACY_API_BASE_URL}?idhotel={{id}}"
}

# API characteristics
API_CONFIG = {
    'requires_auth': False,
    'api_key': None,
    'timeout': 30,
    'user_agent': 'SportObjectParser/1.0'
}
