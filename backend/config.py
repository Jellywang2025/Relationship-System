import base64
import binascii
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Config:
    database: Path
    secret_key: bytes = field(repr=False)
    admin_username: str | None
    admin_password: str | None = field(repr=False)
    public_origin: str | None
    frontend_dir: Path

    @classmethod
    def from_env(cls):
        raw_key = os.getenv("APP_SECRET_KEY", "")
        try:
            key = base64.b64decode(raw_key, altchars=b"-_", validate=True)
            if len(key) != 32 or base64.urlsafe_b64encode(key).decode("ascii") != raw_key:
                raise ValueError
        except (ValueError, binascii.Error):
            raise RuntimeError("APP_SECRET_KEY 必须是 32 字节的 URL-safe Base64 主密钥") from None

        origin = os.getenv("APP_PUBLIC_ORIGIN") or None
        if origin:
            try:
                parsed = urlsplit(origin)
                valid = (
                    origin == f"{parsed.scheme}://{parsed.netloc}"
                    and parsed.scheme in {"http", "https"}
                    and parsed.hostname
                    and parsed.username is None
                    and parsed.password is None
                    and parsed.port != 0
                    and not any(ch.isspace() or ch in "%\\," for ch in origin)
                )
            except ValueError:
                valid = False
            if not valid:
                raise RuntimeError("APP_PUBLIC_ORIGIN 必须是完整的 HTTP 或 HTTPS 源")

        return cls(
            database=Path(os.getenv("APP_DB_PATH", "data/relationship.sqlite")).resolve(),
            secret_key=key,
            admin_username=os.getenv("APP_ADMIN_USERNAME"),
            admin_password=os.getenv("APP_ADMIN_PASSWORD"),
            public_origin=origin,
            frontend_dir=Path(os.getenv("APP_FRONTEND_DIR", "frontend/dist")).resolve(),
        )
