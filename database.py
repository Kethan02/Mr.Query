import csv
import json
import re
from pathlib import Path
from threading import Timer

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from models import Column, Join, Result, Table

MAX_CSV_FILES = 3
MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_COLUMNS = 40
MAX_ROWS_RETURNED = 50
MAX_RESULT_BYTES = 75000
QUERY_TIMEOUT = 8


class InvalidInput(ValueError):
    pass


class QueryRejected(ValueError):
    pass


def identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def table_name(filename: str) -> str:
    name = re.sub(r"[^a-z0-9]+", "_", Path(filename).stem.lower()).strip("_")
    if not name:
        raise InvalidInput("Use a CSV filename containing a letter or number.")
    return name[:60]


def check_csv(path: Path) -> None:
    # Use a real CSV reader so a header with quoted commas is counted correctly.
    try:
        with path.open(encoding="utf-8-sig", newline="") as source:
            header = next(csv.reader(source, strict=True), [])
    except (UnicodeError, csv.Error) as error:
        raise InvalidInput("Upload a UTF-8 CSV with a valid header row.") from error
    if not 1 <= len(header) <= MAX_COLUMNS:
        raise InvalidInput(f"Each CSV needs between 1 and {MAX_COLUMNS} columns.")
    if any(not name.strip() or len(name) > 100 or "\x00" in name for name in header):
        raise InvalidInput("Column headers must be nonempty and at most 100 characters.")
    if len({name.casefold() for name in header}) != len(header):
        raise InvalidInput("Column headers must be unique within each file.")


def build_database(
    destination: Path, files: list[tuple[str, Path]]
) -> tuple[list[Table], dict[str, dict[str, list[str]]]]:
    tables: list[Table] = []
    examples: dict[str, dict[str, list[str]]] = {}
    if len({table_name(name) for name, _ in files}) != len(files):
        raise InvalidInput("Give the CSV files distinct names.")
    with duckdb.connect(str(destination), config={"threads": 2, "memory_limit": "256MB"}) as connection:
        for filename, path in files:
            check_csv(path)
            name = table_name(filename)
            quoted = identifier(name)
            try:
                connection.execute(
                    f"CREATE TABLE {quoted} AS SELECT * FROM read_csv(?, "
                    "header = true, delim = ',', sample_size = -1, strict_mode = true)",
                    [str(path)],
                )
                columns = [
                    Column(name=column, type=dtype)
                    for column, dtype, *_ in connection.execute(f"DESCRIBE {quoted}").fetchall()
                ]
                count = connection.execute(f"SELECT count(*) FROM {quoted}").fetchone()[0]
                if not count:
                    raise InvalidInput(f"{filename} has a header but no data rows.")
                sample = connection.execute(f"SELECT * FROM {quoted} LIMIT 8").fetchall()
            except duckdb.Error as error:
                raise InvalidInput(f"Could not import {filename}. Check the CSV format and column types.") from error
            examples[name] = {
                column.name: list(dict.fromkeys(str(row[i])[:50] for row in sample if row[i] is not None))[:3]
                for i, column in enumerate(columns)
            }
            tables.append(Table(name=name, file=filename, rows=count, columns=columns))
    return tables, examples


def validate_join(join: Join, tables: list[Table]) -> bool:
    columns = {table.name: {column.name for column in table.columns} for table in tables}
    return (
        join.left_table != join.right_table
        and join.left_column in columns.get(join.left_table, set())
        and join.right_column in columns.get(join.right_table, set())
    )


def validate_sql(sql: str, tables: list[Table], joins: list[Join]) -> str:
    if not sql.strip() or len(sql) > 8000:
        raise QueryRejected("The SQL query was empty or too long.")
    try:
        statements = [statement for statement in sqlglot.parse(sql, read="duckdb") if statement is not None]
    except (sqlglot.errors.SqlglotError, ValueError) as error:
        raise QueryRejected("The SQL could not be parsed as DuckDB SQL.") from error
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        raise QueryRejected("Run exactly one read-only SELECT query.")
    statement = statements[0]
    allowed = {table.name.casefold() for table in tables}
    sources: set[str] = set()
    try:
        for scope in traverse_scope(statement):
            for source in scope.sources.values():
                if isinstance(source, exp.Table):
                    if (
                        not isinstance(source.this, exp.Identifier)
                        or source.catalog
                        or source.db
                        or source.name.casefold() not in allowed
                    ):
                        raise QueryRejected("Queries can only read tables in this workspace.")
                    sources.add(source.name.casefold())
            if any(
                isinstance(item, exp.Table) and not isinstance(item.this, exp.Identifier)
                for item in scope.tables
            ):
                raise QueryRejected("Table functions are disabled in workspace queries.")
    except sqlglot.errors.SqlglotError as error:
        raise QueryRejected("Could not resolve the query's table references.") from error
    if not sources:
        raise QueryRejected("The query must read at least one table in this workspace.")
    if len(sources) > 1:
        connected = {next(iter(sources))}
        edges = [
            {join.left_table.casefold(), join.right_table.casefold()} for join in joins
        ]
        for _ in sources:
            for edge in edges:
                if edge <= sources and edge & connected:
                    connected.update(edge)
        if connected != sources:
            raise QueryRejected("Confirm the relationships between these tables first.")
    return statement.sql(dialect="duckdb", comments=False)


def run_sql(path: Path, sql: str, tables: list[Table], joins: list[Join]) -> tuple[str, Result]:
    query = validate_sql(sql, tables, joins)
    config = {
        "enable_external_access": False,
        "lock_configuration": True,
        "memory_limit": "128MB",
        "threads": 1,
    }
    with duckdb.connect(str(path), read_only=True, config=config) as connection:
        timer = Timer(QUERY_TIMEOUT, connection.interrupt)
        timer.start()
        try:
            # Limit applied outside the model's query, after aggregations and sorting.
            cursor = connection.execute(f"SELECT * FROM ({query}) AS result LIMIT {MAX_ROWS_RETURNED + 1}")
            columns = [column[0] for column in cursor.description]
            rows = cursor.fetchmany(MAX_ROWS_RETURNED + 1)
        finally:
            timer.cancel()
            timer.join()
    returned = []
    size = 0
    for row in rows[:MAX_ROWS_RETURNED]:
        preview = [
            value if isinstance(value, (bool, int, float)) or value is None else str(value)[:250]
            for value in row
        ]
        serialized = json.dumps(preview, ensure_ascii=False)
        size += len(serialized.encode("utf-8"))
        if size > MAX_RESULT_BYTES:
            break
        returned.append(json.loads(serialized, parse_constant=lambda _: None))
    return query, Result(
        columns=columns,
        rows=returned,
        truncated=len(rows) > len(returned),
    )
