"""Convert account ORM rows into API models (the only place numbers surface)."""

from __future__ import annotations

from app.api.models import ProfileOut, TargetsOut, UserOut
from app.core.scoring import ProfileInputs, Targets, age_from, compute_targets
from app.db.models import Profile, User


def targets_of(profile: Profile) -> Targets:
    """Current targets from the current profile.

    Stored columns keep a snapshot for historic reports; the dashboard always
    reflects the profile as edited, so the formula is recomputed here.
    """
    return compute_targets(
        ProfileInputs(
            sex=profile.sex,
            birth_year=profile.birth_year,
            height_cm=profile.height_cm,
            weight_kg=profile.weight_kg,
            activity_level=profile.activity_level,
            goal=profile.goal,
        )
    )


def store_targets(profile: Profile) -> Targets:
    targets = compute_targets(
        ProfileInputs(
            sex=profile.sex,
            birth_year=profile.birth_year,
            height_cm=profile.height_cm,
            weight_kg=profile.weight_kg,
            activity_level=profile.activity_level,
            goal=profile.goal,
        )
    )
    profile.target_kcal = targets.kcal
    profile.target_protein_g = targets.protein_g
    profile.target_carb_g = targets.carb_g
    profile.target_fat_g = targets.fat_g
    profile.target_fibre_g = targets.fibre_g
    profile.targets_version = targets.version
    return targets


def targets_out(targets: Targets) -> TargetsOut:
    return TargetsOut(
        kcal=targets.kcal,
        protein_g=targets.protein_g,
        carb_g=targets.carb_g,
        fat_g=targets.fat_g,
        fibre_g=targets.fibre_g,
        bmr=targets.bmr,
        tdee=targets.tdee,
        version=targets.version,
        notes=list(targets.notes),
    )


def profile_out(profile: Profile) -> ProfileOut:
    targets = targets_of(profile)
    return ProfileOut(
        sex=profile.sex,  # type: ignore[arg-type]
        birth_year=profile.birth_year,
        age=age_from(profile.birth_year),
        height_cm=profile.height_cm,
        weight_kg=profile.weight_kg,
        activity_level=profile.activity_level,  # type: ignore[arg-type]
        goal=profile.goal,  # type: ignore[arg-type]
        diet_pattern=profile.diet_pattern,  # type: ignore[arg-type]
        allergies=list(profile.allergies or []),
        dislikes=list(profile.dislikes or []),
        medical_notes=profile.medical_notes,
        timezone=profile.timezone,
        targets=targets_out(targets),
    )


def user_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=user.role,
        created_at=user.created_at,
    )
