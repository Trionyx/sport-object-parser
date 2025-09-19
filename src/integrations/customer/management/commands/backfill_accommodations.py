from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Optional, Set

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from core.models import LegacyObject
from integrations.customer.etl_client import CustomerETLClient


class Command(BaseCommand):
    help = "Backfill missing accommodations by scanning LegacyObject.raw for lodging IDs and inserting those not present in the accommodations table."

    def add_arguments(self, parser):
        parser.add_argument(
            '--legacy-ids',
            type=str,
            help='Limit to specific legacy object IDs (comma/space/semicolon-separated). Default: all.'
        )
        parser.add_argument(
            '--delay',
            type=float,
            default=0.5,
            help='Delay between accommodation fetches (seconds). Default: 0.5'
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Dry run: report what would be inserted without changing the DB.'
        )

    def handle(self, *args, **options):
        delay: float = options['delay']
        dry_run: bool = options['dry_run']
        legacy_ids_arg: Optional[str] = options.get('legacy_ids')

        target_legacy_ids: Optional[Set[int]] = None
        if legacy_ids_arg:
            target_legacy_ids = set(self._parse_ids_arg(legacy_ids_arg))

        client = CustomerETLClient()
        if not client.test_connection():
            raise CommandError('Failed to connect to legacy API')

        self.stdout.write('Scanning legacy objects for lodging links...')

        queryset = LegacyObject.objects.all().only('legacy_id', 'raw')
        if target_legacy_ids:
            queryset = queryset.filter(legacy_id__in=target_legacy_ids)

        total_objects = queryset.count()
        self.stdout.write(f'Total legacy objects in scope: {total_objects}')

        # Build set of missing accommodation IDs by comparing with accommodations table
        lodging_ids: Set[int] = set()
        for lo in queryset.iterator(chunk_size=500):
            urls = self._extract_lodging_urls(lo.raw)
            for url in urls:
                hotel_id = self._extract_hotel_id(url)
                if hotel_id is not None:
                    lodging_ids.add(hotel_id)

        self.stdout.write(f'Found {len(lodging_ids)} lodging IDs referenced in legacy data')

        # Filter to those not in accommodations
        from domain.accommodations.models import Accommodation
        existing_ids = set(
            Accommodation.objects.filter(customer_id__in=[str(i) for i in lodging_ids]).values_list('customer_id', flat=True)
        )
        missing_ids = sorted([i for i in lodging_ids if str(i) not in existing_ids])
        self.stdout.write(f'Missing accommodations to create: {len(missing_ids)}')

        created_count = 0
        errors_count = 0
        processed_count = 0
        for hotel_id in missing_ids:
            processed_count += 1
            self.stdout.write(f'[{processed_count}/{len(missing_ids)}] Fetching accommodation {hotel_id}...')
            if delay > 0:
                time.sleep(delay)
            try:
                acc_raw = client.get_accommodation_by_id(hotel_id)
                acc_data = self._normalize_accommodation_data(acc_raw)
                if not acc_data:
                    self.stdout.write(f'  Skipped {hotel_id}: no/unsupported data')
                    continue
                if dry_run:
                    self.stdout.write(f'  Would create accommodation {hotel_id} (dry run)')
                    created_count += 1
                    continue
                if self._create_accommodation(acc_data):
                    self.stdout.write(f'  Created accommodation {hotel_id}')
                    created_count += 1
                else:
                    self.stdout.write(f'  Already exists (race) {hotel_id}')
            except Exception as e:
                self.stdout.write(f'  ERROR {hotel_id}: {e}')
                errors_count += 1

        self.stdout.write('\n' + '=' * 50)
        self.stdout.write('ACCOMMODATION BACKFILL SUMMARY')
        self.stdout.write('=' * 50)
        self.stdout.write(f'  Referenced lodging IDs: {len(lodging_ids)}')
        self.stdout.write(f'  Missing to create: {len(missing_ids)}')
        self.stdout.write(f'  Created: {created_count}')
        self.stdout.write(f'  Errors: {errors_count}')

    # Utilities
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

    def _extract_lodging_urls(self, raw: Dict[str, Any]) -> List[str]:
        urls = raw.get('Lodging objects', [])
        return urls if isinstance(urls, list) else []

    def _extract_hotel_id(self, url: str) -> Optional[int]:
        if not isinstance(url, str):
            return None
        m = re.search(r'idhotel=(\d+)', url)
        if not m:
            return None
        try:
            return int(m.group(1))
        except Exception:
            return None

    def _normalize_accommodation_data(self, acc_raw: Any) -> Optional[Dict[str, Any]]:
        try:
            if isinstance(acc_raw, dict):
                return acc_raw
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
            if isinstance(acc_raw, str):
                try:
                    parsed = json.loads(acc_raw)
                except Exception:
                    return None
                return self._normalize_accommodation_data(parsed)
            return None
        except Exception:
            return None

    def _create_accommodation(self, acc_data: Dict[str, Any]) -> bool:
        from domain.accommodations.models import Accommodation
        legacy_id = acc_data.get('id')
        if legacy_id is None:
            return False
        with transaction.atomic():
            obj, created = Accommodation.objects.get_or_create(
                customer_id=str(legacy_id),
                defaults={
                    'name': acc_data.get('pagetitle', ''),
                    'country': acc_data.get('Country', ''),
                    'city': acc_data.get('City', ''),
                    'website': self._validate_url(acc_data.get('Site link')),
                    'phone': self._validate_phone(acc_data.get('tel')),
                    'email': self._validate_email(acc_data.get('email')),
                    'raw_json': acc_data,
                },
            )
            return bool(created)

    def _validate_phone(self, phone: Optional[str]) -> Optional[str]:
        if not phone:
            return None
        phone = phone.strip()
        if re.match(r'^[+()0-9\s\-]{7,20}$', phone):
            return phone
        return None

    def _validate_email(self, email: Optional[str]) -> Optional[str]:
        if not email:
            return None
        try:
            from django.core.validators import validate_email as _ve
            _ve(email)
            return email
        except Exception:
            return None

    def _validate_url(self, url: Optional[str]) -> Optional[str]:
        if not url:
            return None
        try:
            from django.core.validators import URLValidator
            URLValidator()(url)
            return url
        except Exception:
            return None


