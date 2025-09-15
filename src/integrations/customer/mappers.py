from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from django.utils.text import slugify
from django.core.validators import URLValidator
from django.core.exceptions import ValidationError

from core.models import Object, LegacyObject, Address, Sport, ObjectSport, SportTotal, Contact, InfraDetail, LodgingLink


class LegacyDataMapper:
    """Maps legacy API data to our normalized schema."""
    
    def __init__(self):
        self.url_validator = URLValidator()
        self.phone_regex = re.compile(r'^[+()0-9\s\-]{7,20}$')
    
    def map_sport_object(self, legacy_data: Dict[str, Any]) -> Dict[str, Any]:
        """Map legacy sport object to our Object model fields."""
        legacy_id = legacy_data.get('id')
        name = legacy_data.get('name', '').strip()
        
        # Create slug from name if not provided
        slug = legacy_data.get('alias') or slugify(name)
        
        # Extract coordinates from Google Maps URL if present
        lat, lng = self._extract_coordinates(legacy_data.get('google_maps_url', ''))
        
        # Normalize sports list
        sports = self._normalize_sports(legacy_data.get('sports', []))
        
        # Extract contacts
        contacts = self._extract_contacts(legacy_data)
        
        # Extract infrastructure details
        infra_details = self._extract_infra_details(legacy_data)
        
        # Extract lodging links
        lodging_links = self._extract_lodging_links(legacy_data)
        
        return {
            'legacy_id': legacy_id,
            'name': name,
            'slug': slug,
            'is_published': legacy_data.get('published', True),
            'description_html': legacy_data.get('description_html'),
            'description_text': self._strip_html(legacy_data.get('description_html', '')),
            'website_url': self._validate_url(legacy_data.get('website')),
            'geo_url': self._validate_url(legacy_data.get('google_maps_url')),
            'lat': lat,
            'lng': lng,
            'notes': legacy_data.get('notes'),
            'sports': sports,
            'contacts': contacts,
            'infra_details': infra_details,
            'lodging_links': lodging_links,
            'raw_json': legacy_data
        }
    
    def map_accommodation(self, legacy_data: Dict[str, Any]) -> Dict[str, Any]:
        """Map legacy accommodation to our Accommodation model fields."""
        legacy_id = legacy_data.get('id')
        name = legacy_data.get('name', '').strip()
        
        return {
            'legacy_id': legacy_id,
            'name': name,
            'country': legacy_data.get('country', ''),
            'city': legacy_data.get('city', ''),
            'website': self._validate_url(legacy_data.get('website')),
            'phone': self._validate_phone(legacy_data.get('phone')),
            'email': self._validate_email(legacy_data.get('email')),
            'raw_json': legacy_data
        }
    
    def _extract_coordinates(self, google_maps_url: str) -> tuple[Optional[float], Optional[float]]:
        """Extract lat/lng from Google Maps URL."""
        if not google_maps_url:
            return None, None
        
        # Try to extract coordinates from various Google Maps URL formats
        patterns = [
            r'@(-?\d+\.\d+),(-?\d+\.\d+)',
            r'!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)',
            r'll=(-?\d+\.\d+),(-?\d+\.\d+)'
        ]
        
        for pattern in patterns:
            match = re.search(pattern, google_maps_url)
            if match:
                try:
                    lat = float(match.group(1))
                    lng = float(match.group(2))
                    # Validate coordinate ranges
                    if -90 <= lat <= 90 and -180 <= lng <= 180:
                        return lat, lng
                except (ValueError, IndexError):
                    continue
        
        return None, None
    
    def _normalize_sports(self, sports_data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Normalize sports data from legacy format."""
        normalized = []
        
        for sport_info in sports_data:
            if isinstance(sport_info, dict):
                name = sport_info.get('name', '').strip()
                category = sport_info.get('category', 'non_olympic')
            else:
                name = str(sport_info).strip()
                category = 'non_olympic'
            
            if name:
                # Extract federation from parentheses
                federation = None
                if '(' in name and ')' in name:
                    match = re.search(r'\(([^)]+)\)', name)
                    if match:
                        federation = match.group(1)
                        name = name.replace(f'({federation})', '').strip()
                
                normalized.append({
                    'name': name,
                    'federation': federation,
                    'category': category
                })
        
        return normalized
    
    def _extract_contacts(self, legacy_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract contact information from legacy data."""
        contacts = []
        
        # Direct contact fields
        if legacy_data.get('contact_name'):
            contacts.append({
                'name': legacy_data['contact_name'],
                'title': legacy_data.get('contact_title'),
                'phone': self._validate_phone(legacy_data.get('contact_phone')),
                'email': self._validate_email(legacy_data.get('contact_email')),
                'active': True
            })
        
        # MIGX contacts array
        migx_contacts = legacy_data.get('contacts', [])
        if isinstance(migx_contacts, list):
            for contact in migx_contacts:
                if isinstance(contact, dict) and contact.get('name'):
                    contacts.append({
                        'name': contact['name'],
                        'title': contact.get('title'),
                        'phone': self._validate_phone(contact.get('phone')),
                        'email': self._validate_email(contact.get('email')),
                        'note': contact.get('note'),
                        'active': contact.get('active', True)
                    })
        
        return contacts
    
    def _extract_infra_details(self, legacy_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract infrastructure details from legacy data."""
        details = []
        
        infra_text = legacy_data.get('sports_infrastructure', '')
        if infra_text:
            # Split by common delimiters and clean up
            items = re.split(r'[,\n\r]+', infra_text)
            for item in items:
                item = item.strip()
                if item:
                    details.append({
                        'key': 'infrastructure',
                        'value': item
                    })
        
        return details
    
    def _extract_lodging_links(self, legacy_data: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract lodging links from legacy data."""
        links = []
        
        # MIGX lodging links
        lodging_links = legacy_data.get('lodging_links', [])
        if isinstance(lodging_links, list):
            for link in lodging_links:
                if isinstance(link, dict):
                    links.append({
                        'source': link.get('source', 'activeplanet'),
                        'external_id': link.get('external_id'),
                        'url': self._validate_url(link.get('url'))
                    })
        
        return links
    
    def _strip_html(self, html: str) -> str:
        """Strip HTML tags from text."""
        if not html:
            return ''
        
        # Simple HTML tag removal
        return re.sub(r'<[^>]+>', '', html).strip()
    
    def _validate_url(self, url: str) -> Optional[str]:
        """Validate and return URL if valid."""
        if not url:
            return None
        
        try:
            self.url_validator(url)
            return url
        except ValidationError:
            return None
    
    def _validate_phone(self, phone: str) -> Optional[str]:
        """Validate and return phone if valid."""
        if not phone:
            return None
        
        phone = phone.strip()
        if self.phone_regex.match(phone):
            return phone
        
        return None
    
    def _validate_email(self, email: str) -> Optional[str]:
        """Validate and return email if valid."""
        if not email:
            return None
        
        email = email.strip()
        try:
            from django.core.validators import validate_email
            validate_email(email)
            return email
        except ValidationError:
            return None
