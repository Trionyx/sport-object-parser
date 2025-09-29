import json
from typing import Optional

from openai import OpenAI
from openai.types.chat import ChatCompletion
from langchain_openai import ChatOpenAI
from langchain.prompts import ChatPromptTemplate

from src.db.models import BaseUserData, UserCalorieData
from src.db.repos import BaseUserRepository
from src.locales.system_messages import Messages, get_system_messages
from src.mini_app.utils import send_telegram_message
from src.settings import settings
from src.log.logger import get_logger
from src.tg_bot.handlers.utils import reevaluate_calorie_goal

logger = get_logger()


class ParentAgent:
    """
    Base class for all agents.
    Usage:
    class AIDietAgent(ParentAgent):
    def __init__(self):
        super().__init__(prompt_path="src/agents/diet_flow/main_agent/system.md")

        self.diet_agent_prompt: ChatPromptTemplate = self.agent_prompt

    """
    def __init__(self, prompt_path: str = None, temperature: float = settings.LLM_TEMPERATURE):
        self.llm = ChatOpenAI(
            api_key=settings.OPENAI_API_KEY,
            model=settings.LLM_MODEL,
            temperature=temperature
        )
        if prompt_path:
            self.agent_prompt = self.load_prompt(prompt_path)

    @staticmethod
    def load_prompt(prompt_path: str) -> ChatPromptTemplate:
        """
        Create an additional prompt for the agent.
        """
        with open(prompt_path, "r", encoding='utf-8') as file:
            system_message_template = file.read()
        prompt = ChatPromptTemplate.from_template(system_message_template)
        return prompt



