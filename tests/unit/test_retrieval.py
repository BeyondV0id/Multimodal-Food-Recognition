from contextlib import closing

from app.core.nutrition import kj_to_kcal
from app.db.connection import connect
from app.db.schema import init_db
from app.db.seed import seed
from app.rag.retriever import KnowledgeBase


def test_reference_rows_preserve_state_units_and_missing_values():
    with closing(connect(":memory:")) as conn:
        init_db(conn)
        seed(conn)
        kb = KnowledgeBase(conn)

        cooked = kb.match("rice", "cooked")
        raw = kb.match("rice", "raw")
        paneer = kb.match("paneer", "raw")
        assert cooked and cooked.food.ref.source_ref == "169757"
        assert cooked.food.per_100g["kcal"] == 130.0
        assert raw and raw.food.ref.source_ref == "A015"
        assert raw.food.per_100g["kcal"] == kj_to_kcal(1491.0)
        assert kb.match("boiled rice", "raw") is None
        assert kb.match("uncooked basmati rice", "cooked") is None
        assert paneer and paneer.food.ref.source_ref == "L003"
        assert paneer.food.per_100g["fibre_g"] is None
        assert (
            paneer.food.nutrient_notes["kcal"]
            and "printed p. 19" in paneer.food.nutrient_notes["kcal"]
        )


def test_placeholder_rows_and_uncertain_composites_are_excluded():
    with closing(connect(":memory:")) as conn:
        init_db(conn)
        source_id = conn.execute(
            "INSERT INTO source(code,name) VALUES('IFCT2017','Placeholder') RETURNING id"
        ).fetchone()[0]
        food_id = conn.execute(
            """INSERT INTO food(source_id,source_ref,canonical_name,display_name,category,physical_state)
            VALUES (?,'rice_cooked','rice_cooked','Rice, cooked','cereal','cooked') RETURNING id""",
            (source_id,),
        ).fetchone()[0]
        conn.commit()
        seed(conn)
        kb = KnowledgeBase(conn)

        assert kb.get(food_id) is None
        assert kb.match("biryani", "cooked", is_composite=True) is None
        dal = kb.match("dal", "gravy", is_composite=True)
        assert dal and dal.food.ref.source_ref == "2707427"
        assert len(dal.food.recipe) > 1
