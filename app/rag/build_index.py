"""Build the optional versioned Chroma index without downloading model weights."""

from __future__ import annotations

import argparse
from contextlib import closing
from pathlib import Path

from app.db.connection import connect
from app.db.schema import init_db
from app.db.seed import seed
from app.rag.catalog import CATALOG_DIR, CATALOG_VERSION
from app.rag.retriever import COLLECTION_NAMES, KnowledgeBase, chroma_client, encode_text


def build_index(data: Path, output: Path) -> dict[str, int]:
    with closing(connect(":memory:")) as conn:
        init_db(conn)
        seed(conn, data)
        records = list(KnowledgeBase(conn).records.values())
    client = chroma_client(output / CATALOG_VERSION)
    counts = {}
    for composite, name in COLLECTION_NAMES.items():
        collection = client.get_or_create_collection(
            name,
            configuration={"hnsw": {"space": "cosine"}},
            embedding_function=None,
            metadata={"kb_version": CATALOG_VERSION, "embedding": "char_ngrams_v1"},
        )
        selected = [record for record in records if record.ref.is_composite == composite]
        ids = [record.index_id for record in selected]
        if ids:
            collection.upsert(
                ids=ids,
                documents=[record.document for record in selected],
                embeddings=[list(encode_text(record.document)) for record in selected],
                metadatas=[
                    {
                        "source_ref": record.ref.source_ref,
                        "source": record.ref.source,
                        "category": record.category,
                        "physical_state": record.ref.physical_state,
                        "is_composite": int(record.ref.is_composite),
                    }
                    for record in selected
                ],
            )
        leftover = set(collection.get(include=[])["ids"]) - set(ids)
        if leftover:
            collection.delete(ids=list(leftover))
        counts[name] = collection.count()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kb", type=Path, default=CATALOG_DIR)
    parser.add_argument("--out", type=Path, default=Path("data/chroma"))
    args = parser.parse_args()
    for name, count in build_index(args.kb, args.out).items():
        print(f"{name}: {count} records")


if __name__ == "__main__":
    main()
