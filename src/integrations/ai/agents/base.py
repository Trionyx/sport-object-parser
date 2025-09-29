from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional


@dataclass
class AgentResult:
    success: bool
    data: Any | None = None
    error: str | None = None


class BaseAgent:
    """
    Minimal base class for agents (no langchain).

    Responsibilities:
    - Load a static system prompt (optional)
    - Provide run() contract for concrete agents
    """

    def __init__(self, prompt_path: Optional[str] = None) -> None:
        self.system_prompt: Optional[str] = None
        if prompt_path:
            self.system_prompt = self._load_prompt(prompt_path)

    def _load_prompt(self, prompt_path: str) -> str:
        p = Path(prompt_path)
        return p.read_text(encoding="utf-8")

    def run(self, *args, **kwargs) -> AgentResult:  # pragma: no cover - abstract
        raise NotImplementedError


