"""Render checked-in, versioned prompts for structured provider calls."""

from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, StrictUndefined

from app.core.constants import (
    GENERAL_CHAT_PROMPT_VERSION,
    MEAL_CHAT_PROMPT_VERSION,
    PROMPT_VERSION,
    RECOMMEND_PROMPT_VERSION,
)

VERSIONS = {
    "perception": PROMPT_VERSION.split("@", 1)[1],
    "verify": "v1.0.1",
    "estimate": "v1.0.0",
    "recommend": RECOMMEND_PROMPT_VERSION.split("@", 1)[1],
    "meal-chat": MEAL_CHAT_PROMPT_VERSION.split("@", 1)[1],
    "general-chat": GENERAL_CHAT_PROMPT_VERSION.split("@", 1)[1],
}
ENV = Environment(undefined=StrictUndefined, autoescape=False)


@lru_cache(maxsize=None)
def _read_prompt(name: str) -> tuple[str, str]:
    path = Path(__file__).parent / name / f"{VERSIONS[name]}.jinja"
    system, user = path.read_text(encoding="utf-8").split("\n---\n", maxsplit=1)
    return system.strip(), user.strip()


def render_prompt(name: str, **context: object) -> tuple[str, str]:
    system, user = _read_prompt(name)
    return system, ENV.from_string(user).render(**context)
