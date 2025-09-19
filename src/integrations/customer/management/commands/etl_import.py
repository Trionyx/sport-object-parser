from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Dict, List, Optional

from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import transaction, IntegrityError
from django.apps import apps
from django.utils.text import slugify

from core.models import Object, LegacyObject, Address, ObjectSport, SportTotal, Contact, InfraDetail, LodgingLink
from integrations.customer.etl_client import CustomerETLClient
from integrations.customer.mappers import LegacyDataMapper

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Run one-off ETL import from customer legacy API'
    
    def add_arguments(self, parser):
        parser.add_argument(
            '--batch-size',
            type=int,
            default=50,
            help='Number of records to process per batch'
        )
        parser.add_argument(
            '--delay',
            type=float,
            default=0.5,
            help='Delay between requests in seconds (default: 0.5)'
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Run without saving to database'
        )
        parser.add_argument(
            '--save-id-list',
            action='store_true',
            help='Save the ID list to a file for reference'
        )
        parser.add_argument(
            '--id-list-file',
            type=str,
            default='legacy_object_ids.json',
            help='File to save/load ID list'
        )
        parser.add_argument(
            '--max-objects',
            type=int,
            help='Maximum number of objects to process (for testing)'
        )
        parser.add_argument(
            '--offset',
            type=int,
            default=0,
            help='Number of objects to skip from the beginning (default: 0)'
        )
        parser.add_argument(
            '--only-ids',
            type=str,
            help='Process only these legacy IDs (comma/space/semicolon-separated)'
        )
        parser.add_argument(
            '--only-ids-file',
            type=str,
            help='Process only IDs from file (JSON array or newline-separated list)'
        )
        parser.add_argument(
            '--save-failed-ids',
            type=str,
            help='Path to save failed legacy IDs as JSON array for re-runs'
        )
    
    def handle(self, *args, **options):
        batch_size = options['batch_size']
        delay = options['delay']
        dry_run = options['dry_run']
        save_id_list = options['save_id_list']
        id_list_file = options['id_list_file']
        max_objects = options['max_objects']
        offset = options['offset']
        only_ids_arg = options.get('only_ids')
        only_ids_file = options.get('only_ids_file')
        save_failed_ids_path = options.get('save_failed_ids')
        
        if dry_run:
            self.stdout.write(self.style.WARNING('DRY RUN MODE - No data will be saved'))
        
        # Initialize clients
        client = CustomerETLClient()
        mapper = LegacyDataMapper()
        
        # Test connection
        if not client.test_connection():
            raise CommandError('Failed to connect to legacy API')
        
        self.stdout.write(self.style.SUCCESS('Connected to legacy API successfully'))
        
        try:
            # Get object ID list (overrides first)
            override_ids = self._collect_override_ids(only_ids_arg, only_ids_file)
            if override_ids:
                object_ids = override_ids
                self.stdout.write(f'Using explicit ID list with {len(object_ids)} items')
            else:
                object_ids = self._get_object_ids(client, id_list_file, save_id_list, max_objects, offset)
            
            if not object_ids:
                raise CommandError('No object IDs found')
            
            self.stdout.write(f'Found {len(object_ids)} objects to process (offset: {offset})')
            
            # Process objects
            stats = self._import_objects(client, mapper, object_ids, batch_size, delay, dry_run)
            
            self._print_summary(stats)

            # Optionally persist failed IDs for convenient re-run
            failed_ids = stats.get('failed_ids') or []
            if save_failed_ids_path and failed_ids:
                try:
                    with open(save_failed_ids_path, 'w') as f:
                        json.dump(failed_ids, f, indent=2)
                    self.stdout.write(f"Saved {len(failed_ids)} failed IDs to {save_failed_ids_path}")
                except Exception as e:
                    self.stdout.write(self.style.WARNING(f"Failed to save failed IDs: {e}"))
            
        except Exception as e:
            logger.error(f"ETL failed: {e}")
            raise CommandError(f"ETL failed: {e}")
    
    def _get_object_ids(self, client: CustomerETLClient, id_list_file: str, 
                       save_id_list: bool, max_objects: Optional[int], offset: int = 0) -> List[int]:
        """Get list of object IDs from legacy API."""
        # Try to load from file first
        if os.path.exists(id_list_file):
            try:
                with open(id_list_file, 'r') as f:
                    cached_ids = json.load(f)
                    self.stdout.write(f'Loaded {len(cached_ids)} IDs from {id_list_file}')
                    
                    # Apply offset
                    if offset > 0:
                        if offset >= len(cached_ids):
                            self.stdout.write(f'Offset {offset} is greater than available IDs ({len(cached_ids)})')
                            return []
                        cached_ids = cached_ids[offset:]
                        self.stdout.write(f'Applied offset {offset}, {len(cached_ids)} IDs remaining')
                    
                    # Apply max_objects limit
                    if max_objects:
                        cached_ids = cached_ids[:max_objects]
                    
                    return cached_ids
            except Exception as e:
                self.stdout.write(f'Failed to load cached IDs: {e}')
        
        # Fetch from API
        self.stdout.write('Fetching object ID list from legacy API...')
        try:
            object_ids = client.get_object_list()
            if not isinstance(object_ids, list):
                raise CommandError('Invalid response format from legacy API')
            
            # Apply offset
            if offset > 0:
                if offset >= len(object_ids):
                    self.stdout.write(f'Offset {offset} is greater than available IDs ({len(object_ids)})')
                    return []
                object_ids = object_ids[offset:]
                self.stdout.write(f'Applied offset {offset}, {len(object_ids)} IDs remaining')
            
            # Apply max_objects limit
            if max_objects:
                object_ids = object_ids[:max_objects]
            
            # Save to file if requested
            if save_id_list:
                with open(id_list_file, 'w') as f:
                    json.dump(object_ids, f, indent=2)
                self.stdout.write(f'Saved {len(object_ids)} IDs to {id_list_file}')
            
            return object_ids
            
        except Exception as e:
            raise CommandError(f'Failed to fetch object IDs: {e}')
    
    def _import_objects(self, client: CustomerETLClient, mapper: LegacyDataMapper,
                       object_ids: List[int], batch_size: int, delay: float, 
                       dry_run: bool) -> Dict[str, Any]:
        """Import objects from legacy API."""
        self.stdout.write('Starting objects import...')
        
        stats = {
            'processed': 0,
            'created': 0,
            'errors': 0,
            'skipped_existing': 0,
            'accommodations': 0,
            'accommodations_skipped_empty': 0,
            'failed_ids': [],
        }
        
        # Process in batches
        for i in range(0, len(object_ids), batch_size):
            batch_ids = object_ids[i:i + batch_size]
            self.stdout.write(f'Processing batch {i//batch_size + 1}: objects {i+1}-{min(i+batch_size, len(object_ids))}')
            
            for obj_id in batch_ids:
                try:
                    stats['processed'] += 1
                    self.stdout.write(f"Processing object {obj_id}...")
                    
                    # Add delay between requests
                    if delay > 0:
                        time.sleep(delay)
                    
                    # Fetch object data
                    obj_data = client.get_sport_object_by_id(obj_id)
                    
                    if not dry_run:
                        created, accommodations_created, accommodations_skipped_empty = self._create_sport_object(obj_data, mapper, client, delay)
                        if created:
                            stats['created'] += 1
                        else:
                            stats['skipped_existing'] += 1
                        stats['accommodations'] += accommodations_created
                        stats['accommodations_skipped_empty'] += accommodations_skipped_empty
                        if accommodations_created > 0:
                            self.stdout.write(f"  Created {accommodations_created} accommodations for object {obj_id}")
                    else:
                        # Dry run - just validate data structure
                        if obj_data.get('pagetitle'):
                            stats['created'] += 1
                        
                except Exception as e:
                    stats['errors'] += 1
                    try:
                        stats['failed_ids'].append(obj_id)
                    except Exception:
                        pass
                    logger.error(f"Error processing object {obj_id}: {e}")
                    self.stdout.write(
                        self.style.ERROR(f"Error processing object {obj_id}: {e}")
                    )
        
        return stats
    
    
    def _create_sport_object(self, obj_data: Dict[str, Any], mapper: LegacyDataMapper, 
                           client: CustomerETLClient, delay: float) -> tuple[bool, int, int]:
        """Create sport object and related records, including linked accommodations."""
        legacy_id = obj_data.get('id')
        
        # Check if already exists
        existing_object = Object.objects.filter(legacy_id=legacy_id).first()
        if existing_object:
            self.stdout.write(f"SKIPPED: Object {legacy_id} already exists, checking sports and accommodations...")
            # Still try to create sports and accommodations for existing objects
            self._create_sports_from_legacy(existing_object, obj_data)
            accommodations_created, accommodations_skipped_empty = self._create_lodging_links_and_accommodations(
                existing_object, obj_data, client, delay
            )
            return False, accommodations_created, accommodations_skipped_empty
        
        accommodations_created = 0
        
        with transaction.atomic():
            # Create main object - map directly from legacy data
            slug_value = self._generate_unique_slug(
                name=obj_data.get('pagetitle', ''),
                alias=obj_data.get('alias'),
                city=obj_data.get('City', ''),
                legacy_id=legacy_id,
            )

            obj = Object.objects.create(
                legacy_id=legacy_id,
                name=obj_data.get('pagetitle', ''),
                slug=slug_value,
                is_published=obj_data.get('published', True),
                description_html=obj_data.get('content'),
                description_text=self._strip_html(obj_data.get('content', '')),
                website_url=self._validate_url(obj_data.get('website')),
                geo_url=self._validate_url(obj_data.get('google_maps_url')),
                lat=self._extract_lat(obj_data),
                lng=self._extract_lng(obj_data),
                notes=obj_data.get('notes')
            )
            
            # Create legacy object record
            LegacyObject.objects.create(
                legacy_id=legacy_id,
                legacy_uri=obj_data.get('uri'),
                raw=obj_data,
                processing_step=1
            )
            
            # Create address
            Address.objects.create(
                object=obj,
                country=obj_data.get('Country', ''),
                city=obj_data.get('City', ''),
                line1=obj_data.get('Full address', ''),
                is_incomplete=not bool(obj_data.get('Full address'))
            )
            
            # Create sports from Olympic/Non-Olympic/Paralympic fields
            self._create_sports_from_legacy(obj, obj_data)
            
            # Create contacts from MIGX data
            self._create_contacts_from_legacy(obj, obj_data)
            
            # Create infrastructure details
            self._create_infra_details_from_legacy(obj, obj_data)
            
            # Create lodging links and fetch accommodations
            accommodations_created, accommodations_skipped_empty = self._create_lodging_links_and_accommodations(
                obj, obj_data, client, delay
            )
        
        self.stdout.write(f"SUCCESS: Created object {legacy_id} - {obj.name}")
        return True, accommodations_created, accommodations_skipped_empty
    
    def _create_sports_from_legacy(self, obj: Object, obj_data: Dict[str, Any]):
        """Create sports from legacy Olympic/Non-Olympic/Paralympic fields."""
        sport_categories = [
            ('Olympic sports', 'olympic'),
            ('Non-Olympic sports', 'non_olympic'),
            ('Paralympic sports', 'paralympic')
        ]
        
        for field_name, category in sport_categories:
            sports_text = obj_data.get(field_name, '')
            if sports_text:
                sports_list = [s.strip() for s in sports_text.split(',') if s.strip()]
                
                for sport_name in sports_list:
                    try:
                        # Extract federation from parentheses
                        federation = None
                        if '(' in sport_name and ')' in sport_name:
                            match = re.search(r'\(([^)]+)\)', sport_name)
                            if match:
                                federation = match.group(1)
                                sport_name = sport_name.replace(f'({federation})', '').strip()
                        
                        self.stdout.write(f"  Creating sport: '{sport_name}' (category: {category})")

                        # Resolve model dynamically and use manager (no shadowing now)
                        SportModel = apps.get_model('core', 'Sport')
                        try:
                            sport_obj, sport_created = SportModel.objects.get_or_create(
                                name=sport_name,
                                defaults={'federation': federation}
                            )
                        except IntegrityError:
                            # Unique race; fetch existing deterministically
                            try:
                                sport_obj = SportModel.objects.get(name=sport_name)
                                sport_created = False
                            except SportModel.MultipleObjectsReturned:
                                sport_obj = SportModel.objects.filter(name=sport_name).order_by('id').first()
                                sport_created = False
                        
                        if sport_created:
                            self.stdout.write(f"    Created new sport: {sport_name}")
                        else:
                            self.stdout.write(f"    Using existing sport: {sport_name}")
                        
                        # Create object-sport relationship using the through model
                        obj_sport, obj_sport_created = ObjectSport.objects.get_or_create(
                            object=obj,
                            sport=sport_obj,
                            category=category
                        )
                        
                        if obj_sport_created:
                            self.stdout.write(f"    Created object-sport relationship")
                        else:
                            self.stdout.write(f"    Object-sport relationship already exists")
                            
                    except Exception as e:
                        self.stdout.write(f"    ERROR creating sport '{sport_name}': {e}")
                        logger.error(f"Error creating sport '{sport_name}' for object {obj.legacy_id}: {e}")
                        # Continue with other sports
                        continue
    
    def _create_contacts_from_legacy(self, obj: Object, obj_data: Dict[str, Any]):
        """Create contacts from MIGX Contact managers field."""
        import json
        
        contacts_json = obj_data.get('Contact managers', '')
        if contacts_json:
            try:
                contacts_data = json.loads(contacts_json)
                if isinstance(contacts_data, list):
                    for contact_data in contacts_data:
                        if isinstance(contact_data, dict) and contact_data.get('fio'):
                            Contact.objects.create(
                                object=obj,
                                name=contact_data['fio'],
                                title=contact_data.get('jobtitle'),
                                phone=self._validate_phone(contact_data.get('tel')),
                                email=self._validate_email(contact_data.get('email')),
                                note=contact_data.get('comment'),
                                active=contact_data.get('active', '1') == '1'
                            )
            except (json.JSONDecodeError, KeyError) as e:
                logger.warning(f"Failed to parse contacts for object {obj.legacy_id}: {e}")
    
    def _create_infra_details_from_legacy(self, obj: Object, obj_data: Dict[str, Any]):
        """Create infrastructure details from Sports infrastructure field."""
        infra_text = obj_data.get('Sports infrastructure', '')
        if infra_text:
            # Simple HTML stripping and splitting
            import re
            clean_text = re.sub(r'<[^>]+>', '', infra_text).strip()
            if clean_text:
                InfraDetail.objects.create(
                    object=obj,
                    key='infrastructure',
                    value=clean_text
                )
    
    def _create_lodging_links_and_accommodations(self, obj: Object, obj_data: Dict[str, Any],
                                               client: CustomerETLClient, delay: float) -> tuple[int, int]:
        """Create lodging links and fetch linked accommodations.
        Returns (accommodations_created, accommodations_skipped_empty)
        """
        accommodations_created = 0
        accommodations_skipped_empty = 0
        lodging_urls = obj_data.get('Lodging objects', [])
        
        if isinstance(lodging_urls, list):
            for url in lodging_urls:
                if isinstance(url, str) and 'idhotel=' in url:
                    # Extract hotel ID from URL
                    import re
                    match = re.search(r'idhotel=(\d+)', url)
                    if match:
                        hotel_id = int(match.group(1))
                        
                        # Check if lodging link already exists
                        lodging_link, created = LodgingLink.objects.get_or_create(
                            object=obj,
                            external_id=str(hotel_id),
                            defaults={
                                'source': 'activeplanet',
                                'url': url
                            }
                        )
                        
                        if created:
                            self.stdout.write(f"  Created lodging link for hotel {hotel_id}")
                        else:
                            self.stdout.write(f"  Lodging link for hotel {hotel_id} already exists")
                        
                        # Fetch and create accommodation (always try, even if lodging link exists)
                        try:
                            if delay > 0:
                                time.sleep(delay)

                            acc_raw = client.get_accommodation_by_id(hotel_id)
                            acc_data = self._normalize_accommodation_data(acc_raw)
                            if not acc_data:
                                # Soft skip: empty payload / unsupported format
                                accommodations_skipped_empty += 1
                                # Emit concise diagnostics only
                                try:
                                    preview = None
                                    if isinstance(acc_raw, (dict, list)):
                                        preview = json.dumps(acc_raw[:2] if isinstance(acc_raw, list) else acc_raw, ensure_ascii=False)[:400]
                                    elif isinstance(acc_raw, str):
                                        preview = acc_raw[:400]
                                except Exception:
                                    preview = None
                                self.stdout.write(f"  Skipped accommodation {hotel_id}: no data (payload type {type(acc_raw)})")
                                if preview:
                                    self.stdout.write(f"    DEBUG preview: {preview}")
                                logger.info(f"Accommodation {hotel_id} skipped: empty or unsupported payload {type(acc_raw)}")
                                continue

                            if self._create_accommodation(acc_data):
                                accommodations_created += 1
                                self.stdout.write(f"  Created accommodation {hotel_id}")
                            else:
                                self.stdout.write(f"  Accommodation {hotel_id} already exists")
                                
                        except Exception as e:
                            self.stdout.write(f"  ERROR fetching accommodation {hotel_id}: {e}")
                            logger.warning(f"Failed to fetch accommodation {hotel_id}: {e}")
        
        return accommodations_created, accommodations_skipped_empty
    
    def _create_accommodation(self, acc_data: Dict[str, Any]) -> bool:
        """Create accommodation record."""
        legacy_id = acc_data.get('id')
        
        # Check if already exists
        if LegacyObject.objects.filter(legacy_id=legacy_id).exists():
            return False
        
    def _normalize_accommodation_data(self, acc_raw: Any) -> Optional[Dict[str, Any]]:
        """Normalize accommodation API response to a dict.
        Accepts dict directly, list with first dict element, or JSON string payloads.
        Returns None if cannot normalize.
        """
        try:
            # If already dict
            if isinstance(acc_raw, dict):
                return acc_raw
            # If list, scan items; accept first dict; or try to parse string items
            if isinstance(acc_raw, list):
                for item in acc_raw:
                    if isinstance(item, dict):
                        return item
                    if isinstance(item, str):
                        try:
                            parsed_item = json.loads(item)
                            if isinstance(parsed_item, dict):
                                return parsed_item
                        except Exception:
                            continue
                    if isinstance(item, list):
                        nested = self._normalize_accommodation_data(item)
                        if isinstance(nested, dict):
                            return nested
                return None
            # If string, try to parse JSON
            if isinstance(acc_raw, str):
                try:
                    parsed = json.loads(acc_raw)
                except Exception:
                    return None
                return self._normalize_accommodation_data(parsed)
            return None
        except Exception:
            return None

        try:
            with transaction.atomic():
                # Create accommodation (using our existing model)
                from domain.accommodations.models import Accommodation
                accommodation, created = Accommodation.objects.get_or_create(
                    customer_id=str(legacy_id),
                    defaults={
                        'name': acc_data.get('pagetitle', ''),
                        'country': acc_data.get('Country', ''),
                        'city': acc_data.get('City', ''),
                        'website': self._validate_url(acc_data.get('Site link')),
                        'phone': self._validate_phone(acc_data.get('tel')),
                        'email': self._validate_email(acc_data.get('email')),
                        'raw_json': acc_data
                    }
                )
                
                if created:
                    # Create legacy object record only for new accommodations
                    LegacyObject.objects.create(
                        legacy_id=legacy_id,
                        legacy_uri=acc_data.get('uri'),
                        raw=acc_data,
                        processing_step=1
                    )
                    return True
                else:
                    return False
                    
        except Exception as e:
            self.stdout.write(f"    ERROR creating accommodation {legacy_id}: {e}")
            logger.error(f"Error creating accommodation {legacy_id}: {e}")
            return False
    
    def _validate_phone(self, phone: str) -> Optional[str]:
        """Validate and return phone if valid."""
        if not phone:
            return None
        
        phone = phone.strip()
        phone_regex = re.compile(r'^[+()0-9\s\-]{7,20}$')
        if phone_regex.match(phone):
            return phone
        
        return None
    
    def _validate_email(self, email: str) -> Optional[str]:
        """Validate and return email if valid."""
        if not email:
            return None
        
        email = email.strip()
        try:
            validate_email(email)
            return email
        except Exception:
            return None
    
    def _validate_url(self, url: str) -> Optional[str]:
        """Validate and return URL if valid."""
        if not url:
            return None
        
        try:
            from django.core.validators import URLValidator
            validator = URLValidator()
            validator(url)
            return url
        except Exception:
            return None
    
    def _strip_html(self, html: str) -> str:
        """Strip HTML tags from text."""
        if not html:
            return ''
        return re.sub(r'<[^>]+>', '', html).strip()
    
    def _extract_lat(self, obj_data: Dict[str, Any]) -> Optional[float]:
        """Extract latitude from legacy data."""
        # Try to extract from Google Maps URL if present
        google_maps_url = obj_data.get('google_maps_url', '')
        if google_maps_url:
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
                        if -90 <= lat <= 90:
                            return lat
                    except (ValueError, IndexError):
                        continue

    def _get_or_create_sport_safe(self, name: str, federation: Optional[str]):
        """Deprecated; replaced by dynamic model resolution inline. Kept for backward compatibility."""
        SportModel = apps.get_model('core', 'Sport')
        try:
            sport_obj = SportModel.objects.get(name=name)
            return sport_obj, False
        except SportModel.DoesNotExist:
            try:
                sport_obj = SportModel.objects.create(name=name, federation=federation)
                return sport_obj, True
            except IntegrityError:
                sport_obj = SportModel.objects.filter(name=name).order_by('id').first()
                return sport_obj, False
        except SportModel.MultipleObjectsReturned:
            sport_obj = SportModel.objects.filter(name=name).order_by('id').first()
            return sport_obj, False
        
        return None
    
    def _extract_lng(self, obj_data: Dict[str, Any]) -> Optional[float]:
        """Extract longitude from legacy data."""
        # Try to extract from Google Maps URL if present
        google_maps_url = obj_data.get('google_maps_url', '')
        if google_maps_url:
            patterns = [
                r'@(-?\d+\.\d+),(-?\d+\.\d+)',
                r'!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)',
                r'll=(-?\d+\.\d+),(-?\d+\.\d+)'
            ]
            
            for pattern in patterns:
                match = re.search(pattern, google_maps_url)
                if match:
                    try:
                        lng = float(match.group(2))
                        if -180 <= lng <= 180:
                            return lng
                    except (ValueError, IndexError):
                        continue
        
        return None
    
    def _print_summary(self, stats: Dict[str, int]):
        """Print import summary."""
        self.stdout.write('\n' + '='*50)
        self.stdout.write('IMPORT SUMMARY')
        self.stdout.write('='*50)
        
        self.stdout.write(f'\nSport Objects:')
        self.stdout.write(f'  Processed: {stats["processed"]}')
        self.stdout.write(f'  Created: {stats["created"]}')
        self.stdout.write(f'  Skipped (already exist): {stats["skipped_existing"]}')
        self.stdout.write(f'  Errors: {stats["errors"]}')
        
        self.stdout.write(f'\nAccommodations:')
        self.stdout.write(f'  Created: {stats["accommodations"]}')
        self.stdout.write(f'  Skipped (no data): {stats["accommodations_skipped_empty"]}')
        
        total_processed = stats['processed']
        total_created = stats['created']
        total_errors = stats['errors']
        total_accommodations = stats['accommodations']
        total_accommodations_skipped = stats['accommodations_skipped_empty']
        total_skipped_existing = stats['skipped_existing']
        
        self.stdout.write(f'\nTOTAL:')
        self.stdout.write(f'  Objects Processed: {total_processed}')
        self.stdout.write(f'  Objects Created: {total_created}')
        self.stdout.write(f'  Objects Skipped (already exist): {total_skipped_existing}')
        self.stdout.write(f'  Accommodations Created: {total_accommodations}')
        self.stdout.write(f'  Accommodations Skipped (no data): {total_accommodations_skipped}')
        self.stdout.write(f'  Errors: {total_errors}')
        
        if total_errors > 0:
            self.stdout.write(self.style.WARNING(f'\nCompleted with {total_errors} errors'))
        else:
            self.stdout.write(self.style.SUCCESS('\nImport completed successfully!'))

    # ---------------------------------------------------------
    # ID override utilities
    # ---------------------------------------------------------
    def _collect_override_ids(self, ids_arg: Optional[str], ids_file: Optional[str]) -> List[int]:
        ids: List[int] = []
        if ids_arg:
            ids.extend(self._parse_ids_arg(ids_arg))
        if ids_file:
            ids_from_file = self._load_ids_file(ids_file)
            if ids_from_file:
                ids.extend(ids_from_file)
        # Deduplicate preserving order
        seen = set()
        deduped: List[int] = []
        for i in ids:
            if i not in seen:
                seen.add(i)
                deduped.append(i)
        return deduped

    def _parse_ids_arg(self, ids_arg: str) -> List[int]:
        parts = re.split(r'[\s,;]+', ids_arg.strip())
        result: List[int] = []
        for p in parts:
            if not p:
                continue
            try:
                result.append(int(p))
            except ValueError:
                continue
        return result

    def _load_ids_file(self, path: str) -> List[int]:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                content = f.read().strip()
                if not content:
                    return []
                # Try JSON first
                try:
                    data = json.loads(content)
                    if isinstance(data, list):
                        out: List[int] = []
                        for v in data:
                            try:
                                out.append(int(v))
                            except Exception:
                                continue
                        return out
                except Exception:
                    pass
                # Fallback: newline/space separated
                return [int(x) for x in re.split(r'[\s,;]+', content) if x.isdigit()]
        except Exception:
            return []

    # ---------------------------------------------------------
    # Slug utilities
    # ---------------------------------------------------------
    def _slugify_and_trim(self, value: str, max_length: int = 255) -> str:
        """Slugify a value and trim to max_length, stripping trailing dashes."""
        if not value:
            return ''
        s = slugify(value)
        return s[:max_length].strip('-')

    def _generate_unique_slug(self, name: str, alias: Optional[str], city: Optional[str], legacy_id: Optional[int]) -> str:
        """Generate a conflict-safe slug.
        Tries alias → slug(name) → slug(name-city) → slug(name-legacy_id) → slug(name-legacy_id-N)
        """
        # Base candidate
        base = alias or self._slugify_and_trim(name)
        if not base:
            base = f"obj-{legacy_id}" if legacy_id is not None else "object"

        def exists(slug: str) -> bool:
            return Object.objects.filter(slug=slug).exists()

        # 1) Base
        candidate = self._slugify_and_trim(base)
        if not exists(candidate):
            return candidate

        # 2) With city
        city_slug = self._slugify_and_trim(city) if city else ''
        if city_slug:
            candidate = self._slugify_and_trim(f"{base}-{city_slug}")
            if not exists(candidate):
                return candidate

        # 3) With legacy id
        if legacy_id is not None:
            candidate = self._slugify_and_trim(f"{base}-{legacy_id}")
            if not exists(candidate):
                return candidate

        # 4) With numeric suffix to guarantee uniqueness
        suffix = 2
        while True:
            if legacy_id is not None:
                candidate = self._slugify_and_trim(f"{base}-{legacy_id}-{suffix}")
            else:
                candidate = self._slugify_and_trim(f"{base}-{suffix}")
            if not exists(candidate):
                return candidate
            suffix += 1
