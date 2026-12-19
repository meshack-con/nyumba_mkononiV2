from datetime import datetime
from enum import Enum
from sqlalchemy import Boolean, DateTime, Enum as SqlEnum, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .database import Base
class UserRole(str, Enum):
    BUYER = "buyer"
    SELLER = "seller"
class PropertyType(str, Enum):
    CHUMBA = "chumba"
    NYUMBA = "nyumba"
    KIWANJA = "kiwanja"
class PropertyMode(str, Enum):
    RENT = "rent"
    SALE = "sale"
class PropertyStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
class NotificationType(str, Enum):
    PLATFORM = "platform"
    OWNER = "owner"
class PaymentPurpose(str, Enum):
    PROPERTY_LISTING = "property_listing"
class PaymentStatus(str, Enum):
    PENDING = "pending"
    SUCCESSFUL = "successful"
    FAILED = "failed"
class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    jina_kamili: Mapped[str] = mapped_column(String(150))
    namba_ya_simu: Mapped[str] = mapped_column(String(30))
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[UserRole] = mapped_column(SqlEnum(UserRole, name="user_role"))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    eneo: Mapped[str | None] = mapped_column(String(150), nullable=True)
    profile_picha_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    banned_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ban_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    admin_role: Mapped[str | None] = mapped_column(String(20), nullable=True)  # super | moderator (None = super)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    properties: Mapped[list["Property"]] = relationship(back_populates="owner")
    favorites: Mapped[list["Favorite"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    feedback: Mapped[list["Feedback"]] = relationship(cascade="all, delete-orphan")

class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    message: Mapped[str] = mapped_column(Text)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    admin_reply: Mapped[str | None] = mapped_column(Text, nullable=True)
    replied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

class Property(Base):
    __tablename__ = "properties"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    jina: Mapped[str] = mapped_column(String(180))
    aina: Mapped[PropertyType] = mapped_column(SqlEnum(PropertyType, name="property_type"))
    mode: Mapped[PropertyMode] = mapped_column(SqlEnum(PropertyMode, name="property_mode"))
    price: Mapped[int] = mapped_column(Integer)
    location_label: Mapped[str] = mapped_column(String(180))
    latitude: Mapped[float]
    longitude: Mapped[float]
    has_wifi: Mapped[bool] = mapped_column(Boolean, default=False)
    car_parking: Mapped[bool] = mapped_column(Boolean, default=False)
    indoor_toilet: Mapped[bool] = mapped_column(Boolean, default=False)
    has_electricity: Mapped[bool] = mapped_column(Boolean, default=False)
    water_inside: Mapped[bool] = mapped_column(Boolean, default=False)
    water_nearby: Mapped[bool] = mapped_column(Boolean, default=False)
    furnished: Mapped[bool] = mapped_column(Boolean, default=False)
    swimming_pool: Mapped[bool] = mapped_column(Boolean, default=False)
    view_count: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[str] = mapped_column(Text)
    photo_urls: Mapped[list[str]] = mapped_column(JSON)
    verification_doc_url: Mapped[str] = mapped_column(String(500))
    status: Mapped[PropertyStatus] = mapped_column(SqlEnum(PropertyStatus, name="property_status"), default=PropertyStatus.PENDING)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    featured: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    reject_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    owner: Mapped[User] = relationship(back_populates="properties")
    favorites: Mapped[list["Favorite"]] = relationship(back_populates="property", cascade="all, delete-orphan")
    messages: Mapped[list["Message"]] = relationship(cascade="all, delete-orphan")
class Favorite(Base):
    __tablename__ = "favorites"
    __table_args__ = (UniqueConstraint("user_id", "property_id", name="uq_favorite_user_property"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("properties.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    user: Mapped[User] = relationship(back_populates="favorites")
    property: Mapped[Property] = relationship(back_populates="favorites")
class LoginEvent(Base):
    __tablename__ = "login_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[UserRole] = mapped_column(SqlEnum(UserRole, name="user_role"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
class Message(Base):
    __tablename__ = "messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("properties.id", ondelete="CASCADE"), index=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    receiver_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    property: Mapped["Property"] = relationship(back_populates="messages")
    sender: Mapped["User"] = relationship(foreign_keys=[sender_id])
    receiver: Mapped["User"] = relationship(foreign_keys=[receiver_id])
class Payment(Base):
    """Malipo ya ada ya kutangaza nyumba (TZS 5,000) kupitia ClickPesa.

    Mpangishaji/muuzaji analipa KABLA hajaweza kutuma tangazo jipya la
    nyumba - `tx_ref` ndio kiungo kati ya malipo haya na ClickPesa, na
    `property_id` inajazwa pale tangazo linapotengenezwa kwa kutumia
    malipo haya (ili tx_ref moja isitumike mara mbili)."""
    __tablename__ = "payments"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tx_ref: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    charge_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    purpose: Mapped[PaymentPurpose] = mapped_column(SqlEnum(PaymentPurpose, name="payment_purpose"), default=PaymentPurpose.PROPERTY_LISTING)
    amount: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(10), default="TZS")
    status: Mapped[PaymentStatus] = mapped_column(SqlEnum(PaymentStatus, name="payment_status"), default=PaymentStatus.PENDING)
    property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    user: Mapped["User"] = relationship()
class Notification(Base):
    """Arifa kutoka kwa platform yenyewe (Nyumba Mkononi) kwenda kwa
    mtumiaji - mfano: tangazo limeruhusiwa/limekataliwa, karibu, n.k.
    Arifa za ujumbe kutoka kwa mmiliki wa nyumba zinatumia Message/
    conversations moja kwa moja - hazihitaji rekodi hapa."""
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

class AdminMessage(Base):
    """Ujumbe wa admin (kichwa: Nyumba Mkononi) - rekodi ya historia."""
    __tablename__ = "admin_messages"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    target: Mapped[str] = mapped_column(String(60))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

class PageEvent(Base):
    """Kila ukurasa unaofunguliwa (view) au kuachwa (exit) - wageni na watumiaji."""
    __tablename__ = "page_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    visitor_id: Mapped[str] = mapped_column(String(64), index=True)
    page: Mapped[str] = mapped_column(String(200), index=True)
    event: Mapped[str] = mapped_column(String(10))
    logged_in: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    """Kumbukumbu ya kila hatua ya admin (nani alifanya nini, lini)."""
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    admin_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    admin_name: Mapped[str] = mapped_column(String(50))
    action: Mapped[str] = mapped_column(String(60), index=True)
    target_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    target_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class Report(Base):
    """Ripoti ya mtumiaji dhidi ya tangazo au mtumiaji mwingine (utapeli n.k.)."""
    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    reporter_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id", ondelete="SET NULL"), nullable=True, index=True)
    reported_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    reason: Mapped[str] = mapped_column(String(60))
    details: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)  # open | resolved | dismissed
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AppSetting(Base):
    """Mipangilio inayobadilishwa na admin bila ku-deploy upya (ada, muda wa tangazo, maneno yaliyokatazwa)."""
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")
