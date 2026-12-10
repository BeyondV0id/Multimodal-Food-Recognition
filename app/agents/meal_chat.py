"""Select report fields with the configured language model."""

import logging

from app.config import Settings
from app.core.constants import MAX_GENERAL_CHAT_TOKENS, MAX_MEAL_CHAT_TOKENS
from app.core.errors import PipelineError
from app.core.meal_chat import (
    ChatSelection,
    GeneralChatQuestion,
    GeneralChatReply,
    MealChatQuestion,
    MealChatReply,
    answer_meal,
    explain_locally,
    select_locally,
)
from app.core.schemas import AnalysisResponse
from app.prompts.registry import render_prompt
from app.providers import get_provider

logger = logging.getLogger(__name__)


def ask_general(payload: GeneralChatQuestion, config: Settings) -> GeneralChatReply:
    if not config.mock_mode:
        system, prompt = render_prompt(
            "general-chat",
            message=payload.message,
            history=[exchange.model_dump() for exchange in payload.history],
        )
        try:
            return get_provider(config).structured(
                images=[],
                system=system,
                user=prompt,
                schema=GeneralChatReply,
                agent="general_chat",
                temperature=0.2,
                max_output_tokens=MAX_GENERAL_CHAT_TOKENS,
            )
        except PipelineError as error:
            logger.warning("Text chat provider unavailable (%s). Using local help.", error.code)
    return explain_locally(payload.message)


def ask_meal(
    report: AnalysisResponse, payload: MealChatQuestion, config: Settings
) -> MealChatReply:
    selection = None
    if not config.mock_mode:
        system, prompt = render_prompt(
            "meal-chat",
            components=[
                {"ord": part.ord, "name": part.display_label} for part in report.components
            ],
            message=payload.message,
            focus=payload.focus.model_dump() if payload.focus else None,
        )
        try:
            selection = get_provider(config).structured(
                images=[],
                system=system,
                user=prompt,
                schema=ChatSelection,
                agent="meal_chat",
                temperature=0.0,
                max_output_tokens=MAX_MEAL_CHAT_TOKENS,
            )
        except PipelineError as error:
            logger.warning(
                "Meal chat provider unavailable (%s). Using local selection.", error.code
            )
    return answer_meal(report, selection or select_locally(payload, report), payload.focus)
