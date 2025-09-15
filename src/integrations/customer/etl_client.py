from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import requests

from .legacy_api_config import LEGACY_API_BASE_URL, API_CONFIG

logger = logging.getLogger(__name__)


class CustomerETLClient:
    """Client for fetching data from customer's legacy API (naked API, no auth)."""
    
    def __init__(self, timeout: int = 30):
        self.base_url = LEGACY_API_BASE_URL
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': API_CONFIG['user_agent']
        })
    
    def get_object_list(self) -> List[Dict[str, Any]]:
        """Fetch full list of objects from legacy API."""
        url = f"{self.base_url}?list"
        
        try:
            response = self.session.get(url, timeout=self.timeout)
            response.raise_for_status()
            return response.json()
        except requests.RequestException as e:
            logger.error(f"Failed to fetch object list: {e}")
            raise
    
    def get_sport_object_by_id(self, object_id: int) -> Dict[str, Any]:
        """Fetch single sport object by ID."""
        url = f"{self.base_url}?id={object_id}"
        
        try:
            response = self.session.get(url, timeout=self.timeout)
            response.raise_for_status()
            return response.json()
        except requests.RequestException as e:
            logger.error(f"Failed to fetch sport object {object_id}: {e}")
            raise
    
    def get_accommodation_by_id(self, accommodation_id: int) -> Dict[str, Any]:
        """Fetch single accommodation by ID."""
        url = f"{self.base_url}?idhotel={accommodation_id}"
        
        try:
            response = self.session.get(url, timeout=self.timeout)
            response.raise_for_status()
            return response.json()
        except requests.RequestException as e:
            logger.error(f"Failed to fetch accommodation {accommodation_id}: {e}")
            raise
    
    def test_connection(self) -> bool:
        """Test if we can connect to the legacy API."""
        try:
            # Try to fetch the object list to test connectivity
            response = self.get_object_list()
            return isinstance(response, list) and len(response) > 0
        except Exception as e:
            logger.error(f"Connection test failed: {e}")
            return False
