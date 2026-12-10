from typing import Literal

from pydantic import BaseModel, Field


class Column(BaseModel):
    name: str
    type: str


class Table(BaseModel):
    name: str
    file: str
    rows: int
    columns: list[Column]


class Join(BaseModel):
    left_table: str
    left_column: str
    right_table: str
    right_column: str
    reason: str = ""


class Note(BaseModel):
    id: str
    text: str
    source: Literal["provided", "inferred", "confirmed"]


class Workspace(BaseModel):
    name: str
    tables: list[Table]
    status: Literal["draft", "ready"] = "draft"
    notes: list[Note] = Field(default_factory=list)
    joins: list[Join] = Field(default_factory=list)
    vectors: list[list[float]] = Field(default_factory=list)
    embedding_model: str | None = None
    glossary_revision: int = 0
    setup_message: str = ""


class ColumnDraft(BaseModel):
    table: str
    column: str
    description: str


class SetupDraft(BaseModel):
    descriptions: list[ColumnDraft]
    joins: list[Join]


class NoteEdit(BaseModel):
    id: str
    text: str = Field(max_length=1600)
    confirmed: bool = False


class GlossaryEdit(BaseModel):
    notes: list[NoteEdit] = Field(default_factory=list, max_length=160)
    new_notes: str = Field(default="", max_length=8000)


class Approval(GlossaryEdit):
    joins: list[Join] = Field(default_factory=list, max_length=12)


class GlossaryUpdate(GlossaryEdit):
    notes: list[NoteEdit] = Field(max_length=160)
    glossary_revision: int = Field(ge=0)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1200)


class QueryPlan(BaseModel):
    action: Literal["query", "clarify", "unanswerable"]
    sql: str = ""
    message: str = ""


class ResultVerification(BaseModel):
    action: Literal["pass", "retry", "clarify"]
    message: str


class Explanation(BaseModel):
    answer: str


class Result(BaseModel):
    columns: list[str]
    rows: list[list]
    truncated: bool


class Step(BaseModel):
    name: str
    detail: str


class Turn(BaseModel):
    question: str
    answer: str
    status: Literal["answered", "clarify", "unanswerable", "query_failed"]
    sql: str | None = None
    result: Result | None = None
    evidence: list[Note] = Field(default_factory=list)
    steps: list[Step] = Field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
