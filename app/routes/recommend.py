"""每日推荐接口。"""
from fastapi import APIRouter, Depends

from app.database import db
from app.deps import get_current_user
from app.routes._util import view_user
from app.services.recommend_service import (clear_snapshots, compute, load_rules, reset_rules,
                                            save_rules)

router = APIRouter(prefix="/api", tags=["recommend"])


@router.get("/recommend")
def get_recommend(limit: int = 0, owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        user = view_user(conn, user, owner)
    data, rules, total = compute(user, limit=limit or None)
    return {"items": data, "rules": rules, "count": len(data), "total": total}


@router.get("/settings/recommend")
def get_rules(owner: str = "", user=Depends(get_current_user)):
    with db() as conn:
        su = view_user(conn, user, owner)
    rules = load_rules(su)
    return {"rules": rules, "scope_user": su.get("display_name") or su.get("username"),
            "readonly": bool(su.get("readonly"))}


@router.delete("/settings/recommend")
def delete_rules(user=Depends(get_current_user)):
    """恢复默认规则：删除本账号的规则覆盖（不影响其他账号与系统基线）。"""
    rules = reset_rules(user)
    clear_snapshots(user_id=user["user_id"])
    return {"ok": True, "rules": rules}


@router.put("/settings/recommend")
def put_rules(data: dict, user=Depends(get_current_user)):
    """任何账号都可以保存自己的推荐规则；只写入当前账号，互不影响。"""
    rules = save_rules(data, user)
    clear_snapshots(user_id=user["user_id"])   # 规则已重新保存 -> 本账号今日名单重新生成
    return {"ok": True, "rules": rules}
