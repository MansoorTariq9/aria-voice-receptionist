import os
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    realtime_model: str = os.getenv("OPENAI_REALTIME_MODEL", "gpt-live-1.1")
    orchestrator_model: str = os.getenv("ORCHESTRATOR_MODEL", "gpt-4o-mini")
    database_url: str = os.getenv("DATABASE_URL", "")
    calendar_timezone: str = os.getenv("CALENDAR_TIMEZONE", "UTC")
    google_token_json: str = os.getenv("GOOGLE_TOKEN_JSON", "")
    crm_webhook_url: str = os.getenv("CRM_WEBHOOK_URL", "")
    base_dir: Path = BASE_DIR
    static_dir: Path = BASE_DIR / "static"
    db_path: Path = BASE_DIR / "receptionist.db"
    credentials_path: Path = BASE_DIR / "credentials.json"
    token_path: Path = BASE_DIR / "token.json"

    def get_tz(self) -> ZoneInfo:
        try:
            return ZoneInfo(self.calendar_timezone.strip())
        except ZoneInfoNotFoundError:
            return ZoneInfo("UTC")


settings = Settings()
