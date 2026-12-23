"""Admin v2: malipo, mapitio ya matangazo, audit log, ripoti, maoni, takwimu,
mipangilio na usimamizi wa waadmin (super-admin / moderator).

Njia zote ziko chini ya /admin/v2 na zinalindwa na `ensure_admin`; zile za
pesa, mipangilio na waadmin zinahitaji `ensure_super`.
"""
import csv
import io
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import pigapay
from .app_settings import banned_words, get_setting, listing_days, listing_fee, set_setting
from .auth import ensure_admin, ensure_super, get_current_user, hash_password
from .database import get_db
from .models import (
    AuditLog, Feedback, LoginEvent, Notification, PageEvent, Payment, PaymentStatus,
    Property, PropertyMode, PropertyStatus, PropertyType, Report, User, UserRole,
)
from .payments import _apply_live_status

router = APIRouter(prefix="/admin/v2", tags=["admin-v2"], dependencies=[Depends(ensure_admin)])
public_router = APIRouter(tags=["reports"])


def now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def audit(db: Session, admin: User, action: str, target_type: str | None = None, target_id: int | None = None, detail: str = "") -> None:
    db.add(AuditLog(admin_id=admin.id, admin_name=admin.username, action=action,
                    target_type=target_type, target_id=target_id, detail=detail[:2000]))


def _role(u: User) -> str:
    return (u.admin_role or "super") if u.is_admin else ""


@router.get("/me")
def me(admin: User = Depends(ensure_admin)):
    return {"id": admin.id, "username": admin.username, "jina": admin.jina_kamili, "simu": admin.namba_ya_simu, "admin_role": _role(admin)}


# ======================= Mipangilio =======================

class SettingsIn(BaseModel):
    listing_fee: int = Field(ge=0, le=10_000_000)
    listing_days: int = Field(ge=0, le=3650)
    banned_words: str = Field(default="", max_length=4000)


@router.get("/settings")
def get_settings(db: Session = Depends(get_db), _: User = Depends(ensure_super)):
    return {"listing_fee": listing_fee(db), "listing_days": listing_days(db),
            "banned_words": get_setting(db, "banned_words", "")}


@router.put("/settings")
def put_settings(p: SettingsIn, db: Session = Depends(get_db), admin: User = Depends(ensure_super)):
    set_setting(db, "listing_fee", p.listing_fee)
    set_setting(db, "listing_days", p.listing_days)
    set_setting(db, "banned_words", p.banned_words)
    audit(db, admin, "settings.update", "settings", None,
          f"ada={p.listing_fee}, siku={p.listing_days}, maneno_yaliyokatazwa={len(banned_words_list(p.banned_words))}")
    db.commit()
    return {"ok": True}


def banned_words_list(raw: str) -> list[str]:
    return [w.strip() for w in raw.replace("\n", ",").split(",") if w.strip()]


# ======================= Malipo =======================

def _pay_row(pay: Payment, user: User | None, prop: Property | None) -> dict:
    return {"id": pay.id, "tx_ref": pay.tx_ref, "charge_id": pay.charge_id, "amount": pay.amount,
            "currency": pay.currency, "status": pay.status.value, "created_at": pay.created_at,
            "user_id": pay.user_id, "user": user.jina_kamili if user else None,
            "username": user.username if user else None, "simu": user.namba_ya_simu if user else None,
            "property_id": pay.property_id, "property": prop.jina if prop else None}


@router.get("/payments")
def list_payments(status: PaymentStatus | None = None, q: str | None = None, days: int | None = Query(None, ge=1, le=3650),
                  unused: bool = False, limit: int = Query(200, le=1000),
                  db: Session = Depends(get_db), _: User = Depends(ensure_super)):
    query = (select(Payment, User, Property).join(User, User.id == Payment.user_id)
             .outerjoin(Property, Property.id == Payment.property_id).order_by(Payment.created_at.desc()))
    if status:
        query = query.where(Payment.status == status)
    if days:
        query = query.where(Payment.created_at >= now() - timedelta(days=days))
    if unused:  # zimelipwa lakini hazijatumika kwenye tangazo
        query = query.where(Payment.status == PaymentStatus.SUCCESSFUL, Payment.property_id.is_(None))
    if q:
        like = f"%{q}%"
        query = query.where(or_(Payment.tx_ref.ilike(like), User.jina_kamili.ilike(like),
                                User.username.ilike(like), User.namba_ya_simu.ilike(like)))
    return [_pay_row(pay, u, pr) for pay, u, pr in db.execute(query.limit(limit)).all()]


@router.get("/payments/summary")
def payments_summary(db: Session = Depends(get_db), _: User = Depends(ensure_super)):
    n = now()
    today = n.replace(hour=0, minute=0, second=0, microsecond=0)
    starts = {"today": today, "week": today - timedelta(days=today.weekday()),
              "month": today.replace(day=1), "year": today.replace(month=1, day=1)}
    ok = Payment.status == PaymentStatus.SUCCESSFUL
    revenue = {k: db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(ok, Payment.created_at >= v)) or 0
               for k, v in starts.items()}
    revenue["total"] = db.scalar(select(func.coalesce(func.sum(Payment.amount), 0)).where(ok)) or 0
    counts = {s.value: db.scalar(select(func.count()).select_from(Payment).where(Payment.status == s)) or 0 for s in PaymentStatus}
    unused = db.scalar(select(func.count()).select_from(Payment).where(ok, Payment.property_id.is_(None))) or 0
    since = today - timedelta(days=29)
    rows = db.execute(select(Payment.created_at, Payment.amount).where(ok, Payment.created_at >= since)).all()
    per_day = {(since + timedelta(days=i)).strftime("%Y-%m-%d"): 0 for i in range(30)}
    for created, amount in rows:
        key = created.astimezone(timezone.utc).strftime("%Y-%m-%d")
        if key in per_day:
            per_day[key] += amount
    return {"revenue": revenue, "counts": counts, "paid_unused": unused,
            "daily": [{"day": d, "amount": a} for d, a in per_day.items()]}


@router.post("/payments/{pid}/verify")
async def verify_payment(pid: int, db: Session = Depends(get_db), admin: User = Depends(ensure_super)):
    """Uliza PigaPay hali halisi ya malipo yaliyokwama (pending) na usasishe."""
    pay = db.get(Payment, pid)
    if pay is None:
        raise HTTPException(404, "Malipo hayapatikani")
    try:
        live = await pigapay.get_payment_status(pay.tx_ref)
    except Exception as exc:  # PigaPayError / httpx
        raise HTTPException(502, f"Imeshindikana kuwasiliana na PigaPay: {exc}") from None
    if live is None:
        return {"status": pay.status.value, "message": "PigaPay haijaipata rekodi hii"}
    before = pay.status.value
    if pay.status == PaymentStatus.PENDING:
        _apply_live_status(pay, live)
    audit(db, admin, "payment.verify", "payment", pay.id, f"{pay.tx_ref}: {before} -> {pay.status.value} (PigaPay: {live['status']})")
    db.commit()
    return {"status": pay.status.value, "provider_status": live["status"], "message": live.get("failure_reason")}


# ======================= Matangazo =======================

def _prop(db: Session, pid: int) -> Property:
    p = db.get(Property, pid)
    if p is None:
        raise HTTPException(404, "Tangazo halipatikani")
    return p


def _prop_row(p: Property, owner: User | None) -> dict:
    return {"id": p.id, "jina": p.jina, "aina": p.aina.value, "mode": p.mode.value, "price": p.price,
            "location": p.location_label, "status": p.status.value, "featured": bool(p.featured),
            "views": p.view_count, "expires_at": p.expires_at, "created_at": p.created_at,
            "reject_reason": p.reject_reason, "thumb": (p.photo_urls or [None])[0],
            "owner_id": p.owner_id, "owner": owner.jina_kamili if owner else None,
            "owner_simu": owner.namba_ya_simu if owner else None}


@router.get("/properties/search")
def search_properties(status: PropertyStatus | None = None, aina: PropertyType | None = None, mode: PropertyMode | None = None,
                      q: str | None = None, location: str | None = None, min_price: int | None = None, max_price: int | None = None,
                      expiring_days: int | None = Query(None, ge=0, le=3650), featured: bool | None = None,
                      limit: int = Query(100, le=500), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    filters = []
    if status: filters.append(Property.status == status)
    if aina: filters.append(Property.aina == aina)
    if mode: filters.append(Property.mode == mode)
    if location: filters.append(Property.location_label.ilike(f"%{location}%"))
    if min_price is not None: filters.append(Property.price >= min_price)
    if max_price is not None: filters.append(Property.price <= max_price)
    if featured is not None: filters.append(Property.featured.is_(featured))
    if expiring_days is not None:  # zilizokwisha + zinazokwisha ndani ya siku N
        filters += [Property.expires_at.is_not(None), Property.expires_at <= now() + timedelta(days=expiring_days),
                    Property.status == PropertyStatus.APPROVED]
    if q:
        like = f"%{q}%"
        filters.append(or_(Property.jina.ilike(like), User.jina_kamili.ilike(like), User.username.ilike(like)))
    base = select(Property, User).join(User, User.id == Property.owner_id).where(*filters)
    total = db.scalar(select(func.count()).select_from(Property).join(User, User.id == Property.owner_id).where(*filters)) or 0
    order = Property.created_at.asc() if status == PropertyStatus.PENDING else Property.created_at.desc()
    rows = db.execute(base.order_by(order).limit(limit).offset(offset)).all()
    return {"total": total, "items": [_prop_row(p, u) for p, u in rows]}


@router.get("/properties/{pid}/review")
def review_property(pid: int, db: Session = Depends(get_db)):
    p = _prop(db, pid)
    owner = db.get(User, p.owner_id)
    # --- marudio / udanganyifu ---
    others = db.execute(
        select(Property.id, Property.owner_id, Property.jina, Property.location_label, Property.price, Property.aina,
               Property.photo_urls, Property.verification_doc_url, Property.status)
        .where(Property.id != p.id).order_by(Property.id.desc()).limit(3000)).all()
    my_photos = set(p.photo_urls or [])
    dups = []
    for o in others:
        why = []
        if o.owner_id == p.owner_id and o.jina.strip().lower() == p.jina.strip().lower():
            why.append("Jina moja kutoka kwa mmiliki huyu huyu")
        if o.location_label == p.location_label and o.price == p.price and o.aina == p.aina:
            why.append("Eneo, bei na aina vinafanana")
        if my_photos and my_photos & set(o.photo_urls or []):
            why.append("Picha moja au zaidi zinarudiwa")
        if p.verification_doc_url and o.verification_doc_url == p.verification_doc_url:
            why.append("Hati ya uthibitisho inarudiwa" + ("" if o.owner_id == p.owner_id else " (WAMILIKI TOFAUTI!)"))
        if why:
            dups.append({"id": o.id, "jina": o.jina, "status": o.status.value, "owner_id": o.owner_id, "why": why})
        if len(dups) >= 10:
            break
    text_blob = f"{p.jina} {p.description}".lower()
    flagged = [w for w in banned_words(db) if w in text_blob]
    stats = dict(db.execute(select(Property.status, func.count()).where(Property.owner_id == p.owner_id).group_by(Property.status)).all())
    pay = db.scalar(select(Payment).where(Payment.property_id == p.id))
    reports = db.scalars(select(Report).where(Report.property_id == p.id).order_by(Report.id.desc()).limit(10)).all()
    row = _prop_row(p, owner)
    row.update({
        "description": p.description, "photos": p.photo_urls or [], "verification_doc_url": p.verification_doc_url,
        "latitude": p.latitude, "longitude": p.longitude,
        "amenities": {k: bool(getattr(p, k)) for k in ("has_wifi", "car_parking", "indoor_toilet", "has_electricity",
                                                         "water_inside", "water_nearby", "furnished", "swimming_pool")},
        "owner_info": {"id": owner.id, "jina": owner.jina_kamili, "username": owner.username, "simu": owner.namba_ya_simu,
                       "joined": owner.created_at, "banned_until": owner.banned_until,
                       "properties": {k.value: v for k, v in stats.items()}} if owner else None,
        "payment": {"tx_ref": pay.tx_ref, "amount": pay.amount, "status": pay.status.value} if pay else None,
        "duplicates": dups, "flagged_words": flagged,
        "reports": [{"id": r.id, "reason": r.reason, "details": r.details, "status": r.status} for r in reports],
    })
    return row


def _approve(db: Session, p: Property, admin: User) -> None:
    p.status = PropertyStatus.APPROVED
    p.reject_reason = None
    days, n = listing_days(db), now()
    if days > 0 and (p.expires_at is None or _aware(p.expires_at) <= n):
        p.expires_at = n + timedelta(days=days)
    db.add(Notification(user_id=p.owner_id, title="Tangazo lako limeruhusiwa", property_id=p.id,
                        body=f"Tangazo lako la '{p.jina}' limepitishwa na sasa linaonekana kwa umma."))
    audit(db, admin, "property.approve", "property", p.id, p.jina)


def _reject(db: Session, p: Property, admin: User, reason: str) -> None:
    p.status = PropertyStatus.REJECTED
    p.reject_reason = reason
    db.add(Notification(user_id=p.owner_id, title="Tangazo lako halikuruhusiwa", property_id=p.id,
                        body=f"Tangazo lako la '{p.jina}' limekataliwa. Sababu: {reason}"))
    audit(db, admin, "property.reject", "property", p.id, f"{p.jina} — {reason}")


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/properties/{pid}/approve")
def approve(pid: int, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    p = _prop(db, pid)
    _approve(db, p, admin)
    db.commit()
    return {"ok": True, "expires_at": p.expires_at}


@router.post("/properties/{pid}/reject")
def reject(pid: int, body: ReasonIn, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    _reject(db, _prop(db, pid), admin, body.reason.strip())
    db.commit()
    return {"ok": True}


class BulkIn(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=200)
    action: str = Field(pattern="^(approve|reject)$")
    reason: str | None = Field(default=None, max_length=500)


@router.post("/properties/bulk")
def bulk(body: BulkIn, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    if body.action == "reject" and not (body.reason and len(body.reason.strip()) >= 3):
        raise HTTPException(400, "Sababu ya kukataa inahitajika")
    done = 0
    for p in db.scalars(select(Property).where(Property.id.in_(body.ids))):
        if body.action == "approve" and p.status != PropertyStatus.APPROVED:
            _approve(db, p, admin); done += 1
        elif body.action == "reject" and p.status != PropertyStatus.REJECTED:
            _reject(db, p, admin, body.reason.strip()); done += 1
    audit(db, admin, f"property.bulk_{body.action}", "property", None, f"ids={body.ids} imefanikiwa={done}")
    db.commit()
    return {"done": done}


@router.post("/properties/{pid}/hide")
def hide(pid: int, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    p = _prop(db, pid)
    p.status = PropertyStatus.EXPIRED
    audit(db, admin, "property.hide", "property", p.id, p.jina)
    db.commit()
    return {"ok": True}


class DaysIn(BaseModel):
    days: int = Field(ge=1, le=3650)


@router.post("/properties/{pid}/extend")
def extend(pid: int, body: DaysIn, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    """Ongeza muda; pia linarudisha tangazo lililofichwa/lililokwisha (status → approved)."""
    p = _prop(db, pid)
    start = max(now(), _aware(p.expires_at) or now())
    p.expires_at = start + timedelta(days=body.days)
    if p.status == PropertyStatus.EXPIRED:
        p.status = PropertyStatus.APPROVED
    audit(db, admin, "property.extend", "property", p.id, f"{p.jina}: +{body.days} siku")
    db.commit()
    return {"ok": True, "expires_at": p.expires_at}


class FeatureIn(BaseModel):
    featured: bool


@router.post("/properties/{pid}/feature")
def feature(pid: int, body: FeatureIn, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    p = _prop(db, pid)
    p.featured = body.featured
    audit(db, admin, "property.feature" if body.featured else "property.unfeature", "property", p.id, p.jina)
    db.commit()
    return {"ok": True}


class PropEditIn(BaseModel):
    jina: str | None = Field(default=None, min_length=2, max_length=180)
    price: int | None = Field(default=None, ge=0)
    location_label: str | None = Field(default=None, min_length=2, max_length=180)
    description: str | None = Field(default=None, min_length=1)


@router.patch("/properties/{pid}")
def edit_property(pid: int, body: PropEditIn, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    p = _prop(db, pid)
    changes = body.model_dump(exclude_none=True)
    for k, v in changes.items():
        setattr(p, k, v)
    audit(db, admin, "property.edit", "property", p.id, ", ".join(changes) or "hakuna mabadiliko")
    db.commit()
    return {"ok": True}


@router.delete("/properties/{pid}", status_code=204)
def delete_property(pid: int, reason: str | None = None, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    p = _prop(db, pid)
    if reason:
        db.add(Notification(user_id=p.owner_id, title="Tangazo lako limeondolewa",
                            body=f"Tangazo lako la '{p.jina}' limeondolewa. Sababu: {reason}"))
    audit(db, admin, "property.delete", "property", p.id, f"{p.jina}" + (f" — {reason}" if reason else ""))
    db.delete(p)
    db.commit()


# ======================= Watumiaji =======================

def _user(db: Session, uid: int) -> User:
    u = db.get(User, uid)
    if u is None or u.is_admin:
        raise HTTPException(404, "Mtumiaji hapatikani")
    return u


@router.get("/users")
def list_users(role: UserRole | None = None, q: str | None = None, banned: bool | None = None, db: Session = Depends(get_db)):
    query = select(User).where(User.is_admin.is_not(True))
    if role: query = query.where(User.role == role)
    if q:
        like = f"%{q}%"
        query = query.where(or_(User.jina_kamili.ilike(like), User.username.ilike(like), User.namba_ya_simu.ilike(like)))
    if banned is True: query = query.where(User.banned_until > now())
    if banned is False: query = query.where(or_(User.banned_until.is_(None), User.banned_until <= now()))
    users = list(db.scalars(query.order_by(User.created_at.desc()).limit(500)))
    ids = [u.id for u in users]
    props = dict(db.execute(select(Property.owner_id, func.count()).where(Property.owner_id.in_(ids)).group_by(Property.owner_id)).all())
    reps = dict(db.execute(select(Report.reported_user_id, func.count())
                           .where(Report.reported_user_id.in_(ids), Report.status == "open").group_by(Report.reported_user_id)).all())
    n = now()
    return [{"id": u.id, "jina": u.jina_kamili, "username": u.username, "simu": u.namba_ya_simu, "role": u.role.value,
             "created_at": u.created_at, "banned": bool(u.banned_until and _aware(u.banned_until) > n), "banned_until": u.banned_until,
             "properties": props.get(u.id, 0), "open_reports": reps.get(u.id, 0)} for u in users]


@router.get("/users/{uid}")
def user_profile(uid: int, db: Session = Depends(get_db)):
    u = _user(db, uid)
    props = db.scalars(select(Property).where(Property.owner_id == uid).order_by(Property.created_at.desc()).limit(100)).all()
    pays = db.scalars(select(Payment).where(Payment.user_id == uid).order_by(Payment.created_at.desc()).limit(50)).all()
    against = db.scalars(select(Report).where(Report.reported_user_id == uid).order_by(Report.id.desc()).limit(30)).all()
    filed = db.scalar(select(func.count()).select_from(Report).where(Report.reporter_id == uid)) or 0
    logins = db.scalar(select(func.count()).select_from(LoginEvent).where(LoginEvent.user_id == uid)) or 0
    last_login = db.scalar(select(func.max(LoginEvent.created_at)).where(LoginEvent.user_id == uid))
    return {"id": u.id, "jina": u.jina_kamili, "username": u.username, "simu": u.namba_ya_simu, "email": u.email,
            "role": u.role.value, "eneo": u.eneo, "created_at": u.created_at, "banned_until": u.banned_until,
            "ban_reason": u.ban_reason, "logins": logins, "last_login": last_login, "reports_filed": filed,
            "properties": [_prop_row(p, u) for p in props],
            "payments": [_pay_row(x, u, None) for x in pays],
            "reports_against": [{"id": r.id, "reason": r.reason, "details": r.details, "status": r.status,
                                 "created_at": r.created_at} for r in against]}


class BanIn(BaseModel):
    days: int = Field(ge=1, le=3650)
    reason: str = Field(min_length=3, max_length=300)


@router.post("/users/{uid}/ban")
def ban(uid: int, body: BanIn, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    u = _user(db, uid)
    u.banned_until = now() + timedelta(days=body.days)
    u.ban_reason = body.reason.strip()
    audit(db, admin, "user.ban", "user", u.id, f"{u.username}: siku {body.days} — {body.reason}")
    db.commit()
    return {"ok": True}


@router.post("/users/{uid}/unban")
def unban(uid: int, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    u = _user(db, uid)
    u.banned_until, u.ban_reason = None, None
    audit(db, admin, "user.unban", "user", u.id, u.username)
    db.commit()
    return {"ok": True}


@router.delete("/users/{uid}", status_code=204)
def delete_user(uid: int, db: Session = Depends(get_db), admin: User = Depends(ensure_super)):
    u = _user(db, uid)
    audit(db, admin, "user.delete", "user", u.id, f"{u.username} ({u.jina_kamili})")
    for prop in list(u.properties):
        db.delete(prop)
    db.delete(u)
    db.commit()


# ======================= Waadmin (super pekee) =======================

@router.get("/admins")
def list_admins(db: Session = Depends(get_db), _: User = Depends(ensure_super)):
    return [{"id": a.id, "username": a.username, "jina": a.jina_kamili, "simu": a.namba_ya_simu,
             "admin_role": _role(a), "created_at": a.created_at}
            for a in db.scalars(select(User).where(User.is_admin.is_(True)).order_by(User.id))]


class AdminIn(BaseModel):
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=128)
    jina_kamili: str = Field(min_length=2, max_length=150)
    namba_ya_simu: str = Field(default="-", max_length=30)
    admin_role: str = Field(pattern="^(super|moderator)$")


@router.post("/admins", status_code=201)
def create_admin(body: AdminIn, db: Session = Depends(get_db), admin: User = Depends(ensure_super)):
    if db.scalar(select(User.id).where(User.username == body.username)):
        raise HTTPException(409, "Username hii tayari inatumika")
    a = User(jina_kamili=body.jina_kamili, namba_ya_simu=body.namba_ya_simu, username=body.username,
             password_hash=hash_password(body.password), role=UserRole.BUYER, is_admin=True, admin_role=body.admin_role)
    db.add(a)
    db.flush()
    audit(db, admin, "admin.create", "user", a.id, f"{a.username} ({body.admin_role})")
    db.commit()
    return {"id": a.id}


class RoleIn(BaseModel):
    admin_role: str = Field(pattern="^(super|moderator)$")


@router.post("/admins/{aid}/role")
def set_admin_role(aid: int, body: RoleIn, db: Session = Depends(get_db), admin: User = Depends(ensure_super)):
    a = db.get(User, aid)
    if a is None or not a.is_admin:
        raise HTTPException(404, "Admin hapatikani")
    if a.id == admin.id:
        raise HTTPException(400, "Huwezi kubadilisha cheo chako mwenyewe")
    a.admin_role = body.admin_role
    audit(db, admin, "admin.role", "user", a.id, f"{a.username} → {body.admin_role}")
    db.commit()
    return {"ok": True}


@router.delete("/admins/{aid}", status_code=204)
def delete_admin(aid: int, db: Session = Depends(get_db), admin: User = Depends(ensure_super)):
    a = db.get(User, aid)
    if a is None or not a.is_admin:
        raise HTTPException(404, "Admin hapatikani")
    if a.id == admin.id:
        raise HTTPException(400, "Huwezi kujifuta mwenyewe")
    audit(db, admin, "admin.delete", "user", a.id, a.username)
    db.delete(a)
    db.commit()


# ======================= Ripoti =======================

class ReportIn(BaseModel):
    property_id: int | None = None
    user_id: int | None = None
    reason: str = Field(min_length=3, max_length=60)
    details: str = Field(default="", max_length=1000)


@public_router.post("/reports", status_code=201)
def create_report(body: ReportIn, db: Session = Depends(get_db), me_: User = Depends(get_current_user)):
    """Mtumiaji yeyote aliyeingia anaweza kuripoti tangazo au mtumiaji (utapeli, taarifa za uongo n.k.)."""
    if body.property_id is None and body.user_id is None:
        raise HTTPException(400, "Taja tangazo au mtumiaji unayeripoti")
    reported = body.user_id
    if body.property_id is not None:
        prop = db.get(Property, body.property_id)
        if prop is None:
            raise HTTPException(404, "Tangazo halipatikani")
        reported = reported or prop.owner_id
    if reported == me_.id:
        raise HTTPException(400, "Huwezi kujiripoti mwenyewe")
    dup = db.scalar(select(Report.id).where(Report.reporter_id == me_.id, Report.status == "open",
                                            Report.property_id == body.property_id, Report.reported_user_id == reported))
    if dup:
        raise HTTPException(409, "Tayari umesharipoti hili; tunalifanyia kazi")
    db.add(Report(reporter_id=me_.id, property_id=body.property_id, reported_user_id=reported,
                  reason=body.reason.strip(), details=body.details.strip()))
    db.commit()
    return {"ok": True}


@router.get("/reports")
def list_reports(status: str | None = Query(None, pattern="^(open|resolved|dismissed)$"), db: Session = Depends(get_db)):
    query = select(Report).order_by(Report.id.desc()).limit(300)
    if status:
        query = query.where(Report.status == status)
    out = []
    for r in db.scalars(query):
        rep, tgt, prop = db.get(User, r.reporter_id), db.get(User, r.reported_user_id) if r.reported_user_id else None, \
            db.get(Property, r.property_id) if r.property_id else None
        out.append({"id": r.id, "reason": r.reason, "details": r.details, "status": r.status, "resolution": r.resolution,
                    "created_at": r.created_at, "reporter": rep.jina_kamili if rep else None,
                    "reported_user_id": r.reported_user_id, "reported_user": tgt.jina_kamili if tgt else None,
                    "property_id": r.property_id, "property": prop.jina if prop else None})
    return out


class ResolveIn(BaseModel):
    outcome: str = Field(pattern="^(resolved|dismissed)$")
    note: str = Field(default="", max_length=500)
    hide_property: bool = False
    ban_days: int = Field(default=0, ge=0, le=3650)
    ban_reason: str = Field(default="", max_length=300)


@router.post("/reports/{rid}/resolve")
def resolve_report(rid: int, body: ResolveIn, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    r = db.get(Report, rid)
    if r is None:
        raise HTTPException(404, "Ripoti haipatikani")
    actions = []
    if body.hide_property and r.property_id:
        prop = db.get(Property, r.property_id)
        if prop:
            prop.status = PropertyStatus.EXPIRED
            actions.append("tangazo limefichwa")
    if body.ban_days and r.reported_user_id:
        target = db.get(User, r.reported_user_id)
        if target and not target.is_admin:
            target.banned_until = now() + timedelta(days=body.ban_days)
            target.ban_reason = (body.ban_reason or f"Ripoti #{r.id}: {r.reason}")[:300]
            actions.append(f"mtumiaji amesimamishwa siku {body.ban_days}")
    r.status, r.resolution, r.resolved_at = body.outcome, body.note.strip() or None, now()
    audit(db, admin, f"report.{body.outcome}", "report", r.id, "; ".join(actions + [body.note]) if (actions or body.note) else "")
    db.commit()
    return {"ok": True, "actions": actions}


# ======================= Maoni =======================

@router.get("/feedback")
def list_feedback(resolved: bool | None = None, db: Session = Depends(get_db)):
    query = select(Feedback, User).join(User, User.id == Feedback.user_id).order_by(Feedback.created_at.desc()).limit(300)
    if resolved is not None:
        query = query.where(Feedback.resolved.is_(resolved))
    return [{"id": f.id, "message": f.message, "created_at": f.created_at, "user_id": u.id, "jina": u.jina_kamili,
             "role": u.role.value, "resolved": bool(f.resolved), "admin_reply": f.admin_reply, "replied_at": f.replied_at}
            for f, u in db.execute(query).all()]


class ReplyIn(BaseModel):
    reply: str = Field(min_length=2, max_length=1500)


@router.post("/feedback/{fid}/reply")
def reply_feedback(fid: int, body: ReplyIn, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    f = db.get(Feedback, fid)
    if f is None:
        raise HTTPException(404, "Maoni hayapatikani")
    f.admin_reply, f.replied_at, f.resolved = body.reply.strip(), now(), True
    db.add(Notification(user_id=f.user_id, title="Nyumba Mkononi: Jibu la maoni yako", body=body.reply.strip()))
    audit(db, admin, "feedback.reply", "feedback", f.id, body.reply[:200])
    db.commit()
    return {"ok": True}


class ResolvedIn(BaseModel):
    resolved: bool


@router.post("/feedback/{fid}/resolve")
def resolve_feedback(fid: int, body: ResolvedIn, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    f = db.get(Feedback, fid)
    if f is None:
        raise HTTPException(404, "Maoni hayapatikani")
    f.resolved = body.resolved
    audit(db, admin, "feedback.resolve" if body.resolved else "feedback.reopen", "feedback", f.id)
    db.commit()
    return {"ok": True}


# ======================= Takwimu =======================

@router.get("/analytics/insights")
def insights(db: Session = Depends(get_db)):
    approved = Property.status == PropertyStatus.APPROVED
    locs = db.execute(select(Property.location_label, func.count(), func.avg(Property.price)).where(approved)
                      .group_by(Property.location_label).order_by(func.count().desc()).limit(10)).all()
    top_viewed = db.scalars(select(Property).where(approved).order_by(Property.view_count.desc()).limit(10)).all()
    by_type = db.execute(select(Property.aina, Property.mode, func.count(), func.avg(Property.price)).where(approved)
                         .group_by(Property.aina, Property.mode)).all()
    non_admin = User.is_admin.is_not(True)
    visitors = db.scalar(select(func.count(func.distinct(PageEvent.visitor_id)))) or 0
    registered = db.scalar(select(func.count()).select_from(User).where(non_admin)) or 0
    paid = db.scalar(select(func.count(func.distinct(Payment.user_id))).where(Payment.status == PaymentStatus.SUCCESSFUL)) or 0
    posted = db.scalar(select(func.count(func.distinct(Property.owner_id)))) or 0
    live = db.scalar(select(func.count()).select_from(Property).where(approved)) or 0
    return {
        "locations": [{"location": l, "count": c, "avg_price": int(a or 0)} for l, c, a in locs],
        "top_viewed": [{"id": p.id, "jina": p.jina, "location": p.location_label, "views": p.view_count} for p in top_viewed],
        "by_type": [{"aina": a.value, "mode": m.value, "count": c, "avg_price": int(av or 0)} for a, m, c, av in by_type],
        "funnel": [{"step": "Wageni (visitors)", "count": visitors}, {"step": "Wamejisajili", "count": registered},
                   {"step": "Wamelipa", "count": paid}, {"step": "Wametangaza", "count": posted},
                   {"step": "Matangazo hewani", "count": live}],
    }


# ======================= Export CSV =======================

def _safe(v):
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s  # kinga ya CSV/Excel formula injection


def _csv(filename: str, header: list[str], rows) -> StreamingResponse:
    buf = io.StringIO()
    buf.write("\ufeff")  # Excel isome UTF-8
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow([_safe(c) for c in r])
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/export/{kind}.csv")
def export(kind: str, db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    stamp = now().strftime("%Y%m%d")
    if kind == "users":
        rows = db.scalars(select(User).where(User.is_admin.is_not(True)).order_by(User.id)).all()
        audit(db, admin, "export.users", "export"); db.commit()
        return _csv(f"watumiaji_{stamp}.csv", ["id", "jina", "username", "simu", "role", "eneo", "created_at"],
                    [(u.id, u.jina_kamili, u.username, u.namba_ya_simu, u.role.value, u.eneo, u.created_at) for u in rows])
    if kind == "properties":
        rows = db.execute(select(Property, User).join(User, User.id == Property.owner_id).order_by(Property.id)).all()
        audit(db, admin, "export.properties", "export"); db.commit()
        return _csv(f"matangazo_{stamp}.csv",
                    ["id", "jina", "aina", "mode", "bei", "eneo", "status", "featured", "views", "mmiliki", "simu", "created_at", "expires_at"],
                    [(p.id, p.jina, p.aina.value, p.mode.value, p.price, p.location_label, p.status.value, p.featured,
                      p.view_count, u.jina_kamili, u.namba_ya_simu, p.created_at, p.expires_at) for p, u in rows])
    if kind == "payments":
        if (admin.admin_role or "super") != "super":
            raise HTTPException(403, "Hatua hii ni ya super-admin pekee")
        rows = db.execute(select(Payment, User).join(User, User.id == Payment.user_id).order_by(Payment.id)).all()
        audit(db, admin, "export.payments", "export"); db.commit()
        return _csv(f"malipo_{stamp}.csv", ["id", "tx_ref", "kiasi", "sarafu", "status", "mtumiaji", "simu", "property_id", "created_at"],
                    [(x.id, x.tx_ref, x.amount, x.currency, x.status.value, u.jina_kamili, u.namba_ya_simu, x.property_id, x.created_at)
                     for x, u in rows])
    raise HTTPException(404, "Aina ya export haipo")


# ======================= Audit log =======================

@router.get("/audit")
def audit_log(q: str | None = None, action: str | None = None, limit: int = Query(200, le=1000), db: Session = Depends(get_db)):
    query = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if action:
        query = query.where(AuditLog.action.ilike(f"{action}%"))
    if q:
        like = f"%{q}%"
        query = query.where(or_(AuditLog.admin_name.ilike(like), AuditLog.detail.ilike(like), AuditLog.action.ilike(like)))
    return [{"id": a.id, "admin": a.admin_name, "action": a.action, "target_type": a.target_type,
             "target_id": a.target_id, "detail": a.detail, "created_at": a.created_at} for a in db.scalars(query)]
