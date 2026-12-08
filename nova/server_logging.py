"""NOVA 애플리케이션 파일 로그 설정."""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG_DIR = ROOT / "logs"
LOG_FILE = LOG_DIR / "server.log"


def configure_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=2_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    )
    handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(
        isinstance(item, RotatingFileHandler)
        and getattr(item, "baseFilename", "") == str(LOG_FILE)
        for item in root.handlers
    ):
        root.addHandler(handler)

    logging.getLogger("nova").info("NOVA application logging ready")
