import hashlib
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from threading import Condition, local

from fastapi import Request

from backend.config import Config

APPLICATION_ID = 0x52454C53
MIGRATIONS = Path(__file__).with_name("migrations")
LEDGER_SQL = (
    "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, sha256 TEXT NOT NULL) STRICT"
)


class DatabaseError(Exception):
    pass


class Connection(sqlite3.Connection):
    secret_key: bytes


class Database:
    def __init__(self, config: Config):
        self.path = config.database
        self._key = config.secret_key
        self._gate = Condition()
        self._active = 0
        self._exclusive = False
        self._worker = local()

    def connect(self, path: Path, *, readonly: bool = False) -> Connection:
        uri = f"{path.as_uri()}?mode=ro" if readonly else path.as_uri()
        conn = sqlite3.connect(uri, uri=True, factory=Connection, isolation_level=None)
        try:
            conn.secret_key = self._key
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA trusted_schema = OFF")
            conn.execute("PRAGMA foreign_keys = ON")
            if readonly:
                conn.execute("PRAGMA query_only = ON")
        except BaseException:
            conn.close()
            raise
        return conn

    @contextmanager
    def activity(self) -> Iterator[None]:
        """同步后台任务可在同一线程中保持活动状态，直至该步完成。"""
        if getattr(self._worker, "active", False):
            yield
            return
        with self._gate:
            self._gate.wait_for(lambda: not self._exclusive)
            self._active += 1
        self._worker.active = True
        try:
            yield
        finally:
            self._worker.active = False
            with self._gate:
                self._active -= 1
                self._gate.notify_all()

    @contextmanager
    def exclusive(self) -> Iterator[Connection]:
        """等待事务及后台任务排空，切换期间暂停新连接。"""
        if getattr(self._worker, "active", False):
            raise RuntimeError("数据库活动结束后才能切换")
        with self._gate:
            self._gate.wait_for(lambda: not self._exclusive)
            self._exclusive = True
        try:
            with self._gate:
                self._gate.wait_for(lambda: self._active == 0)
            with closing(self.connect(self.path)) as conn:
                yield conn
        finally:
            with self._gate:
                self._exclusive = False
                self._gate.notify_all()

    @contextmanager
    def read(self) -> Iterator[Connection]:
        with self.activity(), closing(self.connect(self.path, readonly=True)) as conn:
            conn.execute("BEGIN")
            yield conn

    @contextmanager
    def write(self) -> Iterator[Connection]:
        with self.activity(), closing(self.connect(self.path)) as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise


def migration_files() -> list[tuple[int, str, str]]:
    migrations = []
    for version, path in enumerate(sorted(MIGRATIONS.glob("*.sql")), start=1):
        if not path.name.startswith(f"{version:04d}_"):
            raise DatabaseError("迁移编号不连续")
        sql = path.read_text(encoding="utf-8")
        migrations.append((version, sql, hashlib.sha256(sql.encode("utf-8")).hexdigest()))
    if not migrations:
        raise DatabaseError("缺少数据库迁移")
    return migrations


def database_version(conn: sqlite3.Connection, migrations: list[tuple[int, str, str]]) -> int:
    if conn.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
        raise DatabaseError("文件不是脉络数据库")
    applied = conn.execute(
        "SELECT version, sha256 FROM schema_migrations ORDER BY version"
    ).fetchall()
    if len(applied) > len(migrations) or any(
        tuple(row) != (version, digest) for row, (version, _, digest) in zip(applied, migrations)
    ):
        raise DatabaseError("数据库迁移版本不兼容")
    return len(applied)


def migrate(conn: sqlite3.Connection, *, initialize: bool = False, target: int | None = None):
    migrations = migration_files()
    if initialize and conn.execute("PRAGMA application_id").fetchone()[0] == 0:
        if conn.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            raise DatabaseError("已有数据库不是脉络数据库")
        conn.executescript(
            f"BEGIN IMMEDIATE; PRAGMA application_id = {APPLICATION_ID}; {LEDGER_SQL}; COMMIT;"
        )
    version = database_version(conn, migrations)
    for number, sql, digest in migrations[version:target]:
        conn.executescript(
            f"BEGIN IMMEDIATE;\n{sql}\n"
            f"INSERT INTO schema_migrations VALUES ({number}, '{digest}');\nCOMMIT;"
        )


def get_db(request: Request) -> Database:
    return request.app.state.database


@contextmanager
def read_db(request: Request) -> Iterator[Connection]:
    from backend.auth import session_in_connection

    with get_db(request).read() as conn:
        session_in_connection(conn, request)
        yield conn


@contextmanager
def write_db(request: Request) -> Iterator[Connection]:
    from backend.auth import session_in_connection

    with get_db(request).write() as conn:
        session_in_connection(conn, request)
        yield conn
