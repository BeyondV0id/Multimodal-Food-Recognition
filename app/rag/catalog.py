"""Load and verify the versioned food facts bundled with the application."""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.constants import DEFAULT_KB_VERSION

CATALOG_VERSION = DEFAULT_KB_VERSION
CATALOG_DIR = Path(__file__).resolve().parents[2] / "data" / "kb" / CATALOG_VERSION
CATALOG_VISIBLE = f"KB:{CATALOG_VERSION}:visible:"
CATALOG_RECIPE = f"KB:{CATALOG_VERSION}:recipe:"

SOURCE_URLS = {
    "IFCT2017": "https://www.nin.res.in/ebooks/IFCT2017_16122024.pdf",
    "USDA_FDC": "https://fdc.nal.usda.gov/download-datasets/",
}

FoodState = Literal["raw", "cooked", "fried", "gravy", "liquid", "mixed", "any"]
FoodSource = Literal["IFCT2017", "USDA_FDC", "CUSTOM"]

NUTRIENT_DEFINITIONS = (
    ("energy_kcal", "Energy", "kcal", "macro"),
    ("protein_g", "Protein", "g", "macro"),
    ("carb_g", "Carbohydrate", "g", "macro"),
    ("fat_g", "Total lipid", "g", "macro"),
    ("fibre_g", "Dietary fibre", "g", "macro"),
    ("sugar_g", "Total sugars", "g", "macro"),
    ("sodium_mg", "Sodium", "mg", "micro"),
)
CANONICAL_NUTRIENTS = frozenset(item[0] for item in NUTRIENT_DEFINITIONS)


class MeasureSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1)
    weight_g: float = Field(gt=0, allow_inf_nan=False)
    volume_ml: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class FoodSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: FoodSource
    source_ref: str = Field(min_length=1)
    canonical_name: str = Field(pattern=r"^[a-z0-9_]+$")
    display_name: str = Field(min_length=1)
    category: str = Field(min_length=1)
    physical_state: FoodState
    aliases: list[str]
    is_composite: bool = False
    recipe_only: bool = False
    note: str = Field(min_length=1)
    nutrients: dict[str, float | None]
    measures: list[MeasureSeed] = Field(default_factory=list)
    recipe: dict[str, float] = Field(default_factory=dict)


def read_catalog(directory: Path = CATALOG_DIR) -> list[FoodSeed]:
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest["kb_version"] != CATALOG_VERSION:
        raise ValueError("The knowledge base version does not match this application")

    rows: list[FoodSeed] = []
    for filename in ("ifct.json", "usda.json"):
        payload = (directory / filename).read_text(encoding="utf-8").encode("utf-8")
        summary = manifest["files"][filename]
        if hashlib.sha256(payload).hexdigest() != summary["sha256"]:
            raise ValueError(f"Knowledge base checksum mismatch: {filename}")
        records = [FoodSeed.model_validate(row) for row in json.loads(payload)]
        if len(records) != summary["records"]:
            raise ValueError(f"Unexpected number of knowledge base rows: {filename}")
        rows.extend(records)

    refs = {(row.source, row.source_ref) for row in rows}
    if len(refs) != len(rows):
        raise ValueError("Duplicate knowledge base source reference")
    for row in rows:
        for code, value in row.nutrients.items():
            if code not in CANONICAL_NUTRIENTS and code != "energy_kj":
                raise ValueError(f"Unexpected nutrient {code} for {row.source_ref}")
            if value is not None and (not math.isfinite(value) or value < 0):
                raise ValueError(f"Invalid nutrient {code} for {row.source_ref}")
        if row.source == "IFCT2017":
            if not re.fullmatch(r"[A-Z][0-9]{3}", row.source_ref) or "printed p. " not in row.note:
                raise ValueError(f"IFCT row lacks a food code or a printed page: {row.source_ref}")
            if "energy_kj" not in row.nutrients or "energy_kcal" in row.nutrients:
                raise ValueError(f"IFCT energy must be in kJ: {row.source_ref}")
        elif not row.source_ref.isdecimal() or "energy_kj" in row.nutrients:
            raise ValueError(f"USDA row lacks a numeric FDC ID or uses kJ: {row.source_ref}")
        if not row.recipe_only and (
            not row.aliases or not any(v is not None for v in row.nutrients.values())
        ):
            raise ValueError(
                f"Visible food has no searchable identity or nutrition: {row.source_ref}"
            )
        if row.recipe and (
            not row.is_composite
            or row.source_ref in row.recipe
            or any((row.source, ref) not in refs for ref in row.recipe)
            or any(not 0 < weight <= 1 for weight in row.recipe.values())
            or not math.isclose(sum(row.recipe.values()), 1.0, abs_tol=1e-9)
        ):
            raise ValueError(f"Invalid ingredient references or fractions for {row.source_ref}")
    return rows
