"""Rebuild the offline USDA subset from the official FoodData Central archives."""

from __future__ import annotations

import argparse
import csv
import io
import json
from collections import defaultdict
from pathlib import Path
from typing import Any
from zipfile import ZipFile

DEFAULT_OUTPUT = Path("data/kb/2026.11.1/usda.json")

# FoodData Central identifiers are used here, rather than legacy NDB/food codes.
# Overrides describe our matching vocabulary, not edits to the source nutrients.
SR_ROWS = {
    169757: (
        "rice_cooked",
        "White rice, cooked",
        "cereal",
        "cooked",
        "rice|steamed rice|cooked rice|cooked white rice|white rice|annam|chawal|steamed white rice|boiled rice|basmati rice",
    ),
    169704: (
        "rice_brown_cooked",
        "Brown rice, cooked",
        "cereal",
        "cooked",
        "brown rice|cooked brown rice|steamed brown rice",
    ),
    171844: (
        "roti",
        "Chapati or roti, plain",
        "bread",
        "cooked",
        "chapati|chapathi|chapattis|roti|rotis|fulka|phulka|flatbread|wheat roti|whole wheat chapati",
    ),
    172421: (
        "lentils_boiled",
        "Lentils, boiled",
        "pulse",
        "cooked",
        "boiled lentils|cooked lentils|lentils",
    ),
    172437: (
        "pigeon_peas_cooked",
        "Pigeon peas, boiled",
        "pulse",
        "cooked",
        "toor dal|arhar dal|cooked pigeon peas|cooked red gram|boiled toor dal",
    ),
    173757: (
        "chickpeas_boiled",
        "Chickpeas, boiled",
        "pulse",
        "cooked",
        "chickpeas|garbanzo beans|boiled chana|kabuli chana",
    ),
    174257: (
        "mung_beans_cooked",
        "Mung beans, boiled",
        "pulse",
        "cooked",
        "moong dal|mung beans|boiled moong",
    ),
    173424: (
        "egg_boiled",
        "Egg, hard-boiled",
        "meat",
        "cooked",
        "boiled egg|egg|eggs|hard boiled egg|hardboiled egg|anda|boiled eggs",
    ),
    171477: (
        "chicken_roasted",
        "Chicken breast, roasted",
        "meat",
        "cooked",
        "chicken|roast chicken|roasted chicken|cooked chicken|chicken breast",
    ),
    171078: (
        "chicken_fried",
        "Chicken breast, fried",
        "meat",
        "fried",
        "fried chicken|chicken|fried chicken breast",
    ),
    175177: (
        "tilapia_cooked",
        "Tilapia, cooked",
        "meat",
        "cooked",
        "tilapia|grilled tilapia|cooked tilapia",
    ),
    170438: (
        "potato_boiled",
        "Potato, boiled",
        "vegetable",
        "cooked",
        "potato|boiled potato|boiled potatoes|aloo|cooked potatoes",
    ),
    170394: (
        "carrot_boiled",
        "Carrots, boiled",
        "vegetable",
        "cooked",
        "carrot|carrots|cooked carrot|boiled carrots",
    ),
    170397: (
        "cauliflower_boiled",
        "Cauliflower, boiled",
        "vegetable",
        "cooked",
        "cauliflower|boiled cauliflower|cooked cauliflower|gobi",
    ),
    170420: (
        "green_peas_cooked",
        "Green peas, boiled",
        "vegetable",
        "cooked",
        "peas|green peas|boiled peas|matar",
    ),
    168463: (
        "spinach_cooked",
        "Spinach, boiled",
        "vegetable",
        "cooked",
        "spinach|cooked spinach|boiled spinach|palak",
    ),
    168409: (
        "cucumber_raw",
        "Cucumber, raw",
        "vegetable",
        "raw",
        "cucumber|sliced cucumber|raw cucumber|kheera",
    ),
    171688: ("apple_raw", "Apple, raw with skin", "fruit", "raw", "apple|raw apple|apple slices"),
    173944: (
        "banana_raw",
        "Banana, raw",
        "fruit",
        "raw",
        "banana|bananas|raw banana|ripe banana|arati pandu",
    ),
    171284: (
        "plain_yogurt",
        "Yogurt, plain, whole milk",
        "dairy",
        "raw",
        "curd|yogurt|yoghurt|dahi|plain yogurt|plain curd|perugu",
    ),
    171265: (
        "milk_whole",
        "Milk, whole",
        "dairy",
        "liquid",
        "milk|whole milk|full fat milk|pal|paalu",
    ),
    173412: (
        "ghee",
        "Ghee (butter oil)",
        "oil",
        "liquid",
        "ghee|clarified butter|butter oil|neyyi",
    ),
    172336: ("canola_oil", "Canola oil", "oil", "liquid", "canola oil|rapeseed oil"),
    169655: ("sugar", "Sugar, granulated", "other", "raw", "sugar|granulated sugar|white sugar"),
    169379: (
        "sour_cucumber_pickle",
        "Cucumber pickle, sour",
        "vegetable",
        "raw",
        "cucumber pickle|sour cucumber pickle",
    ),
}

SURVEY_ROWS = {
    2705740: ("paneer", "Paneer", "dairy", "raw", "paneer|fresh paneer|raw paneer"),
    2706437: (
        "chicken_curry",
        "Chicken curry",
        "composite",
        "gravy",
        "chicken curry|chicken gravy|murgh curry",
    ),
    2706490: (
        "meat_biryani",
        "Biryani with meat",
        "composite",
        "cooked",
        "meat biryani|biryani with meat|mutton biryani",
    ),
    2706538: (
        "chicken_biryani",
        "Chicken biryani",
        "composite",
        "cooked",
        "chicken biryani|biryani with chicken|chicken biriyani",
    ),
    2707427: (
        "dal",
        "Dal",
        "composite",
        "gravy",
        "dal|dhal|daal|toor dal|dal fry|dal tadka|lentil stew|pappu|yellow dal|lentil dal",
    ),
    2707429: (
        "papad",
        "Papad, grilled or broiled",
        "other",
        "cooked",
        "papad|pappad|papadum|poppadom|roasted papad|appadam",
    ),
    2707430: (
        "sambar",
        "Sambar, vegetable stew",
        "composite",
        "gravy",
        "sambar|sambhar|sambaar|sambar stew",
    ),
    2707431: ("lentil_curry", "Lentil curry", "composite", "gravy", "lentil curry|lentil gravy"),
    2707613: ("naan", "Naan", "bread", "cooked", "naan|naan bread|plain naan"),
    2707715: ("paratha", "Paratha", "bread", "fried", "paratha|parotta|plain paratha"),
    2708346: ("idli", "Idli", "cereal", "cooked", "idli|idlis|idly|steamed idli|steamed rice cake"),
    2708347: ("dosa", "Dosa, plain", "cereal", "cooked", "dosa|dosai|plain dosa|rice crepe"),
    2708730: ("samosa", "Samosa", "composite", "fried", "samosa|samosas|fried samosa"),
    2708985: (
        "vegetable_biryani",
        "Vegetable biryani",
        "composite",
        "cooked",
        "vegetable biryani|veg biryani|biryani with vegetables|vegetable biriyani",
    ),
    2709128: ("upma", "Upma", "composite", "cooked", "upma|uppuma|rava upma|semolina upma"),
    2709129: (
        "dosa_filled",
        "Dosa with filling",
        "composite",
        "cooked",
        "dosa with filling|masala dosa|stuffed dosa",
    ),
    2709631: (
        "palak_paneer",
        "Palak paneer",
        "composite",
        "gravy",
        "palak paneer|spinach paneer|saag paneer",
    ),
    2710066: ("pakora", "Pakora", "composite", "fried", "pakora|pakoras|pakoda|bhajiya"),
    2710067: (
        "vegetable_curry",
        "Vegetable curry",
        "composite",
        "gravy",
        "vegetable curry|mixed vegetable curry|mixed veg curry|mixed veg gravy|veg curry",
    ),
    2710506: ("milk_tea", "Tea, hot, with milk", "other", "liquid", "milk tea|chai|tea with milk"),
    2710488: (
        "black_tea",
        "Black tea, hot",
        "other",
        "liquid",
        "black tea|plain black tea|unsweetened black tea",
    ),
}

NUTRIENTS = {
    1008: "energy_kcal",
    1003: "protein_g",
    1005: "carb_g",
    1004: "fat_g",
    1079: "fibre_g",
    2000: "sugar_g",
    1093: "sodium_mg",
}


def read_csv(archive: ZipFile, table: str) -> list[dict[str, str]]:
    member = next(name for name in archive.namelist() if name.endswith(f"/{table}.csv"))
    with io.TextIOWrapper(archive.open(member), encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def curated_record(
    food_id: int,
    official_name: str,
    spec: tuple[str, str, str, str, str] | None,
    dataset: str,
    nutrients: dict[str, float],
) -> dict[str, Any]:
    if spec is None:
        spec = (f"reference_{food_id}", official_name, "other", "any", "")
    canonical, display, category, state, aliases = spec
    return {
        "source": "USDA_FDC",
        "source_ref": str(food_id),
        "canonical_name": canonical,
        "display_name": display,
        "category": category,
        "physical_state": state,
        "aliases": aliases.split("|") if aliases else [],
        "is_composite": category == "composite",
        "recipe_only": not aliases,
        "note": f"USDA FoodData Central, {dataset}. {official_name}",
        "nutrients": nutrients,
    }


def build_subset(sr_archive: Path, survey_archive: Path) -> list[dict[str, Any]]:
    with ZipFile(sr_archive) as sr:
        sr_food = {int(row["fdc_id"]): row for row in read_csv(sr, "food")}
        ndb_ids = {
            int(row["NDB_number"]): int(row["fdc_id"]) for row in read_csv(sr, "sr_legacy_food")
        }
        raw_values = read_csv(sr, "food_nutrient")
        raw_portions = read_csv(sr, "food_portion")
        measures = {row["id"]: row["name"] for row in read_csv(sr, "measure_unit")}
    with ZipFile(survey_archive) as fndds:
        survey_rows = json.loads(fndds.read("surveyDownload.json"))["SurveyFoods"]
    survey_food = {row["fdcId"]: row for row in survey_rows}
    survey_ids = {int(row["foodCode"]): row["fdcId"] for row in survey_rows}

    survey_selected = set(SURVEY_ROWS)
    sr_selected = set(SR_ROWS)
    recipes: dict[int, dict[int, float]] = {}
    for food_id, spec in SURVEY_ROWS.items():
        if spec[2] != "composite":
            continue
        ingredients: dict[int, float] = defaultdict(float)
        for item in survey_food[food_id]["inputFoods"]:
            if not item.get("ingredientWeight"):
                continue
            code = item["ingredientCode"]
            if code in survey_ids:
                ingredient_id = survey_ids[code]
                survey_selected.add(ingredient_id)
            else:
                ingredient_id = ndb_ids.get(code)
                if ingredient_id is None:
                    break
                sr_selected.add(ingredient_id)
            ingredients[ingredient_id] += item["ingredientWeight"]
        else:
            total = sum(ingredients.values())
            if total and food_id not in ingredients:
                recipes[food_id] = {key: weight / total for key, weight in ingredients.items()}

    sr_nutrients: dict[int, dict[str, float]] = defaultdict(dict)
    for row in raw_values:
        food_id = int(row["fdc_id"])
        code = NUTRIENTS.get(int(row["nutrient_id"]))
        if food_id in sr_selected and code and row["amount"] != "":
            values = sr_nutrients[food_id]
            value = float(row["amount"])
            if code in values and values[code] != value:
                raise ValueError(f"Conflicting USDA values for {food_id} / {code}")
            values[code] = value

    sr_portions: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in raw_portions:
        food_id = int(item["fdc_id"])
        if food_id not in SR_ROWS or not item["gram_weight"]:
            continue
        measure = measures[item["measure_unit_id"]]
        quantity = item["amount"].removesuffix(".0")
        modifier = item["modifier"]
        label = item["portion_description"] or " ".join(
            part
            for part in (quantity, measure if measure != "undetermined" else "", modifier)
            if part
        )
        if label:
            sr_portions[food_id].append({"label": label, "weight_g": float(item["gram_weight"])})

    records: list[dict[str, Any]] = []
    for food_id in sorted(sr_selected):
        record = curated_record(
            food_id,
            sr_food[food_id]["description"],
            SR_ROWS.get(food_id),
            "SR Legacy, April 2018",
            sr_nutrients[food_id],
        )
        if food_id in sr_portions:
            record["measures"] = sr_portions[food_id]
        records.append(record)

    for food_id in sorted(survey_selected):
        item = survey_food[food_id]
        nutrients = {
            NUTRIENTS[amount["nutrient"]["id"]]: amount["amount"]
            for amount in item["foodNutrients"]
            if amount["nutrient"]["id"] in NUTRIENTS and amount.get("amount") is not None
        }
        record = curated_record(
            food_id, item["description"], SURVEY_ROWS.get(food_id), "FNDDS 2021–2023", nutrients
        )
        if food_id in SURVEY_ROWS:
            record["measures"] = [
                {"label": p["portionDescription"], "weight_g": p["gramWeight"]}
                for p in item["foodPortions"]
                if p.get("gramWeight")
                and p.get("portionDescription") not in (None, "", "Quantity not specified")
            ]
        if food_id in recipes:
            record["recipe"] = {str(key): value for key, value in sorted(recipes[food_id].items())}
        records.append(record)
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sr", required=True, type=Path, help="April 2018 SR Legacy CSV ZIP")
    parser.add_argument("--fndds", required=True, type=Path, help="FNDDS 2021–2023 JSON ZIP")
    parser.add_argument("--out", default=DEFAULT_OUTPUT, type=Path)
    args = parser.parse_args()
    records = build_subset(args.sr, args.fndds)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"Wrote {len(records)} USDA records to {args.out}")


if __name__ == "__main__":
    main()
