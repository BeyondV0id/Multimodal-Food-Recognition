"""State-aware retrieval over verified ingredient and prepared-dish records."""

from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Literal

from rapidfuzz.fuzz import ratio

from app.core.constants import (
    MATCH_THRESHOLD,
    NUTRIENT_CODES,
    RETRIEVAL_CANDIDATE_LIMIT,
    RETRIEVAL_FUZZY_FLOOR,
    RETRIEVAL_MIN_SEARCH_SCORE,
    RETRIEVAL_PREFIX_SCORE,
    RETRIEVAL_RRF_K,
    RETRIEVAL_VECTOR_DIMENSIONS,
)
from app.core.schemas import FoodRef
from app.db.seed import portion_class
from app.rag.catalog import CATALOG_VERSION, CATALOG_VISIBLE

COLLECTION_NAMES = {False: "foods_v1", True: "dishes_v1"}


@dataclass(frozen=True)
class PortionModel:
    density_g_ml: float
    heap_k: float
    shape_factor: float
    fill_factor: float
    mass_min_g: float | None
    mass_max_g: float | None
    source_note: str | None


@dataclass(frozen=True)
class RecipeIngredient:
    food_id: int
    name: str
    source_ref: str
    fraction: float
    basis: str


@dataclass(frozen=True)
class FoodRecord:
    ref: FoodRef
    canonical_name: str
    category: str
    per_100g: dict[str, float | None]
    default_portion_g: float | None
    density_g_ml: float | None
    edible_portion_pct: float
    aliases: tuple[str, ...]
    nutrient_notes: dict[str, str | None]
    portion_model: PortionModel | None
    recipe: tuple[RecipeIngredient, ...]
    source_priority: int

    @cached_property
    def search_names(self) -> tuple[str, ...]:
        return tuple(
            dict.fromkeys(map(normalize_name, (*self.aliases, self.canonical_name, self.ref.name)))
        )

    @property
    def index_id(self) -> str:
        return f"{self.ref.source}_{self.ref.source_ref}"

    @cached_property
    def document(self) -> str:
        return " ".join(self.search_names)


@dataclass(frozen=True)
class SearchHit:
    food: FoodRecord
    score: float
    match_type: Literal["alias", "fuzzy", "semantic", "composite"]


def normalize_name(name: str) -> str:
    text = unicodedata.normalize("NFKC", name).casefold().replace("_", " ")
    # Keep marks used by scripts such as Telugu, while treating punctuation as a separator.
    letters = [
        char if char.isalnum() or unicodedata.category(char).startswith("M") else " "
        for char in text
    ]
    return " ".join("".join(letters).split())


@lru_cache(maxsize=1024)
def encode_text(text: str) -> tuple[float, ...]:
    """Signed character n-gram features, reproducible without downloads."""
    vector = [0.0] * RETRIEVAL_VECTOR_DIMENSIONS
    for word in text.split():
        padded = f" {word} "
        for size in (2, 3, 4):
            for start in range(len(padded) - size + 1):
                ngram = padded[start : start + size].encode("utf-8")
                digest = hashlib.blake2b(ngram, digest_size=4).digest()
                index = int.from_bytes(digest, "little") % len(vector)
                vector[index] += 1.0 if digest[-1] < 128 else -1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return tuple(value / norm for value in vector)


@lru_cache(maxsize=32)
def _bm25(documents: tuple[str, ...]):
    import bm25s

    index = bm25s.BM25(k1=1.5, b=0.75)
    index.index([document.split() for document in documents], show_progress=False)
    return index


@lru_cache(maxsize=4)
def chroma_client(path: Path):
    import chromadb
    from chromadb.config import Settings

    return chromadb.PersistentClient(path=path, settings=Settings(anonymized_telemetry=False))


class KnowledgeBase:
    def __init__(self, conn: sqlite3.Connection, chroma_dir: Path | None = None):
        self._conn = conn
        self._chroma_dir = chroma_dir

    @cached_property
    def records(self) -> dict[int, FoodRecord]:
        marker = f"{CATALOG_VISIBLE}%"
        conn = self._conn
        aliases: dict[int, list[str]] = defaultdict(list)
        for food_id, alias in conn.execute(
            "SELECT a.food_id,a.alias FROM food_alias a JOIN food f ON f.id=a.food_id WHERE f.notes LIKE ? ORDER BY a.id",
            (marker,),
        ):
            aliases[food_id].append(alias)

        nutrients: dict[int, dict[str, float | None]] = defaultdict(dict)
        notes: dict[int, dict[str, str | None]] = defaultdict(dict)
        for food_id, code, amount, note in conn.execute(
            """SELECT fn.food_id,n.code,fn.amount_per_100g,fn.note FROM food_nutrient fn
                JOIN nutrient n ON n.id=fn.nutrient_id JOIN food f ON f.id=fn.food_id WHERE f.notes LIKE ?""",
            (marker,),
        ):
            key = "kcal" if code == "energy_kcal" else code
            nutrients[food_id][key] = amount
            notes[food_id][key] = note

        recipes: dict[int, list[RecipeIngredient]] = defaultdict(list)
        for dish_id, food_id, name, source_ref, fraction, basis in conn.execute(
            """SELECT r.dish_food_id,f.id,f.display_name,f.source_ref,r.fraction,r.basis
                FROM dish_recipe r JOIN food f ON f.id=r.component_food_id
                JOIN food d ON d.id=r.dish_food_id WHERE d.notes LIKE ? ORDER BY r.fraction DESC,f.id""",
            (marker,),
        ):
            recipes[dish_id].append(RecipeIngredient(food_id, name, source_ref, fraction, basis))

        portion_models = {
            food_class: PortionModel(*parameters)
            for food_class, *parameters in conn.execute(
                """SELECT food_class,density_g_ml,heap_k,shape_factor,fill_factor,
                    mass_min_g,mass_max_g,source_note FROM portion_model"""
            )
        }
        cursor = conn.execute(
            """SELECT f.*,s.code AS source,s.priority AS source_priority
            FROM food f JOIN source s ON s.id=f.source_id WHERE f.notes LIKE ? ORDER BY f.id""",
            (marker,),
        )
        cursor.row_factory = sqlite3.Row
        return {
            row["id"]: FoodRecord(
                ref=FoodRef(
                    food_id=row["id"],
                    name=row["display_name"],
                    source=row["source"],
                    source_ref=row["source_ref"],
                    physical_state=row["physical_state"],
                    is_composite=bool(row["is_composite"]),
                ),
                canonical_name=row["canonical_name"],
                category=row["category"],
                per_100g={code: nutrients[row["id"]].get(code) for code in NUTRIENT_CODES},
                default_portion_g=row["default_portion_g"],
                density_g_ml=row["density_g_ml"],
                edible_portion_pct=row["edible_portion_pct"],
                aliases=tuple(aliases[row["id"]]),
                nutrient_notes=notes[row["id"]],
                recipe=tuple(recipes[row["id"]]),
                portion_model=portion_models.get(
                    portion_class(
                        row["category"],
                        row["physical_state"],
                        row["canonical_name"],
                    )
                ),
                source_priority=row["source_priority"],
            )
            for row in cursor
        }

    def get(self, food_id: int) -> FoodRecord | None:
        return self.records.get(food_id)

    def counts(self) -> tuple[int, int]:
        dishes = sum(food.ref.is_composite for food in self.records.values())
        return len(self.records) - dishes, dishes

    def calibration_points(self) -> list[tuple[float, float]]:
        row = self._conn.execute(
            """SELECT params_json FROM calibration_model WHERE is_active=1 AND kind='isotonic'
                ORDER BY trained_at DESC,id DESC LIMIT 1"""
        ).fetchone()
        if row is None:
            return []
        try:
            params = json.loads(row[0])
            if isinstance(params, list):
                raw = params
            elif "points" in params:
                raw = params["points"]
            else:
                raw = list(zip(params["x"], params["y"], strict=True))
            points = [(float(x), float(y)) for x, y in raw]
            if (
                len(points) >= 2
                and all(0 <= x <= 1 and 0 <= y <= 1 for x, y in points)
                and all(x0 < x1 and y0 <= y1 for (x0, y0), (x1, y1) in zip(points, points[1:]))
            ):
                return points
        except (KeyError, TypeError, ValueError):
            pass
        return []

    def _dense_rank(self, query: str, pool: list[FoodRecord], state: str | None) -> list[str]:
        vector = encode_text(query)
        chroma_path = self._chroma_dir / CATALOG_VERSION if self._chroma_dir else None
        if chroma_path is not None and (chroma_path / "chroma.sqlite3").is_file():
            try:
                client = chroma_client(chroma_path)
                collection = client.get_collection(
                    COLLECTION_NAMES[pool[0].ref.is_composite], embedding_function=None
                )
                where = {"physical_state": {"$eq": state}} if state is not None else None
                results = collection.query(
                    query_embeddings=[list(vector)],
                    n_results=min(RETRIEVAL_CANDIDATE_LIMIT, len(pool)),
                    where=where,
                    include=[],
                )
                ranked = results["ids"][0]
                active = {record.index_id for record in pool}
                if (
                    len(ranked) == min(RETRIEVAL_CANDIDATE_LIMIT, len(pool))
                    and set(ranked) <= active
                ):
                    return ranked
            except (ImportError, RuntimeError, ValueError, LookupError):
                # Optional generated index; SQLite and local embeddings remain usable.
                pass

        def similarity(food: FoodRecord) -> float:
            return sum(
                left * right for left, right in zip(vector, encode_text(food.document), strict=True)
            )

        return [
            record.index_id
            for record in sorted(pool, key=similarity, reverse=True)[:RETRIEVAL_CANDIDATE_LIMIT]
        ]

    def _hybrid(self, query: str, pool: list[FoodRecord], state: str | None) -> dict[str, float]:
        docs = tuple(record.document for record in pool)
        scores = _bm25(docs).get_scores(query.split())
        # BM25 at equal score uses the stable ordering of the verified catalogue.
        bm25_rank = [
            pool[index].index_id
            for index in sorted(range(len(pool)), key=lambda i: scores[i], reverse=True)
            if scores[index] > 0
        ][:RETRIEVAL_CANDIDATE_LIMIT]
        dense_rank = self._dense_rank(query, pool, state)
        fused: dict[str, float] = defaultdict(float)
        for rank in (bm25_rank, dense_rank):
            for position, index_id in enumerate(rank, start=1):
                fused[index_id] += 1.0 / (RETRIEVAL_RRF_K + position)
        return fused

    def search(
        self, query: str, physical_state: str | None = None, limit: int = 8
    ) -> list[SearchHit]:
        name = normalize_name(query)
        if not name or limit <= 0:
            return []
        state_filter = None if physical_state in (None, "any") else physical_state
        pool = [
            record
            for record in self.records.values()
            if state_filter is None or record.ref.physical_state == state_filter
        ]
        exact = [SearchHit(record, 1.0, "alias") for record in pool if name in record.search_names]
        exact.sort(key=lambda hit: (hit.food.source_priority, hit.food.ref.food_id))
        if len(exact) >= limit:
            return exact[:limit]
        alternatives: list[tuple[SearchHit, float]] = []
        for composite in COLLECTION_NAMES:
            collection = [
                record
                for record in pool
                if record.ref.is_composite == composite and name not in record.search_names
            ]
            if not collection:
                continue
            fuzzy = []
            for record in collection:
                similarity = max(ratio(name, alias) / 100.0 for alias in record.search_names)
                score = max(
                    0.0, (similarity - RETRIEVAL_FUZZY_FLOOR) / (1.0 - RETRIEVAL_FUZZY_FLOOR)
                )
                if any(alias.startswith(name) for alias in record.search_names):
                    score = max(score, RETRIEVAL_PREFIX_SCORE)
                if score >= RETRIEVAL_MIN_SEARCH_SCORE:
                    fuzzy.append(SearchHit(record, score, "fuzzy"))
            if fuzzy:
                # Keep a lexical eligibility threshold; similarity ranks alone cannot accept a food.
                full_collection = [
                    record for record in pool if record.ref.is_composite == composite
                ]
                fused = self._hybrid(name, full_collection, state_filter)
                alternatives.extend((hit, fused.get(hit.food.index_id, 0.0)) for hit in fuzzy)
        alternatives.sort(
            key=lambda candidate: (
                -candidate[0].score,
                candidate[0].food.source_priority,
                -candidate[1],
                candidate[0].food.ref.food_id,
            )
        )
        return (exact + [hit for hit, _ in alternatives])[:limit]

    def match(
        self, query: str, physical_state: str, *, is_composite: bool = False
    ) -> SearchHit | None:
        if not physical_state or physical_state == "any":
            return None
        name = normalize_name(query)
        named = [record for record in self.records.values() if name in record.search_names]
        exact = [record for record in named if record.ref.physical_state == physical_state]
        if exact:
            record = min(
                exact,
                key=lambda food: (
                    food.ref.is_composite != is_composite,
                    food.source_priority,
                    food.ref.food_id,
                ),
            )
            return SearchHit(record, 1.0, "composite" if record.ref.is_composite else "alias")
        # Never fuzzy-match a known label restricted to another state, even if a
        # same-state alias has a high spelling score (for example, boiled rice).
        words = set(name.split())
        if (
            named
            or (
                physical_state == "raw"
                and words.intersection({"cooked", "boiled", "steamed", "fried", "baked", "roasted"})
            )
            or (physical_state != "raw" and words.intersection({"raw", "uncooked"}))
        ):
            return None
        return next(
            (
                hit
                for hit in self.search(name, physical_state, RETRIEVAL_CANDIDATE_LIMIT)
                if hit.score >= MATCH_THRESHOLD and hit.food.ref.is_composite == is_composite
            ),
            None,
        )


def search_foods(
    conn: sqlite3.Connection,
    query: str,
    physical_state: str | None,
    *,
    limit: int = 8,
) -> list[SearchHit]:
    return KnowledgeBase(conn).search(query, physical_state, limit)


def get_food(conn: sqlite3.Connection, food_id: int) -> FoodRecord | None:
    return KnowledgeBase(conn).get(food_id)
