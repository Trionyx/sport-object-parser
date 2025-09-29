import json
from datetime import datetime, timezone

from aiogram.fsm.context import FSMContext
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langsmith import traceable

from src.agents.utils import ParentAgent, BaseUtils
from src.locales.system_messages import get_system_messages
from src.settings import settings
from src.log.logger import get_logger
from src.db.repos import BaseUserRepository
from src.db.models import UserCalorieData
from src.db.tg_models import BaseTgMessage

logger = get_logger()


class AICalorieEditAgent(ParentAgent):
    def __init__(self):
        super().__init__(prompt_path="src/agents/calorie_edit_agent/system.md")
        self.calorie_agent_prompt: ChatPromptTemplate = self.agent_prompt

    user_calorie_data_schema = UserCalorieData.model_json_schema()

    tool = {
        "type": "function",
        "function": {
            "name": "save_calorie_data",
            "description": "Save edited user calorie data to the database.",
            "parameters": user_calorie_data_schema,
        }
    }

    @traceable(
        name='AICalorieEditAgent',
        metadata={'agent': 'AICalorieEditAgent'}
    )
    async def generate_response(self,
                                thread_id: str,
                                state: FSMContext,
                                date: datetime,
                                **kwargs
                                ) -> tuple[BaseTgMessage, bool]:
        """
        Generate a response from the OpenAI API using the system prompt combined with the user's prompt,
        optionally using a specified model or the default model.

        :param thread_id:
        :param state: FSMContext state to clear after saving the data
        :param date: date in utc format
        :param kwargs: Additional parameters to pass to the OpenAI API call.
        :return: The generated text response.
        """
        db = await BaseUserRepository.get_instance()
        system_messages = await get_system_messages(thread_id)

        user_history = await db.get_history(thread_id)
        user_current_day_calorie_data = await db.get_user_calorie_data(thread_id, date)

        full_system_prompt = (f"""{self.calorie_agent_prompt}\n
                                      Already saved calorie data for the day, which should be added after all calculations:\n
                                      {user_current_day_calorie_data}
                                      Take into account the previous chat history to make the conversation more natural.
                                        """)

        langchain_system_prompt = SystemMessage(content=full_system_prompt)
        langchain_history = [langchain_system_prompt]

        # only using current day history to prevent LLM from using old data
        current_day = date.date()
        current_day_history = []
        for message in user_history:
            if message.date.date() == current_day:
                current_day_history.append(message)

        for message in current_day_history[-settings.HISTORY_LIMIT:]:  # last N messages
            if message.msg_type == "user":
                langchain_history.append(HumanMessage(content=message.text))
            elif message.msg_type == "assistant":
                langchain_history.append(AIMessage(content=message.text))

        llm_with_tools = self.llm.bind_tools([self.tool])

        config = {"metadata": {"thread_id": thread_id}}
        response = await llm_with_tools.ainvoke(
            langchain_history,
            config=config
        )

        logger.info(f"Response generated: {response}")
        flow_end = False
        # saving the calorie data on tool call
        if response.tool_calls:
            logger.info(f"Tool call detected: {response.tool_calls}")

            # Extract the arguments as a dictionary
            arguments_dict = response.tool_calls[0]["args"]
            arguments_dict.pop("thread_id")
            arguments_dict.pop("created_at")

            user_calorie_data = UserCalorieData(
                thread_id=thread_id,
                **arguments_dict,
                created_at=datetime.now(timezone.utc),
            )

            # Save to the database
            try:
                await db.save_user_calorie_data(user_calorie_data)
                logger.info("== Calorie log saved after editing, clearing state ==")
                user_edited_day_calorie_data = await db.get_user_calorie_data(thread_id, date)
                pretty_calorie_data = BaseUtils.pretty_user_calorie_data(
                    user_edited_day_calorie_data.model_dump(),
                    system_messages,
                )
                response.content = f'{system_messages.calorie_edit_message} \n\n {pretty_calorie_data}'
                flow_end = True
                await state.clear()
            except Exception as e:
                logger.error(f"Error saving calorie data: {e}")
                response.content = f'{system_messages.calorie_edit_error_message}'

            # analyze the user's history to add user preferences to the user_data and exclude FC errors
            base_utils = BaseUtils()
            await base_utils.analyze_user_history(thread_id, language_only=False)



            agent_message = BaseTgMessage.from_openai_message(response, "assistant", thread_id=thread_id)
            agent_message.in_user_data = True  # because we're analyzed user history

            return agent_message, flow_end

        else:
            agent_message = BaseTgMessage.from_openai_message(response, "assistant", thread_id=thread_id)
            return agent_message, flow_end

    async def _generate_ai_calorie_agent_response(self, thread_id: str, state: FSMContext, date: datetime):
        agent_message = await self.generate_response(thread_id, state, date)
        logger.info(f"response: {agent_message}")

        db = await BaseUserRepository.get_instance()
        await db.save_message(agent_message)

        return agent_message

    async def calorie_edit_flow(self,
                        thread_id: str,
                        state: FSMContext,
                        date: datetime):
        """
        For the first message in the calorie flow
        Use cases: button, main_agent.
        For conversation, use generate_response directly
        """

        # we're saving user message to DB to enter the flow correctly
        system_messages = await get_system_messages(thread_id)
        new_flow_message = BaseTgMessage(
            thread_id=thread_id,
            date=date,
            text=f"{system_messages.calorie_edit_new_flow_message}",
            msg_type="user",
        )
        db = await BaseUserRepository.get_instance()
        await db.save_message(new_flow_message)

        agent_message = await self._generate_ai_calorie_agent_response(thread_id, state, date)
        return agent_message




