import logging
import os
import re
import shutil
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from google.api_core.exceptions import GoogleAPIError
from starlette.concurrency import run_in_threadpool

from agents import CreationAgent, Gemini, ModelUnavailable, QueryAgent
from database import MAX_CSV_BYTES, MAX_CSV_FILES, InvalidInput, build_database
from demos import DEMO_DATA, DemoUnavailable, available_demos, stage_demo
from models import Approval, GlossaryUpdate, Join, Question, Workspace
from storage import WorkspaceConflict, WorkspaceMissing, get_store, make_token, workspace_key

STATIC_DIR = Path(__file__).parent / "static"
TOKEN_PATTERN = re.compile(r"[a-zA-Z0-9_-]{43}\Z")
MAX_DOC_CHARS = 16000
LOGGER = logging.getLogger(__name__)

app = FastAPI(title="Text-to-SQL Builder", docs_url=None, redoc_url=None, openapi_url=None)
model = Gemini()
creator = CreationAgent(model)
query_agent = QueryAgent(model)
WorkspaceHeader = Annotated[str | None, Header(alias="X-Workspace-Key")]


@app.middleware("http")
async def response_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self'; "
        "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(WorkspaceMissing)
def missing_workspace(_request: Request, _error: WorkspaceMissing):
    return JSONResponse({"detail": "That workspace is no longer available."}, status_code=404)


@app.exception_handler(DemoUnavailable)
def missing_demo(_request: Request, _error: DemoUnavailable):
    return JSONResponse({"detail": "This sample has not been prepared yet."}, status_code=404)


@app.exception_handler(WorkspaceConflict)
def conflicting_workspace(_request: Request, _error: WorkspaceConflict):
    return JSONResponse({
        "detail": "The glossary changed in another tab. Copy your edits, then reopen the editor for the latest version.",
    }, status_code=409)


@app.exception_handler(ModelUnavailable)
def model_error(_request: Request, error: ModelUnavailable):
    return JSONResponse({"detail": str(error)}, status_code=503)


@app.exception_handler(GoogleAPIError)
def cloud_error(_request: Request, error: GoogleAPIError):
    LOGGER.warning("Workspace storage failed (%s)", type(error).__name__)
    return JSONResponse({"detail": "Workspace storage is unavailable. Try again in a moment."}, status_code=503)


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def identity(key: WorkspaceHeader) -> str:
    if not key or not TOKEN_PATTERN.fullmatch(key):
        raise WorkspaceMissing
    return workspace_key(key)


def public_workspace(workspace: Workspace) -> dict:
    return workspace.model_dump(exclude={"vectors", "embedding_model"})


def create_workspace(
    files: list[tuple[str, Path]], documentation: str, name: str,
    documented_joins: list[Join] | None = None,
) -> dict:
    token = make_token()
    with TemporaryDirectory(prefix="build-") as directory:
        db = Path(directory) / "data.duckdb"
        tables, examples = build_database(db, files)
        workspace = creator.draft(name, tables, examples, documentation)
        if documented_joins is not None:
            workspace.joins = documented_joins
        get_store().create(workspace_key(token), workspace, db)
    return {"key": token, "workspace": public_workspace(workspace), "history": []}


def copy_csv(upload: UploadFile, directory: Path, index: int) -> tuple[str, Path]:
    filename = Path(upload.filename or "").name
    if not filename.lower().endswith(".csv") or len(filename) > 120:
        raise InvalidInput("Upload CSV files with names at most 120 characters long.")
    if upload.size is not None and upload.size > MAX_CSV_BYTES:
        raise InvalidInput("Each CSV must be 5 MiB or smaller.")
    path = directory / f"upload-{index}.csv"
    with path.open("wb") as target:
        # UploadFile is already spooled by multipart parsing. Check the actual size as well.
        upload.file.seek(0, os.SEEK_END)
        if upload.file.tell() > MAX_CSV_BYTES:
            raise InvalidInput("Each CSV must be 5 MiB or smaller.")
        upload.file.seek(0)
        shutil.copyfileobj(upload.file, target)
    return filename, path


@app.post("/api/workspace", status_code=201)
async def upload_workspace(
    files: Annotated[list[UploadFile], File()],
    name: Annotated[str, Form(max_length=80)] = "",
    documentation: Annotated[str, Form(max_length=MAX_DOC_CHARS)] = "",
):
    if not 1 <= len(files) <= MAX_CSV_FILES:
        raise HTTPException(422, "Upload between one and three CSVs.")

    def import_files():
        with TemporaryDirectory(prefix="upload-") as directory:
            staged = [copy_csv(file, Path(directory), idx) for idx, file in enumerate(files)]
            return create_workspace(staged, documentation, name.strip() or Path(staged[0][0]).stem)

    try:
        return await run_in_threadpool(import_files)
    except InvalidInput as error:
        raise HTTPException(422, str(error)) from error
    finally:
        for file in files:
            await file.close()


@app.get("/api/demos")
def demos():
    available = available_demos()
    return [
        {
            "id": demo_id,
            "name": demo["name"],
            "description": demo["description"],
            "questions": demo["questions"],
            "suggestion_schema": demo.get("suggestion_schema"),
            "available": demo_id in available,
            "download_url": f"/api/demos/{demo_id}/files" if demo.get("upload_only") else None,
        }
        for demo_id, demo in DEMO_DATA.items()
    ]


@app.post("/api/demos/{demo_id}", status_code=201)
def upload_demo(demo_id: str):
    demo = DEMO_DATA.get(demo_id)
    if demo is None:
        raise HTTPException(404, "Unknown dataset.")
    if demo.get("upload_only"):
        raise HTTPException(404, "Download the example files and upload them to create this workspace.")
    try:
        with stage_demo(demo_id) as files:
            return create_workspace(files, demo["documentation"], demo["name"], demo["joins"])
    except InvalidInput as error:
        raise HTTPException(422, str(error)) from error


@app.get("/api/demos/{demo_id}/files")
def download_demo_files(demo_id: str):
    demo = DEMO_DATA.get(demo_id)
    if demo is None or not demo.get("upload_only"):
        raise HTTPException(404, "No manual upload example for this dataset.")
    archive = BytesIO()
    with stage_demo(demo_id) as files, ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundle:
        for filename, path in files:
            bundle.write(path, arcname=filename)
        bundle.writestr("glossary.txt", demo["documentation"] + "\n")
    return Response(
        archive.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{demo_id}-demo.zip"'},
    )


@app.get("/api/workspace")
def load_workspace(key: WorkspaceHeader = None):
    store = get_store()
    workspace_id = identity(key)
    return {
        "workspace": public_workspace(store.get(workspace_id)),
        "history": store.history(workspace_id),
    }


@app.post("/api/workspace/approve")
def approve_workspace(approval: Approval, key: WorkspaceHeader = None):
    store = get_store()
    workspace_id = identity(key)
    workspace = store.get(workspace_id)
    if workspace.status == "ready":
        return {"workspace": public_workspace(workspace)}
    try:
        ready = creator.approve(workspace, approval)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    # Check again after embeddings, as the user could have deleted it in another tab.
    store.get(workspace_id)
    store.save(workspace_id, ready, expected_glossary_revision=workspace.glossary_revision)
    return {"workspace": public_workspace(ready)}


@app.patch("/api/workspace/glossary")
def update_glossary(glossary: GlossaryUpdate, key: WorkspaceHeader = None):
    store = get_store()
    workspace_id = identity(key)
    workspace = store.get(workspace_id)
    if workspace.status != "ready":
        raise HTTPException(409, "Create the assistant before editing its saved glossary.")
    if glossary.glossary_revision != workspace.glossary_revision:
        raise WorkspaceConflict
    try:
        updated = creator.edit_glossary(workspace, glossary)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if updated is not workspace:
        store.save(workspace_id, updated, expected_glossary_revision=workspace.glossary_revision)
    return {"workspace": public_workspace(updated)}


@app.post("/api/workspace/question")
def ask(question: Question, key: WorkspaceHeader = None):
    store = get_store()
    workspace_id = identity(key)
    workspace = store.get(workspace_id)
    if workspace.status != "ready":
        raise HTTPException(409, "Review the glossary and create the assistant first.")
    message = question.question.strip()
    if not message:
        raise HTTPException(422, "Enter a question.")
    history = store.history(workspace_id, limit=5)
    with store.database(workspace_id) as database:
        turn = query_agent.answer(workspace, database, message, history)
    store.append(workspace_id, turn)
    return turn


@app.delete("/api/workspace", status_code=204)
def delete_workspace(key: WorkspaceHeader = None):
    get_store().delete(identity(key))
    return Response(status_code=204)
