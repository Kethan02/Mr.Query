import hashlib
import os
import secrets
import shutil
import time
from contextlib import contextmanager, suppress
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from google.api_core.exceptions import NotFound, PreconditionFailed
from google.cloud import firestore, storage

from models import Turn, Workspace

HISTORY_LIMIT = 30


class WorkspaceMissing(LookupError):
    pass


class WorkspaceConflict(RuntimeError):
    pass


def make_token() -> str:
    return secrets.token_urlsafe(32)


def workspace_key(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def write_atomic(path: Path, content: str) -> None:
    temp = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
    try:
        temp.write_text(content, encoding="utf-8")
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class LocalStore:
    """Same storage interface for development without a bucket or Firestore."""

    def __init__(self, root: Path):
        self.root = root
        self.catalog_lock = Lock()

    def create(self, key: str, workspace: Workspace, database: Path) -> None:
        directory = self.root / key
        directory.mkdir(parents=True, mode=0o700)
        try:
            (directory / "turns").mkdir()
            shutil.copyfile(database, directory / "data.duckdb")
            self.save(key, workspace)
        except Exception:
            shutil.rmtree(directory)
            raise

    def get(self, key: str) -> Workspace:
        try:
            return Workspace.model_validate_json((self.root / key / "catalog.json").read_bytes())
        except FileNotFoundError as error:
            raise WorkspaceMissing from error

    def save(
        self, key: str, workspace: Workspace, *, expected_glossary_revision: int | None = None,
    ) -> None:
        with self.catalog_lock:
            if expected_glossary_revision is not None and self.get(key).glossary_revision != expected_glossary_revision:
                raise WorkspaceConflict
            write_atomic(self.root / key / "catalog.json", workspace.model_dump_json())

    @contextmanager
    def database(self, key: str):
        path = self.root / key / "data.duckdb"
        # Use a private read-only working copy, including when deletion happens in another tab.
        with TemporaryDirectory(prefix="query-") as directory:
            copy = Path(directory) / "data.duckdb"
            try:
                shutil.copyfile(path, copy)
            except FileNotFoundError as error:
                raise WorkspaceMissing from error
            yield copy

    def history(self, key: str, limit: int = HISTORY_LIMIT) -> list[Turn]:
        paths = sorted((self.root / key / "turns").glob("*.json"))[-limit:]
        return [Turn.model_validate_json(path.read_bytes()) for path in paths]

    def append(self, key: str, turn: Turn) -> None:
        filename = f"{time.time_ns():020d}-{secrets.token_hex(8)}.json"
        try:
            write_atomic(self.root / key / "turns" / filename, turn.model_dump_json())
        except FileNotFoundError as error:
            raise WorkspaceMissing from error

    def delete(self, key: str) -> None:
        with self.catalog_lock, suppress(FileNotFoundError):
            shutil.rmtree(self.root / key)


class CloudStore:
    def __init__(self, project: str, bucket: str):
        self.bucket = storage.Client(project=project).bucket(bucket)
        self.firestore = firestore.Client(project=project)

    def _session(self, key: str):
        return self.firestore.collection("text2sql_workspaces").document(key)

    def _object(self, key: str, filename: str):
        return self.bucket.blob(f"workspaces/{key}/{filename}")

    def create(self, key: str, workspace: Workspace, database: Path) -> None:
        self._object(key, "data.duckdb").upload_from_filename(str(database), if_generation_match=0)
        try:
            self._session(key).create({"created_at": firestore.SERVER_TIMESTAMP, "deleting": False})
            self._object(key, "catalog.json").upload_from_string(
                workspace.model_dump_json(), content_type="application/json", if_generation_match=0
            )
        except Exception:
            self.delete(key)
            raise

    def get(self, key: str) -> Workspace:
        try:
            content = self._object(key, "catalog.json").download_as_bytes()
        except NotFound as error:
            raise WorkspaceMissing from error
        workspace = Workspace.model_validate_json(content)
        session = self._session(key).get()
        if not session.exists or session.get("deleting"):
            raise WorkspaceMissing
        return workspace

    def save(
        self, key: str, workspace: Workspace, *, expected_glossary_revision: int | None = None,
    ) -> None:
        manifest = self._object(key, "catalog.json")
        try:
            manifest.reload()
            generation = manifest.generation
            if expected_glossary_revision is not None:
                current = Workspace.model_validate_json(manifest.download_as_bytes(if_generation_match=generation))
                if current.glossary_revision != expected_glossary_revision:
                    raise WorkspaceConflict
            manifest.upload_from_string(
                workspace.model_dump_json(), content_type="application/json",
                if_generation_match=generation,
            )
        except NotFound as error:
            raise WorkspaceMissing from error
        except PreconditionFailed as error:
            raise WorkspaceConflict from error

    @contextmanager
    def database(self, key: str):
        with TemporaryDirectory(prefix="query-") as directory:
            path = Path(directory) / "data.duckdb"
            try:
                self._object(key, "data.duckdb").download_to_filename(str(path))
            except NotFound as error:
                raise WorkspaceMissing from error
            yield path

    def history(self, key: str, limit: int = HISTORY_LIMIT) -> list[Turn]:
        docs = list(
            self._session(key).collection("turns")
            .order_by("saved_at", direction=firestore.Query.DESCENDING).limit(limit).stream()
        )
        return [Turn.model_validate_json(doc.get("content")) for doc in reversed(docs)]

    def append(self, key: str, turn: Turn) -> None:
        session = self._session(key)
        turn_doc = session.collection("turns").document()

        @firestore.transactional
        def save_turn(transaction):
            snapshot = session.get(transaction=transaction)
            if not snapshot.exists or snapshot.get("deleting"):
                raise WorkspaceMissing
            transaction.create(
                turn_doc, {"saved_at": firestore.SERVER_TIMESTAMP, "content": turn.model_dump_json()}
            )

        save_turn(self.firestore.transaction())

    def delete(self, key: str) -> None:
        session = self._session(key)
        with suppress(NotFound):
            session.update({"deleting": True})
        turns = session.collection("turns")
        # Firestore does not cascade deletes into subcollections.
        while docs := list(turns.limit(100).stream()):
            batch = self.firestore.batch()
            for document in docs:
                batch.delete(document.reference)
            batch.commit()
        for filename in ("data.duckdb", "catalog.json"):
            with suppress(NotFound):
                self._object(key, filename).delete()
        session.delete()


@lru_cache(maxsize=1)
def get_store() -> LocalStore | CloudStore:
    bucket = os.environ.get("WORKSPACE_BUCKET")
    if bucket:
        return CloudStore(os.environ["GOOGLE_CLOUD_PROJECT"], bucket)
    if os.environ.get("K_SERVICE"):
        raise RuntimeError("Set WORKSPACE_BUCKET to enable persistent storage on Cloud Run.")
    return LocalStore(Path(os.environ.get("WORKSPACE_DIR", ".workspaces")))
