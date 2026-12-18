"""账户记录与登录会话之间的转换。"""

from __future__ import annotations

from typing import Any

from .auth.microsoft import DEFAULT_CLIENT_ID, MicrosoftAuth
from .auth.offline import AuthSession, offline_session


def create_session(
    record: dict[str, Any],
    client_id: str = DEFAULT_CLIENT_ID,
) -> tuple[AuthSession, dict[str, Any]]:
    """根据账户记录构造登录会话。

    返回 (会话, 更新后的账户记录)。
    微软账户会顺带刷新令牌，调用方应把新记录写回配置。
    """
    kind = record.get("kind")

    if kind == "offline":
        return offline_session(record.get("name", "")), dict(record)

    if kind == "microsoft":
        refresh_token = record.get("refresh_token")
        if not refresh_token:
            raise ValueError("该正版账户缺少登录凭据，请重新登录")
        auth = MicrosoftAuth(client_id)
        session, new_refresh = auth.login_with_refresh_token(refresh_token)
        updated = dict(record)
        updated["refresh_token"] = new_refresh
        updated["name"] = session.username
        updated["uuid"] = session.uuid
        return session, updated

    raise ValueError(f"未知的账户类型: {kind}")


def account_display_name(record: dict[str, Any]) -> str:
    name = record.get("name", "未知账户")
    if record.get("kind") == "microsoft":
        return f"{name}（正版）"
    return f"{name}（离线）"
