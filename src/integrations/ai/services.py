from __future__ import annotations

from typing import Optional

from django.utils import timezone

from .models import EnrichmentRun
from domain.accommodations.models import Accommodation, AccommodationContact
from core.models import Contact, Object


def upsert_ai_contact(
    *,
    obj: Object,
    name: str,
    phone: Optional[str] = None,
    email: Optional[str] = None,
    title: Optional[str] = None,
    note: Optional[str] = None,
    source_url: Optional[str] = None,
    confidence: Optional[float] = None,
    run: Optional[EnrichmentRun] = None,
) -> Contact:
    # Match by (object, name, phone/email) to avoid dupes
    contact, created = Contact.objects.get_or_create(
        object=obj,
        name=name,
        phone=phone,
        email=email,
        defaults={
            "title": title,
            "note": note,
            "source": Contact.SOURCE_AI,
            "source_url": source_url,
            "confidence": confidence,
            "enrichment_run": run,
            "status": Contact.STATUS_CANDIDATE,
            "fetched_at": timezone.now(),
        },
    )
    if not created:
        changed = False
        if title and contact.title != title:
            contact.title = title
            changed = True
        if note and contact.note != note:
            contact.note = note
            changed = True
        if source_url and contact.source_url != source_url:
            contact.source_url = source_url
            changed = True
        if confidence is not None:
            contact.confidence = confidence
            changed = True
        if contact.source != Contact.SOURCE_AI:
            contact.source = Contact.SOURCE_AI
            changed = True
        if run and contact.enrichment_run_id != run.id:
            contact.enrichment_run = run
            changed = True
        if contact.status != Contact.STATUS_CANDIDATE:
            contact.status = Contact.STATUS_CANDIDATE
            changed = True
        if changed:
            contact.fetched_at = timezone.now()
            contact.save()
    return contact


def upsert_ai_accommodation_contact(
    *,
    accommodation: Accommodation,
    name: str,
    phone: Optional[str] = None,
    email: Optional[str] = None,
    title: Optional[str] = None,
    note: Optional[str] = None,
    source_url: Optional[str] = None,
    confidence: Optional[float] = None,
    run: Optional[EnrichmentRun] = None,
) -> AccommodationContact:
    contact, created = AccommodationContact.objects.get_or_create(
        accommodation=accommodation,
        name=name,
        phone=phone,
        email=email,
        defaults={
            "title": title,
            "note": note,
            "source": "ai",
            "source_url": source_url,
            "confidence": confidence,
            "enrichment_run": run,
            "fetched_at": timezone.now(),
        },
    )
    if not created:
        changed = False
        if title and contact.title != title:
            contact.title = title
            changed = True
        if note and contact.note != note:
            contact.note = note
            changed = True
        if source_url and contact.source_url != source_url:
            contact.source_url = source_url
            changed = True
        if confidence is not None:
            contact.confidence = confidence
            changed = True
        if run and contact.enrichment_run_id != (run.id if run else None):
            contact.enrichment_run = run
            changed = True
        if changed:
            contact.fetched_at = timezone.now()
            contact.save()
    return contact

