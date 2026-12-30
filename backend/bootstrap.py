import sys
import warnings
from contextlib import closing
from dataclasses import replace
from getpass import GetPassWarning, getpass

from backend import auth, settings
from backend.config import Config
from backend.db import Database, migrate
from backend.relations import recompute


def initialize_store(database: Database, config: Config) -> None:
    database.path.parent.mkdir(parents=True, exist_ok=True)
    with closing(database.connect(database.path)) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        migrate(conn, initialize=True)
    with database.write() as conn:
        auth.initialize_admin(conn, config)
        settings.initialize_settings(conn)
        recompute(conn, set())


def main() -> None:
    config = Config.from_env()
    if sys.stdin.isatty():
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            try:
                password = getpass("初始管理员密码：")
            except GetPassWarning:
                raise SystemExit("终端无法关闭回显，请通过不显示内容的管道输入密码") from None
    else:
        password = sys.stdin.readline(1026).rstrip("\r\n")
    try:
        initialize_store(Database(config), replace(config, admin_password=password))
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
    print("数据库已就绪")


if __name__ == "__main__":
    main()
