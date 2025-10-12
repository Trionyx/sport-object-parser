from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import List, Optional, Tuple
import re
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from integrations.ai.agents.base import AgentResult, BaseAgent
from integrations.ai.models import EnrichmentRun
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


class MemoryContactAgent(BaseAgent):
    """
    Memory-mode agent: no web_search; requires function tool for strict JSON output.
    Intended for models that perform well from internal knowledge (e.g., gpt-5) or when AI_MEMORY_SEARCH=1.
    """

    def __init__(self) -> None:
        super().__init__(
            prompt_path="src/integrations/ai/agents/contact_memory/system.md"
        )
        self.model_name = os.getenv("AI_MODEL", "gpt-5")
        self.api_key = os.getenv("AI_API_KEY", "")
        self.api_base = os.getenv("AI_API_BASE")

    def run(
        self,
        *,
        obj: Object,
        run: Optional[EnrichmentRun] = None,
        max_contacts: int = 3,
        min_confidence: float = 0.5,
        mode: Optional[str] = None,
    ) -> AgentResult:
        try:
            print(f"[MemoryAgent] Start run for legacy_id={obj.legacy_id} name={obj.name}", flush=True)
            print(f"[MemoryAgent] Config: model={self.model_name}, api_base={'set' if self.api_base else 'default'}", flush=True)

            system_prompt, user_prompt, json_schema = self._build_prompts_and_schema(obj, mode)
            data, raw, usage, cost_usd, raw_response = self._call_llm(system_prompt, user_prompt, json_schema)

            normalized = self._normalize_llm_output(data)
            return AgentResult(
                success=True,
                data={
                    "preview": normalized,
                    "raw": raw,
                    "saved": [],
                    "meta": {"usage": usage, "cost_usd": cost_usd, "raw_response": raw_response},
                },
            )
        except Exception as e:
            print(f"[MemoryAgent] Error: {e}", flush=True)
            return AgentResult(success=False, error=str(e))

    def _build_prompts_and_schema(self, obj: Object, mode: Optional[str]) -> Tuple[str, str, dict]:
        addr = next(iter(getattr(obj, "addresses", []).all()), None) if hasattr(obj, "addresses") else None
        line1 = addr.line1 if addr else None
        city = addr.city if addr else None
        country = addr.country if addr else None
        lat = obj.lat
        lng = obj.lng
        website = obj.website_url

        system_prompt = self.system_prompt or ""
        user_prompt = (
            f"Name: {obj.name}\n"
            f"Legacy ID: {obj.legacy_id}\n"
            f"Country: {country or ''}\n"
            f"City: {city or ''}\n"
            f"Address: {line1 or ''}\n"
            f"Coordinates: lat={lat or ''}, lng={lng or ''}\n"
            f"Known website: {website or ''}\n\n"
            "Task: Provide candidate official sites and contacts, relying on internal knowledge only. "
            "Ensure that, when known, the final contacts include at least one entry with a phone (E.164) and at least one entry with an email. "
            "If an email or phone is not known from internal knowledge, note that explicitly and do not invent it."
        )
        if (mode or "").lower() == "email_focus":
            user_prompt += (
                "\n\nPriority: If available in internal knowledge, provide at least one valid email address. "
                "Prefer official contact or info addresses. If a specific contact page path is unknown, the homepage is acceptable as source_url. "
                "Never invent domains or paths. Validate email format strictly."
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
                            "minItems": 2,
                            "maxItems": 5,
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

    def _call_llm(self, system_prompt: str, user_prompt: str, response_format: dict):  # pragma: no cover - network
        from openai import OpenAI

        client = OpenAI(api_key=self.api_key, base_url=self.api_base) if self.api_base else OpenAI(api_key=self.api_key)
        sys_extra = (
            " Respond ONLY with raw JSON that strictly matches the required schema. "
            "No commentary, no code fences, no explanations."
        )
        print("[MemoryAgent] LLM: calling Responses.create (no tools; expecting raw JSON)...", flush=True)
        base_args = {
            "model": self.model_name,
            "input": [
                {"role": "system", "content": system_prompt + sys_extra},
                {"role": "user", "content": user_prompt},
            ],
        }
        resp = client.responses.create(**base_args)
        content = getattr(resp, "output_text", None) or "{}"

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
        # Try to parse JSON strictly; fallback to extracting JSON object from text
        parsed: Optional[dict] = None
        try:
            parsed = json.loads(content)
        except Exception:
            # Attempt to extract a JSON object substring
            try:
                import re as _re
                m = _re.search(r"\{[\s\S]*\}", content)
                if m:
                    parsed = json.loads(m.group(0))
            except Exception:
                parsed = None
        data = parsed if isinstance(parsed, dict) else {"_unparsed": content}
        cost_usd = self._estimate_cost_usd(usage)
        if cost_usd is not None:
            print(f"[MemoryAgent] Estimated cost_usd={cost_usd}", flush=True)
        return data, content, usage, cost_usd, raw_response

    def _estimate_cost_usd(self, usage: dict) -> Optional[float]:
        """Estimate USD cost using env-configured prices with per-1M preference.
        Falls back to per-1K envs if per-1M not set.
        """
        # Support both OpenAI-style (prompt/completion) and Responses API (input/output) keys
        pt = usage.get("prompt_tokens") or usage.get("input_tokens") or 0
        ct = usage.get("completion_tokens") or usage.get("output_tokens") or 0
        try:
            prompt_per_1m = float(os.getenv("AI_PRICE_PROMPT_PER_1M", "0") or 0)
            completion_per_1m = float(os.getenv("AI_PRICE_COMPLETION_PER_1M", "0") or 0)
            if prompt_per_1m > 0 or completion_per_1m > 0:
                prompt_per_1k = prompt_per_1m / 1000.0
                completion_per_1k = completion_per_1m / 1000.0
            else:
                prompt_per_1k = float(os.getenv("AI_PRICE_PROMPT_PER_1K", "0") or 0)
                completion_per_1k = float(os.getenv("AI_PRICE_COMPLETION_PER_1K", "0") or 0)
        except Exception:
            return None
        if (prompt_per_1k <= 0) and (completion_per_1k <= 0):
            return None
        return round((pt / 1000.0) * prompt_per_1k + (ct / 1000.0) * completion_per_1k, 6)

    def _normalize_llm_output(self, data: dict) -> dict:
        result = {
            "candidate_sites": data.get("candidate_sites", []),
            "contacts": [],
            "notes": data.get("notes", ""),
        }

        def _strip_markdown_urls(text: str) -> str:
            if not isinstance(text, str):
                return ""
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
            kind = (c.get("kind") or "").lower()
            value = c.get("value")
            if kind == "phone" and value:
                phone = value
            elif kind == "email" and value:
                email = value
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
            if not phone and not email:
                continue
            src_url = _canonicalize_url(c.get("source_url"))
            conf = _confidence_to_float(c.get("confidence"))
            result["contacts"].append({
                "name": name,
                "title": title,
                "phone": phone,
                "email": email,
                "source_url": src_url,
                "confidence": conf,
            })

        def _norm_phone_key(p: Optional[str]) -> str:
            if not p:
                return ""
            s = str(p).strip()
            if s.startswith("00"):
                s = "+" + s[2:]
            s = "".join(ch for ch in s if ch.isdigit() or ch == "+")
            if s.startswith("+"):
                e164 = "+" + "".join(ch for ch in s[1:] if ch.isdigit())
            else:
                e164 = "+" + "".join(ch for ch in s if ch.isdigit()) if s else ""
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

        result["contacts"].sort(key=lambda x: (x["confidence"] or 0.0), reverse=True)
        # Allow slightly lower threshold in memory mode to surface multiple options
        result["contacts"] = [c for c in result["contacts"] if (c["confidence"] or 0) >= 0.3]
        return result


