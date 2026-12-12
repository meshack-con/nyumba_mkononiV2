from collections.abc import Generator

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Settings(BaseSettings):
    database_url: str
    jwt_secret_key: str
    jwt_expire_minutes: int = 60
    cors_origins: str = "http://localhost:3000,http://localhost:8080"
    cloudinary_cloud_name: str = ""
    cloudinary_api_key: str = ""
    cloudinary_api_secret: str = ""

    # --- PigaPay (malipo ya ada ya kutangaza nyumba) ---------------------
    # Funguo zinapatikana PigaPay Dashboard -> API Keys. Anza na test key
    # (pp_test_...): hakuna pesa halisi inayosogea. Kisha tengeneza live key
    # (pp_live_...) na webhook secret yake (whsec_...) - kila key ina secret yake.
    pigapay_api_key: str = ""
    pigapay_webhook_secret: str = ""
    pigapay_base_url: str = "https://pay.pigatech.com/api/v1"
    # Ada ya kutangaza nyumba moja (seller analipa hii kabla tangazo halijapokelewa).
    property_listing_fee: int = 5000
    property_listing_currency: str = "TZS"

    # --- Msaidizi wa AI (Groq) - key hii inakaa upande wa server PEKEE,
    # haiwahi kutumwa kwenda kwenye Flutter web build, hivyo haionekani
    # kwenye browser ya mtumiaji. ------------------------------------
    groq_api_key: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("*", mode="before")
    @classmethod
    def _strip_whitespace(cls, value):
        # Env vars zilizowekwa kwenye Render (au popote) mara nyingi
        # zinakuja na "\n" au nafasi mwishoni pale zinapo-copy-paste -
        # HTTP haikubali "\n" kwenye header value, hivyo httpx inatupa
        # "Illegal header value". Hii inasafisha thamani ZOTE za string
        # mara moja badala ya kila mahali kwenye msimbo.
        if isinstance(value, str):
            return value.strip()
        return value


settings = Settings()
engine = create_engine(settings.database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
