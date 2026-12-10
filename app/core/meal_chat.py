"""Answer meal questions from the saved analysis report."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import (
    MAX_COMPONENTS,
    MAX_GENERAL_CHAT_ANSWER_LENGTH,
    MAX_GENERAL_CHAT_HISTORY,
    MAX_MEAL_CHAT_MESSAGE_LENGTH,
)
from app.core.schemas import AnalysisResponse, ComponentResult

Metric = Literal["all", "kcal", "protein_g", "carb_g", "fat_g", "fibre_g", "mass_g"]
Intent = Literal[
    "summary", "value", "highest", "lowest", "source", "uncertainty", "correction", "unsupported"
]

_NAMES: dict[Metric, tuple[str, ...]] = {
    "kcal": ("calories", "calorie", "kcal", "energy"),
    "protein_g": ("protein",),
    "carb_g": ("carbohydrates", "carbs", "carb"),
    "fat_g": ("fat",),
    "fibre_g": ("fibre", "fiber"),
    "mass_g": ("portion", "portions", "weight", "weigh", "grams"),
    "all": ("nutrition", "nutrients", "macros"),
}
_ALL_NUTRIENTS: tuple[Metric, ...] = ("kcal", "protein_g", "carb_g", "fat_g", "fibre_g")
_HELP = "Ask about the foods, portions, calories, nutrients, or estimate sources in this report."


class ChatFocus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    component_ords: list[Annotated[int, Field(ge=0)]] = Field(
        default_factory=list, max_length=MAX_COMPONENTS
    )
    metric: Metric = "all"


class ChatSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Intent
    focus: ChatFocus


class MealChatQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: str = Field(min_length=1, max_length=MAX_MEAL_CHAT_MESSAGE_LENGTH)
    focus: ChatFocus | None = None


class MealChatReply(BaseModel):
    answer: str
    focus: ChatFocus


class GeneralChatReply(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    answer: str = Field(min_length=1, max_length=MAX_GENERAL_CHAT_ANSWER_LENGTH)


class ChatExchange(GeneralChatReply):
    question: str = Field(min_length=1, max_length=MAX_MEAL_CHAT_MESSAGE_LENGTH)


class GeneralChatQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: str = Field(min_length=1, max_length=MAX_MEAL_CHAT_MESSAGE_LENGTH)
    history: list[ChatExchange] = Field(default_factory=list, max_length=MAX_GENERAL_CHAT_HISTORY)


def explain_locally(message: str) -> GeneralChatReply:
    text = _words(message)
    if re.search(r"\b(depth|height|weight|portion|volume)\b", text):
        answer = (
            "A photo shows the shape of the food but does not measure depth. "
            "The database-backed method can use a visible plate or spoon for scale, then "
            "estimate volume and use food density to estimate the portion weight."
        )
    elif re.search(r"\b(calorie|calories|nutrient|nutrients|database)\b", text):
        answer = (
            "The database-backed method identifies a food, looks up its nutrients per "
            "100 grams, and scales the values to the estimated portion. "
            "The direct vision method estimates portions and nutrients from the photo."
        )
    else:
        answer = (
            "You can chat here without a photo. Ask how the app estimates portions or "
            "calories, or open a chat with a meal report to discuss that meal."
        )
    return GeneralChatReply(answer=answer)


def _words(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", text.casefold()))


def _contains(text: str, words: str) -> bool:
    return bool(words) and f" {words} " in f" {text} "


def _mentioned_components(text: str, components: Sequence[ComponentResult]) -> list[int]:
    matches = [
        (name, part.ord)
        for part in components
        for label in (part.label, part.display_label, part.food.name if part.food else "")
        if _contains(text, name := _words(label))
    ]
    if matches:
        return list(dict.fromkeys(ordinal for _, ordinal in matches))
    labels = [
        (part.ord, set(_words(part.display_label).split()) & set(text.split()))
        for part in components
    ]
    common = {"a", "and", "fat", "food", "in", "of", "on", "or", "the", "with"}
    return [ordinal for ordinal, words in labels if words - common]


def select_locally(payload: MealChatQuestion, report: AnalysisResponse) -> ChatSelection:
    text = _words(payload.message)
    previous = payload.focus or ChatFocus()
    metric = next(
        (key for key, names in _NAMES.items() if any(_contains(text, name) for name in names)),
        previous.metric,
    )
    explicit_metric = any(_contains(text, word) for names in _NAMES.values() for word in names)
    ords = _mentioned_components(text, report.components)
    follows = text.startswith(("and ", "what about ", "how about ")) or any(
        _contains(text, word) for word in ("it", "that", "those", "this food")
    )
    whole_meal = any(_contains(text, word) for word in ("meal", "whole plate", "total"))
    focus = ChatFocus(
        component_ords=ords or (previous.component_ords if follows and not whole_meal else []),
        metric=metric,
    )
    intent: Intent = "unsupported"
    if re.search(r"\b(correct|change|replace|remove|edit|actually|mistook)\b", text):
        intent = "correction"
    elif re.search(r"\b(depth|height)\b", text):
        intent = "source"
        focus.metric = "mass_g"
    elif re.search(r"\b(most|highest|least|lowest)\b", text):
        intent = "lowest" if re.search(r"\b(least|lowest)\b", text) else "highest"
    elif re.search(r"\b(source|sources|database|calculated|calculate|why|come from)\b", text):
        intent = "source"
    elif re.search(r"\b(confident|confidence|accurate|accuracy|range|reliable|sure)\b", text):
        intent = "uncertainty"
    elif re.search(r"\b(what foods|what is on|what s on|list|summarize|summary)\b", text):
        intent = "summary"
    elif explicit_metric or ords or (follows and previous.component_ords):
        intent = "value"
    return ChatSelection(intent=intent, focus=focus)


def _amount(metric: Metric, report: AnalysisResponse, part: ComponentResult | None) -> float | None:
    if metric == "mass_g":
        return part.mass_g if part is not None else None
    if part is None and metric == "kcal" and report.meal.kcal_p50 is not None:
        return report.meal.kcal_p50
    nutrients = part.nutrients if part is not None else report.meal.totals
    return nutrients.model_dump().get(metric)


def _quantity(value: float, metric: Metric) -> str:
    return f"{value:,.1f}".removesuffix(".0") + (" kcal" if metric == "kcal" else " g")


def _values(report: AnalysisResponse, part: ComponentResult | None, metric: Metric) -> str:
    label = part.display_label if part else "this meal"
    if part is None and metric == "mass_g":
        return "The report gives portion weights for individual foods. Ask about a specific food."
    metrics = _ALL_NUTRIENTS if metric == "all" else (metric,)
    estimates = []
    for key in metrics:
        value = _amount(key, report, part)
        amount = _quantity(value, key) if value is not None else "not reported"
        estimates.append(f"{_NAMES[key][0]} {amount}")
    return f"Estimated for {label}: {', '.join(estimates)}."


def _sources(report: AnalysisResponse, parts: Sequence[ComponentResult], focus: ChatFocus) -> str:
    if focus.metric == "mass_g":
        lines = []
        for part in parts or report.components:
            if part.portion is not None:
                method = {
                    "anchor_area_volume": "visible area, estimated height, and food density",
                    "household_prior": "a typical serving adjusted to the visible portion",
                    "user_override": "a corrected portion weight",
                    "composite_recipe": "the estimated portion of a prepared dish",
                }[part.portion.method]
            elif "direct_vlm_estimate" in part.flags:
                method = "the vision model estimated the portion from the 2D photo"
            else:
                continue
            lines.append(f"{part.display_label}: {method}.")
        return "\n".join(lines) or "The report has no source for the portion weight."
    ords = set(focus.component_ords)
    rows = [
        row
        for row in report.provenance
        if (not ords or row.component_ord in ords)
        and (focus.metric == "all" or row.nutrient == focus.metric)
    ]
    sources = list(
        dict.fromkeys(
            f"Vision model ({row.source_ref})"
            if row.source == "VLM_DIRECT"
            else f"{row.source} ({row.source_ref})"
            for row in rows
        )
    )
    if not sources:
        return "The report has no source recorded for that estimate."
    return "Sources for this estimate: " + ", ".join(sources) + "."


def _uncertainty(report: AnalysisResponse, parts: Sequence[ComponentResult]) -> str:
    if parts:
        return "\n".join(
            f"{part.display_label}: {part.confidence_band} confidence."
            + (
                f" Estimated portion range {_quantity(part.mass_range.low, 'mass_g')} to "
                f"{_quantity(part.mass_range.high, 'mass_g')}."
                if part.mass_range
                else " The report gives no portion range."
            )
            for part in parts
        )
    low, high = report.meal.kcal_p10, report.meal.kcal_p90
    detail = (
        f"Estimated meal energy range: {_quantity(low, 'kcal')} to {_quantity(high, 'kcal')}."
        if low is not None and high is not None
        else "The report gives no range for meal energy."
    )
    return " ".join([detail, *report.limitations])


def answer_meal(
    report: AnalysisResponse, selection: ChatSelection, previous: ChatFocus | None
) -> MealChatReply:
    by_ord = {part.ord: part for part in report.components}
    prior = (
        previous
        if previous and all(ordinal in by_ord for ordinal in previous.component_ords)
        else ChatFocus()
    )
    focus = selection.focus
    if any(ordinal not in by_ord for ordinal in focus.component_ords):
        return MealChatReply(answer="Which food in the report do you mean?", focus=prior)
    parts = [by_ord[ordinal] for ordinal in dict.fromkeys(focus.component_ords)]
    match selection.intent:
        case "summary":
            foods = ", ".join(part.display_label for part in report.components)
            answer = (
                f"Foods identified: {foods}." if foods else "The report did not identify any foods."
            )
            answer += f"\n\n{_values(report, None, 'all')}"
        case "value":
            answer = (
                "\n".join(_values(report, part, focus.metric) for part in parts)
                if parts
                else _values(report, None, focus.metric)
            )
        case "highest" | "lowest":
            metric = "kcal" if focus.metric == "all" else focus.metric
            ranked = [
                (value, part)
                for part in parts or report.components
                if (value := _amount(metric, report, part)) is not None
            ]
            if ranked:
                choose = max if selection.intent == "highest" else min
                _, winner = choose(ranked, key=lambda entry: entry[0])
                answer = f"{winner.display_label} had the {selection.intent} reported {_NAMES[metric][0]}. "
                answer += _values(report, winner, metric)
                focus = ChatFocus(component_ords=[winner.ord], metric=metric)
            else:
                answer = f"The report has no {_NAMES[metric][0]} values for those foods."
        case "source":
            answer = _sources(report, parts, focus)
        case "uncertainty":
            answer = _uncertainty(report, parts)
        case "correction":
            answer = "Use Edit beside the food in Components to update its name or portion weight."
            focus = prior
        case "unsupported":
            answer = _HELP
            focus = prior
    return MealChatReply(answer=answer, focus=focus)
