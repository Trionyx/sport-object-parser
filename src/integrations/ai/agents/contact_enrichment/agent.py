from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import List, Optional, Tuple

from integrations.ai.agents.base import AgentResult, BaseAgent
from integrations.ai.models import EnrichmentRun
from integrations.ai.services import upsert_ai_contact
from core.models import Object


@dataclass
class ExtractedContact:
    name: str
    phone: Optional[str] = None
    email: Optional[str] = None
    title: Optional[str] = None
    note: Optional[str] = None
    source_url: Optional[str] = None
    confidence: Optional[float] = None


class ContactEnrichmentAgent(BaseAgent):
    """
    Pseudocode agent. No external LLM calls yet.

    Planned flow (adapted to real-world cases):
    1) Discover candidate websites:
       - Primary: Object.website_url
       - Alternatives: linked owner/hotel websites via LodgingLink, legacy raw hints, social pages if official
    2) Crawl allowed pages (home, /contact, /about) up to 2 hops per site
    3) Extract phones/emails (+ optional name/title) from visible content; keep source_url for each
    4) Validate, de-duplicate, score confidence; allow multiple contacts if confidence is low or site lists many
    5) Rank and select top N contacts; upsert as Contact with source=ai, status=candidate, link to EnrichmentRun
    """

    def __init__(self) -> None:
        super().__init__(
            prompt_path="src/integrations/ai/agents/contact_enrichment/system.md"
        )
        # Model and API configuration live inside the agent
        self.model_name = os.getenv("AI_MODEL", "gpt-4o-mini")
        self.api_key = os.getenv("AI_API_KEY", "")
        self.api_base = os.getenv("AI_API_BASE")  # optional OpenAI-compatible endpoint

    def run(
        self,
        *,
        obj: Object,
        run: Optional[EnrichmentRun] = None,
        max_contacts: int = 3,
        min_confidence: float = 0.5,
    ) -> AgentResult:
        # Calls OpenAI in JSON (structured) mode and returns parsed JSON for preview
        try:
            # 1) Discover candidate URLs (primary + alternatives)
            # urls = self._discover_candidate_urls(obj)

            # 2) Fetch pages with budget/timeout limits
            # pages = self._fetch_pages(urls, max_hops=2)

            # 3) Parse and extract contacts
            # extracted: List[ExtractedContact] = self._extract_contacts(pages)
            extracted: List[ExtractedContact] = []

            # 3b) Rank, threshold, and select up to max_contacts
            # contacts = self._rank_and_select(extracted, max_contacts=max_contacts, min_confidence=min_confidence)
            contacts: List[ExtractedContact] = []

            # 4) Ask LLM for candidate sites and contacts (preview-only step)
            system_prompt, user_prompt, json_schema = self._build_prompts_and_schema(obj)
            data, raw, usage, cost_usd, raw_response = self._call_llm(system_prompt, user_prompt, json_schema)

            # 5) Upsert into DB (disabled in preview step; left as placeholder)
            saved = []
            for c in contacts:
                contact = upsert_ai_contact(
                    obj=obj,
                    name=c.name,
                    phone=c.phone,
                    email=c.email,
                    title=c.title,
                    note=c.note,
                    source_url=c.source_url,
                    confidence=c.confidence,
                    run=run,
                )
                saved.append(str(contact.id))

            return AgentResult(
                success=True,
                data={
                    "preview": data,
                    "raw": raw,
                    "saved": saved,
                    "meta": {"usage": usage, "cost_usd": cost_usd, "raw_response": raw_response},
                },
            )
        except Exception as e:
            return AgentResult(success=False, error=str(e))

    # ------------------------- hooks (pseudocode) -------------------------
    def _discover_candidate_urls(self, obj: Object) -> List[str]:  # pragma: no cover - pseudocode
        """
        Return a list of candidate websites to crawl, ordered by priority.
        - Start with obj.website_url if present
        - Add LodgingLink.url values (owner/hotel pages may host facility contacts)
        - Optionally parse legacy raw hints (social links, alternative domains)
        """
        raise NotImplementedError

    # ------------------------- LLM helpers -------------------------
    def _build_prompts_and_schema(self, obj: Object) -> Tuple[str, str, dict]:
        addr = next(iter(getattr(obj, "addresses", []).all()), None) if hasattr(obj, "addresses") else None
        line1 = addr.line1 if addr else None
        city = addr.city if addr else None
        country = addr.country if addr else None
        lat = obj.lat
        lng = obj.lng
        website = obj.website_url

        system_prompt = (
            "You are a web research assistant that proposes likely official contact details for a sport facility. "
            "You MUST perform at least one web search using the web_search tool before answering. "
            "Rules: 1) Prefer official facility or owner/hotel pages; aggregators are lower priority. "
            "2) For contacts, include at least one of phone or email (never both empty). "
            "3) Contacts' source_url must be a canonical page (not a search results URL). "
            "4) Keep up to 3 top contacts by confidence, aiming for diversity (at least one phone and one email if available). "
            "Return only valid JSON with no commentary."
        )
        user_prompt = (
            f"Name: {obj.name}\n"
            f"Legacy ID: {obj.legacy_id}\n"
            f"Country: {country or ''}\n"
            f"City: {city or ''}\n"
            f"Address: {line1 or ''}\n"
            f"Coordinates: lat={lat or ''}, lng={lng or ''}\n"
            f"Known website: {website or ''}\n\n"
            "Task: Provide candidate official sites and contacts. Prefer official pages; if none, suggest owner/hotel pages."
        )
        json_schema = {
            "type": "json_schema",
            "json_schema": {
                "name": "ContactEnrichment",
                "schema": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "candidate_sites": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "url": {"type": "string"},
                                    "reason": {"type": "string"},
                                    "confidence": {"type": "number"},
                                },
                                "required": ["url", "confidence"],
                            },
                        },
                        "contacts": {
                            "type": "array",
                            "maxItems": 3,
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "name": {"type": "string"},
                                    "title": {"type": "string"},
                                    "phone": {"type": "string"},
                                    "email": {"type": "string"},
                                    "source_url": {"type": "string", "pattern": "^(?!.*google\\.com/search)(?!.*facebook\\.com/search).+"},
                                    "confidence": {"type": "number"},
                                    "contact_kind": {"type": "string", "enum": ["phone", "email", "other"]},
                                },
                                "required": ["confidence"],
                                "anyOf": [
                                    {"required": ["phone"]},
                                    {"required": ["email"]},
                                ],
                            },
                        },
                        "notes": {"type": "string"},
                    },
                    "required": ["candidate_sites", "contacts"],
                },
            },
        }
        return system_prompt, user_prompt, json_schema

    def _call_llm(self, system_prompt: str, user_prompt: str, response_format: dict) -> Tuple[dict, str, dict, Optional[float], dict]:  # pragma: no cover - network
        from openai import OpenAI

        client = OpenAI(api_key=self.api_key, base_url=self.api_base) if self.api_base else OpenAI(api_key=self.api_key)

        # Use Responses API with mandatory web_search tool
        try:
            full_input = f"{system_prompt}\n\n{user_prompt}"
            resp = client.responses.create(
                model=self.model_name,
                input=full_input,
                tools=[{"type": "web_search"}],
                tool_choice={"type": "tool", "name": "web_search"},
            )
            content = getattr(resp, "output_text", None) or "{}"
        except Exception:
            # Hard fail if tool not available, since we require web search
            raise

        # Capture raw response as dict
        raw_response: dict = {}
        try:
            raw_response = resp.model_dump()  # type: ignore[attr-defined]
        except Exception:
            try:
                raw_response = json.loads(resp.model_dump_json())  # type: ignore[attr-defined]
            except Exception:
                try:
                    raw_response = json.loads(resp.json())  # type: ignore[attr-defined]
                except Exception:
                    raw_response = {"_raw": str(resp)}

        # Ensure web_search actually used (best-effort check)
        raw_str = json.dumps(raw_response)
        if "web_search" not in raw_str:
            raise RuntimeError("web_search tool was not used in the response")

        usage_obj = getattr(resp, "usage", None)
        usage = {}
        if usage_obj is not None:
            try:
                usage = usage_obj.model_dump()  # type: ignore[attr-defined]
            except Exception:
                try:
                    usage = json.loads(usage_obj.model_dump_json())  # type: ignore[attr-defined]
                except Exception:
                    usage = {
                        "prompt_tokens": getattr(usage_obj, "prompt_tokens", None),
                        "completion_tokens": getattr(usage_obj, "completion_tokens", None),
                        "total_tokens": getattr(usage_obj, "total_tokens", None),
                    }
        cost_usd = self._estimate_cost_usd(usage)
        try:
            data = json.loads(content)
        except Exception:
            data = {"_unparsed": content}
        return data, content, usage, cost_usd, raw_response

    def _estimate_cost_usd(self, usage: dict) -> Optional[float]:
        """Estimate USD cost using env-configured per-1K prices; returns None if unavailable."""
        # Some models/tools may have separate pricing we cannot infer from tokens.
        # Return None unless explicit prices are configured.
        pt = usage.get("prompt_tokens") or 0
        ct = usage.get("completion_tokens") or 0
        try:
            prompt_per_1k = float(os.getenv("AI_PRICE_PROMPT_PER_1K", "0"))
            completion_per_1k = float(os.getenv("AI_PRICE_COMPLETION_PER_1K", "0"))
        except Exception:
            return None
        if prompt_per_1k <= 0 and completion_per_1k <= 0:
            return None
        return round((pt / 1000.0) * prompt_per_1k + (ct / 1000.0) * completion_per_1k, 6)

    def _fetch_pages(self, urls: List[str], max_hops: int = 2):  # pragma: no cover - pseudocode
        """Fetch pages within hop budget and return page contents with final URLs."""
        raise NotImplementedError

    def _extract_contacts(self, pages) -> List[ExtractedContact]:  # pragma: no cover - pseudocode
        """
        Extract phones/emails (+ optional name/title) and associate each with source_url and a confidence score.
        De-duplicate by normalized phone/email.
        """
        raise NotImplementedError

    def _rank_and_select(
        self,
        contacts: List[ExtractedContact],
        *,
        max_contacts: int,
        min_confidence: float,
    ) -> List[ExtractedContact]:  # pragma: no cover - pseudocode
        """
        Rank by confidence desc, drop below min_confidence unless there are no high-confidence picks,
        and keep up to max_contacts. If a site lists many, prefer distinct channels (one email + one phone) when possible.
        """
        raise NotImplementedError


