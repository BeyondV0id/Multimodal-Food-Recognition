"""Route analysis from image quality and the observed number of components."""

from app.core.constants import TIER_COMPLEX_COUNT, TIER_COMPLEX_QUALITY, TIER_SIMPLE_QUALITY
from app.core.perception import PerceivedComponent
from app.core.schemas import Tier


def choose_tier(quality: float, scene: str, foods: list[PerceivedComponent]) -> Tier:
    if quality < TIER_COMPLEX_QUALITY or len(foods) > TIER_COMPLEX_COUNT or scene == "cluttered":
        return Tier.T2
    if quality >= TIER_SIMPLE_QUALITY and len(foods) <= 1 and scene == "simple":
        return Tier.T0
    return Tier.T1
