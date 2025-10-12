from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import List, Optional, Tuple
import re
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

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
        self.model_name = os.getenv("AI_MODEL", "gpt-4.1")
        self.api_key = os.getenv("AI_API_KEY", "")
        self.api_base = os.getenv("AI_API_BASE")  # optional OpenAI-compatible endpoint
        # Toggle: 1 = allow LLM "memory" only (no web_search enforced); 0 = require web_search
        try:
            self.memory_search_enabled = int(os.getenv("AI_MEMORY_SEARCH", "0")) == 1
        except Exception:
            self.memory_search_enabled = False
        # No model-specific web_search fallback in the rolled-back version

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
            print(f"[Agent] Start run for legacy_id={obj.legacy_id} name={obj.name}", flush=True)
            print(f"[Agent] Config: model={self.model_name}, api_base={'set' if self.api_base else 'default'}", flush=True)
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
            print("[Agent] Building prompts and schema...", flush=True)
            system_prompt, user_prompt, json_schema = self._build_prompts_and_schema(obj)
            print(f"[Agent] Prompts ready: system_len={len(system_prompt)}, user_len={len(user_prompt)}", flush=True)
            data, raw, usage, cost_usd, raw_response = self._call_llm(system_prompt, user_prompt, json_schema)
            print("[Agent] LLM call finished. Parsed preview JSON.", flush=True)

            print("[Agent] Normalizing output to our schema...", flush=True)
            normalized = self._normalize_llm_output(data, json_schema)
            print(f"[Agent] Normalized keys: {list(normalized.keys())}", flush=True)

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
                    "preview": normalized,
                    "raw": raw,
                    "saved": saved,
                    "meta": {"usage": usage, "cost_usd": cost_usd, "raw_response": raw_response},
                },
            )
        except Exception as e:
            print(f"[Agent] Error: {e}", flush=True)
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

        # Use system prompt loaded from system.md (see __init__ via BaseAgent)
        system_prompt = self.system_prompt or ""
        user_prompt = (
            f"Name: {obj.name}\n"
            f"Legacy ID: {obj.legacy_id}\n"
            f"Country: {country or ''}\n"
            f"City: {city or ''}\n"
            f"Address: {line1 or ''}\n"
            f"Coordinates: lat={lat or ''}, lng={lng or ''}\n"
            f"Known website: {website or ''}\n\n"
            "Task: Provide candidate official sites and contacts. Prefer official pages; if none, suggest owner/hotel pages. "
            "If available across official pages, ensure that the final contacts include at least one phone (E.164) and at least one email. "
            "If an email or phone is not found anywhere official, state that explicitly in notes and do not invent it."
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
                                "required": ["url", "reason", "confidence"],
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
                                    "kind": {"type": "string", "enum": ["phone", "email"]},
                                    "value": {"type": "string"},
                                    "source_url": {"type": "string", "pattern": "^(?!.*google\\.com/search)(?!.*facebook\\.com/search).+"},
                                    "confidence": {"type": "number"}
                                },
                                "required": ["kind", "value", "source_url", "confidence"]
                            }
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

        # Use Responses API with optional/mandatory web_search based on env flag
        try:
            full_input = f"{system_prompt}\n\n{user_prompt}"
            # Build tools: function tool always; web_search only if required by env flag
            tools = [
                {
                    "type": "function",
                    "name": "contact_enrichment_output",
                    "description": "Final structured output for contact enrichment",
                    "parameters": response_format.get("json_schema", {}).get("schema", {}),
                },
            ]
            tool_choice = "required"
            sys_extra = (
                " Then, return the final result ONLY by calling the function contact_enrichment_output. "
                "Do not produce free-form text."
            )
            if not self.memory_search_enabled:
                tools.insert(0, {"type": "web_search"})
                sys_extra = (
                    " You MUST perform at least one web_search call before answering. "
                    + sys_extra
                )
            print(
                f"[Agent] LLM: calling Responses.create (memory_search_enabled={self.memory_search_enabled}, tool_choice={tool_choice})...",
                flush=True,
            )
            base_args = {
                "model": self.model_name,
                "input": [
                    {"role": "system", "content": system_prompt + sys_extra},
                    {"role": "user", "content": user_prompt},
                ],
                "tools": tools,
                "tool_choice": tool_choice,
            }
            resp = client.responses.create(**base_args)
            print("[Agent] LLM: response received.", flush=True)
            content = getattr(resp, "output_text", None) or "{}"
            print(f"[Agent] LLM: output_text length={len(content)}", flush=True)
        except Exception as ex:
            print(f"[Agent] LLM call failed: {ex}", flush=True)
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

        # Ensure web_search actually used when required (best-effort check)
        if not self.memory_search_enabled:
            raw_str = json.dumps(raw_response)
            if "web_search" not in raw_str:
                print("[Agent] LLM: web_search tool not found in raw response.")
                raise RuntimeError("web_search tool was not used in the response")
            else:
                print("[Agent] LLM: web_search tool usage detected.")

        # Prefer function/tool call arguments as the structured content
        fn_args = None
        try:
            for item in raw_response.get("output", []):
                t = item.get("type")
                if t in ("tool_call", "function_call"):
                    name = item.get("name") or item.get("function", {}).get("name")
                    if name == "contact_enrichment_output":
                        fn_args = item.get("arguments") or item.get("function", {}).get("arguments")
                        break
        except Exception:
            pass

        if fn_args:
            content = fn_args
        # else keep content from output_text (may be empty for function calls)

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
        print(f"[Agent] LLM: usage={usage}")
        cost_usd = self._estimate_cost_usd(usage)
        if cost_usd is not None:
            print(f"[Agent] LLM: estimated cost_usd={cost_usd}")
        try:
            data = json.loads(content)
        except Exception:
            data = {"_unparsed": content}
        if isinstance(data, dict):
            print(f"[Agent] Parsed keys: {list(data.keys())}")
        return data, content, usage, cost_usd, raw_response

    # ------------------------- Post-processing -------------------------
    def _normalize_llm_output(self, data: dict, json_schema: dict) -> dict:
        # Ensure required top-level keys
        result = {
            "candidate_sites": data.get("candidate_sites", []),
            "contacts": [],
            "notes": data.get("notes", ""),
        }

        def _strip_markdown_urls(text: str) -> str:
            if not isinstance(text, str):
                return ""
            # [label](url) → url
            m = re.search(r"\((https?://[^\s)]+)\)", text)
            if m:
                return m.group(1)
            return text

        def _canonicalize_url(u: Optional[str]) -> Optional[str]:
            if not u:
                return None
            url = _strip_markdown_urls(u)
            try:
                parts = urlsplit(url)
                # drop tracking params like utm_*
                q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not k.lower().startswith("utm_")]
                clean = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q), ""))
                return clean
            except Exception:
                return url

        def _confidence_to_float(val) -> Optional[float]:
            if val is None:
                return 0.5
            if isinstance(val, (int, float)):
                x = float(val)
                if 0.0 <= x <= 1.0:
                    return x
            if isinstance(val, str):
                m = val.strip().lower()
                mapping = {"high": 0.9, "medium": 0.6, "low": 0.3}
                if m in mapping:
                    return mapping[m]
                try:
                    x = float(m)
                    return max(0.0, min(1.0, x))
                except Exception:
                    return 0.5
            return 0.5

        contacts = data.get("contacts") or []
        for c in contacts:
            if not isinstance(c, dict):
                continue
            name = c.get("name") or ""
            title = c.get("title")
            phone = None
            email = None
            # Support kind/value shape
            kind = (c.get("kind") or "").lower()
            value = c.get("value")
            if kind == "phone" and value:
                phone = value
            elif kind == "email" and value:
                email = value
            # Back-compat with previous shapes
            if c.get("phone") and not phone:
                phone = c.get("phone")
            if c.get("email") and not email:
                email = c.get("email")
            if not phone and not email:
                ctype = (c.get("type") or "").lower()
                contact_val = c.get("contact")
                if ctype == "phone":
                    phone = contact_val
                elif ctype == "email":
                    email = contact_val
            # Skip if neither present
            if not phone and not email:
                continue
            src_url = _canonicalize_url(c.get("source_url"))
            conf = _confidence_to_float(c.get("confidence"))
            # Down-rank generic municipal listing pages unless facility name appears in URL or notes
            if src_url and ("/sports-centers" in src_url or "/sports" in src_url) and name == "":
                conf = max(0.0, min(1.0, (conf or 0.5) - 0.2))
            result["contacts"].append({
                "name": name,
                "title": title,
                "phone": phone,
                "email": email,
                "source_url": src_url,
                "confidence": conf,
            })

        # Deduplicate contacts by (normalized phone, normalized email) keeping highest confidence
        def _norm_phone_key(p: Optional[str]) -> str:
            if not p:
                return ""
            s = str(p).strip()
            # normalize common prefixes: 00.. -> +
            if s.startswith("00"):
                s = "+" + s[2:]
            # remove spaces, dashes, parentheses
            s = "".join(ch for ch in s if ch.isdigit() or ch == "+")
            # enforce one leading + and digits only after
            if s.startswith("+"):
                e164 = "+" + "".join(ch for ch in s[1:] if ch.isdigit())
            else:
                e164 = "+" + "".join(ch for ch in s if ch.isdigit()) if s else ""
            # basic E.164 length guard (3..15 digits after +)
            if len(e164) < 4 or len(e164) > 16:
                return ""
            return e164

        unique: dict[tuple[str, str], dict] = {}
        for c in result["contacts"]:
            phone_e164 = _norm_phone_key(c.get("phone"))
            if phone_e164:
                c["phone"] = phone_e164
            else:
                c["phone"] = None
            key = (c.get("phone") or "", (c.get("email") or "").strip().lower())
            existing = unique.get(key)
            if not existing or (c.get("confidence") or 0) > (existing.get("confidence") or 0):
                unique[key] = c
        result["contacts"] = list(unique.values())

        # Sort contacts by confidence desc
        result["contacts"].sort(key=lambda x: (x["confidence"] or 0.0), reverse=True)
        # Filter out very low-confidence contacts (< 0.4) to reduce hallucinations
        result["contacts"] = [c for c in result["contacts"] if (c["confidence"] or 0) >= 0.4]
        return result

    def _estimate_cost_usd(self, usage: dict) -> Optional[float]:
        """Estimate USD cost using env-configured prices.
        Prefers per-1M envs (AI_PRICE_PROMPT_PER_1M / AI_PRICE_COMPLETION_PER_1M),
        with backward-compatible fallback to per-1K envs.
        Returns None if unavailable.
        """
        # Some models/tools may have separate pricing we cannot infer from tokens.
        # Return None unless explicit prices are configured.
        # Support both OpenAI-style (prompt/completion) and Responses API (input/output) keys
        pt = usage.get("prompt_tokens") or usage.get("input_tokens") or 0
        ct = usage.get("completion_tokens") or usage.get("output_tokens") or 0
        try:
            # Prefer per-1M pricing if provided
            prompt_per_1m = float(os.getenv("AI_PRICE_PROMPT_PER_1M", "0") or 0)
            completion_per_1m = float(os.getenv("AI_PRICE_COMPLETION_PER_1M", "0") or 0)
            if prompt_per_1m > 0 or completion_per_1m > 0:
                prompt_per_1k = prompt_per_1m / 1000.0
                completion_per_1k = completion_per_1m / 1000.0
            else:
                # Fallback to legacy per-1K envs
                prompt_per_1k = float(os.getenv("AI_PRICE_PROMPT_PER_1K", "0") or 0)
                completion_per_1k = float(os.getenv("AI_PRICE_COMPLETION_PER_1K", "0") or 0)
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


