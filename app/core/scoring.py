"""Pure profile-target and meal-score arithmetic. No I/O, no model calls.

Every number in the account dashboard is produced here so the React layer
only renders fields and never computes nutrition itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

TARGETS_VERSION = "mifflin-1"
ACTIVITY_FACTORS = {
    "sedentary": 1.2,
    "light": 1.375,
    "moderate": 1.55,
    "active": 1.725,
    "very_active": 1.9,
}
GOALS = {"lose", "maintain", "gain"}
SEXES = {"female", "male", "other"}
DIET_PATTERNS = {"omnivore", "vegetarian", "vegan", "eggetarian", "pescatarian"}
MIN_KCAL_BY_SEX = {"female": 1200.0, "other": 1200.0, "male": 1500.0}
PROTEIN_PER_KG = {"lose": 1.6, "maintain": 1.2, "gain": 1.6}


@dataclass(frozen=True)
class ProfileInputs:
    sex: str
    birth_year: int
    height_cm: float
    weight_kg: float
    activity_level: str
    goal: str


@dataclass(frozen=True)
class Targets:
    kcal: float
    protein_g: float
    carb_g: float
    fat_g: float
    fibre_g: float
    bmr: float
    tdee: float
    version: str
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Totals:
    kcal: float | None = None
    protein_g: float | None = None
    carb_g: float | None = None
    fat_g: float | None = None
    fibre_g: float | None = None


@dataclass(frozen=True)
class ScoreComponent:
    key: str
    label: str
    points: float
    max_points: float
    note: str


@dataclass(frozen=True)
class DayScore:
    score: float
    band: str
    components: tuple[ScoreComponent, ...]
    notes: tuple[str, ...]


def age_from(birth_year: int, today: date | None = None) -> int:
    current = (today or date.today()).year
    return max(14, min(100, current - birth_year))


def compute_targets(profile: ProfileInputs, today: date | None = None) -> Targets:
    """Mifflin-St Jeor BMR, activity factor, goal adjustment, macro targets."""
    if profile.sex not in SEXES:
        raise ValueError("sex must be female, male or other")
    if profile.activity_level not in ACTIVITY_FACTORS:
        raise ValueError("activity_level is not a known level")
    if profile.goal not in GOALS:
        raise ValueError("goal must be lose, maintain or gain")
    if not 100 <= profile.height_cm <= 250 or not 30 <= profile.weight_kg <= 300:
        raise ValueError("height or weight is outside the supported range")

    age = age_from(profile.birth_year, today)
    sex_offset = {"female": -161.0, "male": 5.0, "other": -78.0}[profile.sex]
    bmr = 10 * profile.weight_kg + 6.25 * profile.height_cm - 5 * age + sex_offset
    tdee = bmr * ACTIVITY_FACTORS[profile.activity_level]
    adjustment = {"lose": 0.85, "maintain": 1.0, "gain": 1.10}[profile.goal]
    kcal = tdee * adjustment

    notes: list[str] = []
    floor = MIN_KCAL_BY_SEX[profile.sex]
    if kcal < floor:
        kcal = floor
        notes.append(f"Energy target raised to the {int(floor)} kcal safety floor.")
    if kcal > 4000:
        kcal = 4000
        notes.append("Energy target capped at 4000 kcal; confirm the profile values.")

    protein = min(250.0, max(40.0, PROTEIN_PER_KG[profile.goal] * profile.weight_kg))
    fat = max(30.0, 0.25 * kcal / 9.0)
    carb = max(50.0, (kcal - protein * 4 - fat * 9) / 4.0)
    fibre = min(50.0, max(15.0, 14.0 * kcal / 1000.0))

    return Targets(
        kcal=round(kcal, -1),
        protein_g=round(protein),
        carb_g=round(carb),
        fat_g=round(fat),
        fibre_g=round(fibre),
        bmr=round(bmr),
        tdee=round(tdee, -1),
        version=TARGETS_VERSION,
        notes=tuple(notes),
    )


def _ratio_points(value: float | None, target: float, maximum: float) -> float:
    if value is None or target <= 0:
        return 0.0
    return maximum * min(1.0, max(0.0, value / target))


def _kcal_points(kcal: float | None, target: float) -> float:
    if kcal is None or target <= 0:
        return 0.0
    deviation = abs(kcal - target) / target
    if deviation <= 0.10:
        return 35.0
    return 35.0 * max(0.0, 1.0 - (deviation - 0.10) / 0.30)


def score_day(
    totals: Totals,
    targets: Targets,
    *,
    matched_coverage: float = 1.0,
    confidence: float = 1.0,
) -> DayScore:
    """0-100 score: energy 35, protein 25, fibre 20, balance 10, data 10."""
    components = [
        ScoreComponent(
            "energy",
            "Energy vs target",
            round(_kcal_points(totals.kcal, targets.kcal), 1),
            35.0,
            "Within 10% of the target keeps full points."
            if totals.kcal is not None
            else "No energy value was reported for these meals.",
        ),
        ScoreComponent(
            "protein",
            "Protein",
            round(_ratio_points(totals.protein_g, targets.protein_g, 25.0), 1),
            25.0,
            "Reaching the protein target earns full points.",
        ),
        ScoreComponent(
            "fibre",
            "Fibre",
            round(_ratio_points(totals.fibre_g, targets.fibre_g, 20.0), 1),
            20.0,
            "Fibre is unbounded above; the target is the full-credit point.",
        ),
    ]

    balance_points = 0.0
    protein, carb, fat = totals.protein_g, totals.carb_g, totals.fat_g
    if protein is not None and carb is not None and fat is not None:
        energy = protein * 4 + carb * 4 + fat * 9
        if energy > 0:
            share = (protein * 4 / energy, carb * 4 / energy, fat * 9 / energy)
            bands = ((0.10, 0.35), (0.45, 0.65), (0.20, 0.35))
            balance_points = (
                10.0
                * sum(
                    1.0
                    for value, (low, high) in zip(share, bands, strict=True)
                    if low <= value <= high
                )
                / 3.0
            )
    components.append(
        ScoreComponent(
            "balance",
            "Macro balance",
            round(balance_points, 1),
            10.0,
            "Protein 10-35%, carbohydrate 45-65%, fat 20-35% of energy.",
        )
    )

    data_points = 10.0 * max(0.0, min(1.0, matched_coverage)) * max(0.0, min(1.0, confidence))
    components.append(
        ScoreComponent(
            "data",
            "Estimate coverage",
            round(data_points, 1),
            10.0,
            "Low-confidence or unmatched food reduces this share.",
        )
    )

    score = round(sum(component.points for component in components), 1)
    band = "on_track" if score >= 80 else "close" if score >= 60 else "off_track"
    notes = list(targets.notes)
    if totals.kcal is None:
        notes.append("Energy is NULL because no meal reported it; it is not treated as zero.")
    if matched_coverage < 0.8:
        notes.append("Some meal mass was unmatched, so totals are partial.")
    return DayScore(score=score, band=band, components=tuple(components), notes=tuple(notes))


def week_adherence(kcal_values: list[float | None], target_kcal: float) -> int:
    """Days with a meal and energy within 10% of target."""
    count = 0
    for kcal in kcal_values:
        if kcal is not None and target_kcal > 0 and abs(kcal - target_kcal) / target_kcal <= 0.10:
            count += 1
    return count
