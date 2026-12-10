"""Install verified source rows and explicitly labelled portion priors in SQLite."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from app.core.nutrition import kj_to_kcal
from app.rag.catalog import (
    CATALOG_DIR,
    CATALOG_RECIPE,
    CATALOG_VISIBLE,
    NUTRIENT_DEFINITIONS,
    SOURCE_URLS,
    FoodSeed,
    read_catalog,
)

SOURCES = (
    (
        "IFCT2017",
        "Indian Food Composition Tables",
        "2017",
        SOURCE_URLS["IFCT2017"],
        "Selected published facts",
        10,
    ),
    (
        "USDA_FDC",
        "USDA FoodData Central",
        "SR Legacy 2018 / FNDDS 2021–2023",
        SOURCE_URLS["USDA_FDC"],
        "Public domain",
        20,
    ),
    ("CUSTOM", "User custom foods", None, None, None, 30),
)

# Geometry defaults are design priors until the weighed validation set is collected.
# food class, density (g/ml), heap, shape, fill, minimum and maximum mass (g).
PORTION_MODELS = (
    ("cereal_cooked", 0.85, 0.28, 0.75, 0.72, 25, 550),
    ("bread", 0.55, 0.12, 1, 0.78, 10, 260),
    ("dal", 1.0, 0.28, 0.80, 0.78, 20, 450),
    ("gravy", 0.95, 0.28, 0.80, 0.72, 20, 500),
    ("vegetable_cooked", 0.65, 0.28, 0.75, 0.65, 15, 400),
    ("vegetable_raw", 0.40, 0.28, 0.75, 0.62, 10, 300),
    ("composite_cooked", 0.80, 0.28, 0.75, 0.72, 35, 650),
    ("dairy", 1.02, 0.28, 0.75, 0.72, 10, 350),
    ("fruit", 0.78, 0.28, 0.75, 0.68, 20, 350),
    ("meat", 1.03, 0.28, 0.75, 0.65, 20, 400),
    ("pulse", 0.88, 0.28, 0.75, 0.68, 15, 400),
    ("fried", 0.70, 0.28, 0.75, 0.66, 8, 320),
    ("liquid", 1.00, 0.28, 0.85, 0.78, 20, 700),
    ("oil", 0.92, 0.12, 1, 0.76, 2, 60),
    ("other", 0.70, 0.28, 0.75, 0.70, 5, 400),
)
PORTION_SOURCE_NOTE = "Initial geometry prior; no weighed calibration is available."

# Single visible serving defaults for foods where the first USDA measure is a cup,
# condiment spoon, or package measure unsuitable as a starting serving.
PORTION_DEFAULTS = {
    "rice_cooked": 150,
    "rice_brown_cooked": 150,
    "roti": 45,
    "dal": 120,
    "sambar": 120,
    "lentil_curry": 120,
    "lentils_boiled": 120,
    "chicken_curry": 110,
    "vegetable_curry": 100,
    "palak_paneer": 120,
    "naan": 88,
    "dosa": 85,
    "idli": 38,
    "dosa_filled": 267,
    "samosa": 100,
    "egg_boiled": 50,
    "banana_raw": 118,
    "apple_raw": 182,
    "plain_yogurt": 105,
    "paneer_ifct": 80,
    "ghee": 5,
    "canola_oil": 4.5,
    "sugar": 4.2,
    "black_tea": 150,
    "milk_tea": 150,
    "sour_cucumber_pickle": 10,
    "chicken_roasted": 100,
    "chicken_fried": 86,
}


def portion_class(category: str, physical_state: str, canonical_name: str) -> str:
    if category in {"bread", "oil"}:
        return category
    if physical_state in {"liquid", "fried"}:
        return physical_state
    if physical_state == "gravy":
        return "dal" if canonical_name in {"dal", "sambar", "lentil_curry"} else "gravy"
    if category in {"cereal", "composite"} and physical_state == "cooked":
        return f"{category}_cooked"
    if category == "vegetable" and physical_state in {"raw", "cooked"}:
        return f"vegetable_{physical_state}"
    if category in {"dairy", "fruit", "meat", "pulse"}:
        return category
    return "other"


def nutrient_note(row: FoodSeed, code: str) -> str:
    if code == "energy_kcal" and row.source == "IFCT2017":
        return f"{row.note} Energy converted from kJ by dividing by 4.184."
    if code == "carb_g" and row.source == "IFCT2017":
        return f"{row.note} Available carbohydrate by difference."
    if code == "carb_g" and row.source == "USDA_FDC":
        return f"{row.note} Total carbohydrate by difference."
    return row.note


def seed(conn: sqlite3.Connection, directory: Path = CATALOG_DIR) -> None:
    rows = read_catalog(directory)
    density = {definition[0]: definition[1] for definition in PORTION_MODELS}
    with conn:
        conn.executemany(
            """INSERT INTO source(code,name,version,url,license,priority) VALUES (?,?,?,?,?,?)
            ON CONFLICT(code) DO UPDATE SET name=excluded.name, version=excluded.version,
                url=excluded.url, license=excluded.license, priority=excluded.priority""",
            SOURCES,
        )
        conn.executemany(
            "INSERT INTO nutrient(code,name,unit,kind) VALUES(?,?,?,?) ON CONFLICT(code) DO NOTHING",
            NUTRIENT_DEFINITIONS,
        )
        conn.executemany(
            """INSERT INTO portion_model(food_class,density_g_ml,heap_k,shape_factor,
                fill_factor,mass_min_g,mass_max_g,source_note) VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(food_class) DO NOTHING""",
            [(*definition, PORTION_SOURCE_NOTE) for definition in PORTION_MODELS],
        )
        sources = {
            code: identifier for identifier, code in conn.execute("SELECT id,code FROM source")
        }
        nutrient_ids = {
            code: identifier for identifier, code in conn.execute("SELECT id,code FROM nutrient")
        }
        food_ids = {}
        for row in rows:
            source_id = sources[row.source]
            default_g = PORTION_DEFAULTS.get(
                row.canonical_name, row.measures[0].weight_g if row.measures else None
            )
            class_name = portion_class(row.category, row.physical_state, row.canonical_name)
            marker = CATALOG_RECIPE if row.recipe_only else CATALOG_VISIBLE
            identifier = conn.execute(
                """INSERT INTO food(source_id,source_ref,canonical_name,display_name,category,
                    physical_state,is_composite,is_preferred,default_portion_g,density_g_ml,notes)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(source_id,source_ref) DO UPDATE SET
                    canonical_name=excluded.canonical_name, display_name=excluded.display_name,
                    category=excluded.category, physical_state=excluded.physical_state,
                    is_composite=excluded.is_composite, is_preferred=excluded.is_preferred,
                    default_portion_g=excluded.default_portion_g, density_g_ml=excluded.density_g_ml,
                    notes=excluded.notes RETURNING id""",
                (
                    source_id,
                    row.source_ref,
                    row.canonical_name,
                    row.display_name,
                    row.category,
                    row.physical_state,
                    row.is_composite,
                    row.source == "IFCT2017",
                    default_g,
                    None if row.recipe_only else density[class_name],
                    f"{marker}{row.note}",
                ),
            ).fetchone()[0]
            food_ids[(row.source, row.source_ref)] = identifier
            conn.executemany(
                "INSERT OR IGNORE INTO food_alias(food_id,alias) VALUES(?,?)",
                [(identifier, alias) for alias in row.aliases],
            )
            per_100g = dict(row.nutrients)
            if row.source == "IFCT2017":
                per_100g["energy_kcal"] = kj_to_kcal(per_100g.pop("energy_kj"))
            conn.executemany(
                """INSERT INTO food_nutrient(food_id,nutrient_id,amount_per_100g,note) VALUES(?,?,?,?)
                ON CONFLICT(food_id,nutrient_id) DO UPDATE SET amount_per_100g=excluded.amount_per_100g,
                    note=excluded.note""",
                [
                    (identifier, nutrient_ids[code], amount, nutrient_note(row, code))
                    for code, amount in per_100g.items()
                ],
            )
            conn.executemany(
                """INSERT INTO household_measure(food_id,label,volume_ml,weight_g) SELECT ?,?,?,?
                WHERE NOT EXISTS(SELECT 1 FROM household_measure WHERE food_id=? AND label=? AND weight_g=?)""",
                [
                    (
                        identifier,
                        measure.label,
                        measure.volume_ml,
                        measure.weight_g,
                        identifier,
                        measure.label,
                        measure.weight_g,
                    )
                    for measure in row.measures
                ],
            )

        conn.executemany(
            """INSERT INTO dish_recipe(dish_food_id,component_food_id,fraction,basis) VALUES (?,?,?,?)
            ON CONFLICT(dish_food_id,component_food_id) DO UPDATE SET fraction=excluded.fraction,basis=excluded.basis""",
            [
                (
                    food_ids[(row.source, row.source_ref)],
                    food_ids[(row.source, ingredient)],
                    fraction,
                    f"USDA FNDDS 2021–2023 FDC {row.source_ref} ingredient input weights (not cooked yield)",
                )
                for row in rows
                for ingredient, fraction in row.recipe.items()
            ],
        )
