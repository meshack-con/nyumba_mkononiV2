"""Mipangilio ya mfumo inayoweza kubadilishwa na admin (jedwali app_settings)."""
from sqlalchemy.orm import Session

from .database import settings
from .models import AppSetting


def get_setting(db: Session, key: str, default: str = "") -> str:
    row = db.get(AppSetting, key)
    return row.value if row is not None else default


def set_setting(db: Session, key: str, value) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=str(value)))
    else:
        row.value = str(value)


def _int(db: Session, key: str, default: int) -> int:
    try:
        return int(get_setting(db, key, str(default)))
    except ValueError:
        return default


def listing_fee(db: Session) -> int:
    return _int(db, "listing_fee", settings.property_listing_fee)


def listing_days(db: Session) -> int:
    """Siku ambazo tangazo linakaa hewani baada ya kuidhinishwa. 0 = halikwishi."""
    return _int(db, "listing_days", 0)


def banned_words(db: Session) -> list[str]:
    raw = get_setting(db, "banned_words", "")
    return [w.strip().lower() for w in raw.replace("\n", ",").split(",") if w.strip()]
