"""SQLite persistence and replay artifacts for the analysis API."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.config import Settings
from app.core.constants import COMPUTE_VERSION, PROMPT_VERSION, SHA_CACHE_SECONDS
from app.core.schemas import AnalysisResponse
from app.db.connection import connect
from app.providers.base import CallMeta


class MissingAnalysis(LookupError):
    pass


class AnalysisInProgress(RuntimeError):
    pass


class AnalysisStore:
    def __init__(self, config: Settings) -> None:
        self.config = config
        self.root = config.artifacts_dir.resolve()

    def directory(self, analysis_id: str) -> Path:
        if re.fullmatch(r"[0-9a-f]{32}", analysis_id) is None:
            raise MissingAnalysis(analysis_id)
        directory = self.root / analysis_id
        if directory.resolve() != directory:
            raise OSError("Invalid analysis artifact directory.")
        return directory

    @contextmanager
    def connection(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        with closing(connect(self.config.sqlite_path)) as conn, conn:
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn

    def reserve(
        self,
        *,
        fingerprint: str,
        phash: str,
        context: str | None,
        fresh: bool,
        user_id: str | None = None,
    ) -> tuple[str, AnalysisResponse | None]:
        now = datetime.now(UTC)
        with self.connection(write=True) as conn:
            if not fresh:
                candidates = conn.execute(
                    """SELECT id, status FROM analysis
                       WHERE created_at >= ? AND image_phash = ?
                         AND COALESCE(user_id,'') = COALESCE(?,'')
                         AND status IN ('running','needs_clarification','complete','partial')
                       ORDER BY created_at DESC""",
                    ((now - timedelta(seconds=SHA_CACHE_SECONDS)).isoformat(), phash, user_id),
                )
                for candidate in candidates:
                    aid = str(candidate["id"])
                    directory = self.directory(aid)
                    fingerprint_file = directory / "upload.sha256"
                    if (
                        not fingerprint_file.exists()
                        or fingerprint_file.read_text("ascii") != fingerprint
                    ):
                        continue
                    if candidate["status"] == "running":
                        raise AnalysisInProgress(aid)
                    return aid, self._report_file(directory)

            aid = uuid4().hex
            directory = self.directory(aid)
            directory.mkdir(parents=True)
            try:
                (directory / "upload.sha256").write_text(fingerprint, encoding="ascii")
                conn.execute(
                    """INSERT INTO analysis (
                         id,user_id,created_at,updated_at,status,image_phash,context_text,
                         provider,model,prompt_version,kb_version,compute_version
                       ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        aid,
                        user_id,
                        now.isoformat(),
                        now.isoformat(),
                        "running",
                        phash,
                        context,
                        self.config.provider,
                        self.config.model,
                        PROMPT_VERSION,
                        self.config.kb_version,
                        COMPUTE_VERSION,
                    ),
                )
                conn.commit()
            except BaseException:
                shutil.rmtree(directory)
                raise
        return aid, None

    @staticmethod
    def _report_file(directory: Path) -> AnalysisResponse:
        return AnalysisResponse.model_validate_json((directory / "report.json").read_bytes())

    @staticmethod
    def owner_of(conn: sqlite3.Connection, analysis_id: str) -> str | None:
        row = conn.execute("SELECT user_id FROM analysis WHERE id = ?", (analysis_id,)).fetchone()
        return None if row is None else row["user_id"]

    def get_report(self, conn: sqlite3.Connection, analysis_id: str) -> AnalysisResponse:
        directory = self.directory(analysis_id)
        row = conn.execute("SELECT status FROM analysis WHERE id = ?", (analysis_id,)).fetchone()
        if row is None or row["status"] in ("failed", "rejected"):
            raise MissingAnalysis(analysis_id)
        if row["status"] in ("running", "received"):
            raise AnalysisInProgress(analysis_id)
        try:
            return self._report_file(directory)
        except FileNotFoundError as error:
            raise MissingAnalysis(analysis_id) from error

    def load_state(self, analysis_id: str) -> dict[str, Any]:
        value = json.loads((self.directory(analysis_id) / "state.json").read_bytes())
        if not isinstance(value, dict):
            raise ValueError("Invalid analysis checkpoint.")
        return value

    def save(
        self,
        conn: sqlite3.Connection,
        report: AnalysisResponse,
        state: Mapping[str, Any],
        calls: Sequence[CallMeta],
        *,
        image: bytes | None = None,
        answers: Mapping[str, str] | None = None,
        feedback: Sequence[tuple[int, str, Any, Any]] = (),
    ) -> None:
        aid = report.analysis_id
        directory = self.directory(aid)
        report = AnalysisResponse.model_validate(report.model_dump())
        artifacts = {
            "report.json": report.model_dump_json().encode(),
            "state.json": json.dumps(state, allow_nan=False, ensure_ascii=False).encode(),
        }
        if image is not None:
            artifacts["input.jpg"] = image

        now = datetime.now(UTC).isoformat()
        conn.execute(
            """UPDATE analysis SET updated_at=?, status=?, tier=?, image_quality=?,
               image_path=COALESCE(?, image_path), total_kcal_p50=?, total_kcal_p10=?,
               total_kcal_p90=?, meal_confidence=?, latency_ms=?,
               cost_usd=COALESCE(cost_usd, 0) + ?, model=? WHERE id=?""",
            (
                now,
                report.status.value,
                report.tier.value,
                report.image.quality,
                str(directory / "input.jpg") if image is not None else None,
                report.meal.kcal_p50,
                report.meal.kcal_p10,
                report.meal.kcal_p90,
                report.meal.confidence,
                report.latency_ms,
                sum(call.cost_usd or 0 for call in calls),
                report.model,
                aid,
            ),
        )
        self._save_components(conn, report)
        self._save_questions(conn, report, answers or {}, now)
        conn.executemany(
            """INSERT INTO feedback
               (analysis_id,component_ord,field,predicted,corrected,created_at)
               VALUES (?,?,?,?,?,?)""",
            [
                (aid, ordinal, field, json.dumps(before), json.dumps(after), now)
                for ordinal, field, before, after in feedback
            ],
        )
        self._save_calls(conn, aid, calls)
        self._write_artifacts(conn, directory, artifacts)

    @staticmethod
    def _save_components(conn: sqlite3.Connection, report: AnalysisResponse) -> None:
        aid = report.analysis_id
        conn.execute("DELETE FROM analysis_component WHERE analysis_id=?", (aid,))
        conn.executemany(
            """INSERT INTO analysis_component (analysis_id,ord,label_raw,label_display,bbox_norm,
                 food_id,match_type,matched_state,mass_g,mass_ci_low,mass_ci_high,portion_method,
                 portion_features,kcal,protein_g,carb_g,fat_g,fibre_g,nutrients_json,
                 confidence,flags_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [
                (
                    aid,
                    c.ord,
                    c.label,
                    c.display_label,
                    json.dumps(c.bbox_norm),
                    c.food.food_id if c.food else None,
                    c.match_type,
                    c.food.physical_state if c.food else None,
                    c.mass_g,
                    c.mass_range.low if c.mass_range else None,
                    c.mass_range.high if c.mass_range else None,
                    c.portion.method if c.portion else None,
                    c.portion.model_dump_json() if c.portion else None,
                    c.nutrients.kcal,
                    c.nutrients.protein_g,
                    c.nutrients.carb_g,
                    c.nutrients.fat_g,
                    c.nutrients.fibre_g,
                    c.nutrients.model_dump_json(),
                    c.confidence,
                    json.dumps(c.flags),
                )
                for c in report.components
            ],
        )

    @staticmethod
    def _save_questions(
        conn: sqlite3.Connection,
        report: AnalysisResponse,
        answers: Mapping[str, str],
        now: str,
    ) -> None:
        aid = report.analysis_id
        seen: set[str] = set()
        for row in conn.execute(
            "SELECT id, options_json FROM clarification WHERE analysis_id=?", (aid,)
        ):
            data = json.loads(row["options_json"] or "null")
            if not isinstance(data, dict) or not isinstance(data.get("id"), str):
                continue
            question_id = data["id"]
            seen.add(question_id)
            if question_id in answers:
                conn.execute(
                    "UPDATE clarification SET answer=?, answered_at=? WHERE id=?",
                    (answers[question_id], now, row["id"]),
                )
        conn.executemany(
            """INSERT INTO clarification
               (analysis_id,component_ord,kind,question,options_json,info_gain)
               VALUES (?,?,?,?,?,?)""",
            [
                (aid, q.component_ord, q.kind, q.prompt, q.model_dump_json(), q.info_gain)
                for q in report.questions
                if q.id not in seen
            ],
        )

    @staticmethod
    def _save_calls(conn: sqlite3.Connection, analysis_id: str, calls: Sequence[CallMeta]) -> None:
        conn.executemany(
            """INSERT INTO llm_call (analysis_id,agent,provider,model,in_tokens,out_tokens,
               latency_ms,cost_usd,ok,error,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            [
                (
                    analysis_id,
                    call.agent,
                    call.provider,
                    call.model,
                    call.input_tokens,
                    call.output_tokens,
                    call.latency_ms,
                    call.cost_usd,
                    int(call.ok),
                    call.error,
                    call.created_at.isoformat(),
                )
                for call in calls
            ],
        )

    @staticmethod
    def _write_artifacts(
        conn: sqlite3.Connection, directory: Path, artifacts: Mapping[str, bytes]
    ) -> None:
        previous: dict[Path, bytes | None] = {}
        staged: dict[Path, Path] = {}
        published: list[Path] = []
        try:
            for name, content in artifacts.items():
                target = directory / name
                previous[target] = target.read_bytes() if target.exists() else None
                staging = directory / f".{name}.{uuid4().hex}.tmp"
                staged[target] = staging
                staging.write_bytes(content)
            for target, staging in staged.items():
                staging.replace(target)
                published.append(target)
            conn.commit()
        except BaseException:
            for target in published:
                original = previous[target]
                if original is None:
                    target.unlink(missing_ok=True)
                else:
                    restoration = directory / f".restore.{uuid4().hex}.tmp"
                    restoration.write_bytes(original)
                    restoration.replace(target)
            raise
        finally:
            for staging in staged.values():
                staging.unlink(missing_ok=True)

    def fail(self, analysis_id: str, code: str, calls: Sequence[CallMeta] = ()) -> None:
        with self.connection(write=True) as conn:
            self._save_calls(conn, analysis_id, calls)
            conn.execute(
                "UPDATE analysis SET status='failed', updated_at=?, error_json=? WHERE id=?",
                (datetime.now(UTC).isoformat(), json.dumps({"code": code}), analysis_id),
            )

    def delete(self, analysis_id: str) -> None:
        directory = self.directory(analysis_id)
        archived = self.root / f".deleted-{analysis_id}-{uuid4().hex}"
        with self.connection(write=True) as conn:
            row = conn.execute("SELECT status FROM analysis WHERE id=?", (analysis_id,)).fetchone()
            if row is None:
                raise MissingAnalysis(analysis_id)
            if row["status"] in ("received", "running"):
                raise AnalysisInProgress(analysis_id)
            if directory.exists():
                directory.replace(archived)
            try:
                conn.execute("DELETE FROM analysis WHERE id=?", (analysis_id,))
                conn.commit()
            except BaseException:
                if archived.exists():
                    archived.replace(directory)
                raise
        if archived.exists():
            shutil.rmtree(archived)

    def purge_images(self, retention_days: int = 30) -> int:
        cutoff = (datetime.now(UTC) - timedelta(days=retention_days)).isoformat()
        with self.connection(write=True) as conn:
            rows = conn.execute(
                "SELECT id FROM analysis WHERE image_path IS NOT NULL AND created_at < ?",
                (cutoff,),
            ).fetchall()
            for row in rows:
                directory = self.directory(row["id"])
                (directory / "input.jpg").unlink(missing_ok=True)
                for name in ("crops", "raw"):
                    child = directory / name
                    if child.exists() and child.resolve() == child:
                        shutil.rmtree(child)
                conn.execute("UPDATE analysis SET image_path=NULL WHERE id=?", (row["id"],))
            return len(rows)
