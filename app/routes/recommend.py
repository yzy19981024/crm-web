"""每日推荐接口。"""
from fastapi import APIRouter, Depends, HTTPException

from app.database import db
from app.deps import get_current_user
from app.routes._util import view_user
from app.services.recommend_service import clear_snapshots, compute, load_rules, save_rules

router = APIRouter(prefix="/api", tags=["recommend"])


@router.get("/recommend")
def get_recommend(limit: int = 0, owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        user = view_user(conn, user, owner)
    data, rules, total = compute(user, limit=limit or None)
    return {"items": data, "rules": rules, "count": len(data), "total": total}


@router.get("/settings/recommend")
def get_rules(user=Depends(get_current_user)):
    return {"rules": load_rules()}


@router.put("/settings/recommend")
def put_rules(data: dict, user=Depends(get_current_user)):
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可修改推荐规则")
    rules = save_rules(data)
    clear_snapshots()          # 规则已重新保存 -> 今日名单按新规则重新生成
    return {"ok": True, "rules": rules}
