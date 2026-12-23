"""Nyongeza za admin: watumiaji (ban/futa), dashboard kamili, maoni, ujumbe, na tracking ya wageni."""
from datetime import datetime, timedelta, timezone
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session
from .auth import ensure_admin, ensure_super
from .database import get_db
from .models import AdminMessage, Feedback, Notification, PageEvent, Payment, PaymentStatus, Property, PropertyStatus, User, UserRole

router = APIRouter(prefix="/admin", tags=["admin-extra"], dependencies=[Depends(ensure_admin)])
public_router = APIRouter(tags=["tracking"])
now = lambda: datetime.now(timezone.utc)

# ---- Tracking ya wageni (PUBLIC - inaitwa na frontend ya Vercel) ----
class TrackIn(BaseModel):
    visitor_id: str = Field(min_length=8, max_length=64)
    page: str = Field(min_length=1, max_length=200)
    event: str = Field(pattern="^(view|exit)$")
    logged_in: bool = False

@public_router.post("/track", status_code=204)
def track(p: TrackIn, db: Session = Depends(get_db)):
    db.add(PageEvent(visitor_id=p.visitor_id, page=p.page.split("?")[0], event=p.event, logged_in=p.logged_in))
    db.commit()

# ---- Dashboard ----
@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), admin: User = Depends(ensure_admin)):
    t = now().replace(hour=0, minute=0, second=0, microsecond=0)
    starts = {"day": t, "week": t - timedelta(days=t.weekday()), "month": t.replace(day=1), "year": t.replace(month=1, day=1)}
    users = select(func.count()).select_from(User).where(User.is_admin.is_not(True))
    c = lambda q: db.scalar(q) or 0
    pages = db.execute(select(PageEvent.page, func.sum(case((PageEvent.event == "view", 1), else_=0)),
        func.sum(case((PageEvent.event == "exit", 1), else_=0))).group_by(PageEvent.page)).all()
    data = {
        "total_users": c(users),
        "sellers": c(users.where(User.role == UserRole.SELLER)),
        "buyers": c(users.where(User.role == UserRole.BUYER)),
        "new_users": {k: c(users.where(User.created_at >= v)) for k, v in starts.items()},
        "balance": c(select(func.coalesce(func.sum(Payment.amount), 0)).where(Payment.status == PaymentStatus.SUCCESSFUL)),
        "pending_properties": c(select(func.count()).select_from(Property).where(Property.status == PropertyStatus.PENDING)),
        "anonymous_visitors": c(select(func.count(func.distinct(PageEvent.visitor_id))).where(PageEvent.logged_in.is_(False))),
        "pages": sorted([{"page": p, "views": int(v or 0), "exits": int(e or 0)} for p, v, e in pages], key=lambda x: -x["exits"]),
    }
    if (admin.admin_role or "super") != "super":
        data.pop("balance")  # moderator haoni pesa
    return data

# ---- Watumiaji ----
@router.get("/all-users")
def all_users(role: UserRole | None = None, db: Session = Depends(get_db)):
    q = select(User).where(User.is_admin.is_not(True)).order_by(User.created_at.desc()).limit(500)
    if role: q = q.where(User.role == role)
    return [{"id": u.id, "jina": u.jina_kamili, "username": u.username, "simu": u.namba_ya_simu, "role": u.role.value,
             "created_at": u.created_at, "banned_until": u.banned_until} for u in db.scalars(q)]

def _user(db, uid):
    u = db.get(User, uid)
    if not u or u.is_admin: raise HTTPException(404, "Mtumiaji hapatikani")
    return u

class BanIn(BaseModel):
    days: int = Field(ge=1, le=3650)

@router.post("/users/{uid}/ban")
def ban(uid: int, p: BanIn, db: Session = Depends(get_db)):
    _user(db, uid).banned_until = now() + timedelta(days=p.days); db.commit(); return {"ok": True}

@router.post("/users/{uid}/unban")
def unban(uid: int, db: Session = Depends(get_db)):
    _user(db, uid).banned_until = None; db.commit(); return {"ok": True}

@router.delete("/users/{uid}", status_code=204)
def delete_user(uid: int, db: Session = Depends(get_db), _: User = Depends(ensure_super)):
    u = _user(db, uid)
    for prop in list(u.properties): db.delete(prop)
    db.delete(u); db.commit()

# ---- Maoni ----
@router.get("/feedback")
def feedback(db: Session = Depends(get_db)):
    rows = db.execute(select(Feedback, User).join(User, User.id == Feedback.user_id).order_by(Feedback.created_at.desc()).limit(300)).all()
    return [{"id": f.id, "message": f.message, "created_at": f.created_at, "jina": u.jina_kamili, "role": u.role.value} for f, u in rows]

# ---- Ujumbe kutoka "Nyumba Mkononi" (unaonekana kwenye /notifications ya app) ----
class MsgIn(BaseModel):
    title: str = Field(min_length=1, max_length=180)
    body: str = Field(min_length=1)
    target: str = "all"  # all | buyer | seller | user:<id> | users:<id,id,...>

@router.post("/messages")
def send_message(p: MsgIn, db: Session = Depends(get_db)):
    q = select(User.id).where(User.is_admin.is_not(True))
    if p.target in ("buyer", "seller"): q = q.where(User.role == UserRole(p.target))
    elif p.target.startswith(("user:", "users:")):
        try: chosen = [int(x) for x in p.target.split(":", 1)[1].split(",")]
        except ValueError: raise HTTPException(400, "ID ya mtumiaji si sahihi") from None
        q = q.where(User.id.in_(chosen))
    elif p.target != "all": raise HTTPException(400, "Target si sahihi")
    ids = list(db.scalars(q))
    if not ids: raise HTTPException(404, "Hakuna mtumiaji aliyepatikana")
    db.add_all([Notification(user_id=i, title=f"Nyumba Mkononi: {p.title}", body=p.body) for i in ids])
    db.add(AdminMessage(title=p.title, body=p.body,
        target=f"watu {len(ids)} waliochaguliwa" if p.target.startswith("users:") else p.target)); db.commit()
    return {"sent_to": len(ids)}

@router.get("/messages")
def sent_messages(db: Session = Depends(get_db)):
    return [{"title": m.title, "body": m.body, "target": m.target, "created_at": m.created_at} for m in db.scalars(select(AdminMessage).order_by(AdminMessage.id.desc()).limit(100))]
