"""Validate the local knowledge base inputs and the seeded SQLite records."""

from __future__ import annotations

from contextlib import closing
from math import isclose

from app.core.nutrition import kj_to_kcal
from app.db.connection import connect
from app.db.schema import init_db
from app.db.seed import seed
from app.rag.catalog import read_catalog
from app.rag.retriever import KnowledgeBase


def main() -> None:
    rows = read_catalog()
    with closing(connect(":memory:")) as conn:
        init_db(conn)
        seed(conn)
        seed(conn)
        kb = KnowledgeBase(conn)
        foods, dishes = kb.counts()
        notes = sum(row.recipe != {} for row in rows)
        if foods + dishes != sum(not row.recipe_only for row in rows):
            raise ValueError("Seeded and verified searchable food counts differ")
        if notes < 6 or len(conn.execute("SELECT id FROM portion_model").fetchall()) < 15:
            raise ValueError("Knowledge base lacks the planned recipe or portion class coverage")

        cooked = kb.match("rice", "cooked")
        raw = kb.match("rice", "raw")
        if (
            cooked is None
            or raw is None
            or cooked.food.ref.source_ref != "169757"
            or raw.food.ref.source_ref != "A015"
            or cooked.food.per_100g["kcal"] != 130.0
            or raw.food.per_100g["kcal"] != kj_to_kcal(1491.0)
        ):
            raise ValueError("Rice lookup violates source, state, or energy unit expectations")
        if kb.match("rice", "liquid") is not None:
            raise ValueError("Incompatible physical state accepted")
        for record in kb.records.values():
            kcal = record.per_100g["kcal"]
            if kcal is not None and kcal > 900 and record.category != "oil":
                raise ValueError(f"Unexpected energy above 900 kcal per 100 g: {record.index_id}")
            if record.recipe and not isclose(
                sum(i.fraction for i in record.recipe), 1.0, rel_tol=1e-9
            ):
                raise ValueError(f"Recipe did not round-trip through SQLite: {record.index_id}")
        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise ValueError("Knowledge base contains invalid foreign keys")
    print(
        f"Validated {foods} foods, {dishes} prepared dishes, {notes} FNDDS reference recipes, and 15 portion classes."
    )


if __name__ == "__main__":
    main()
