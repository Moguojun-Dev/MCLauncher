"""离线账户认证。

Minecraft 服务端和客户端用同一个规则为一组玩家名生成 UUID：

    UUID.nameUUIDFromBytes(("OfflinePlayer:" + 玩家名).getBytes(UTF_8))

注意 Java 的 nameUUIDFromBytes 是「带版本位的 MD5」，实现细节为
把第 6 字节高 4 位置成 0x3、第 8 字节高 2 位置成 0b10。
服务端也是这么算的，所以必须严格一致，否则局域网联机时皮肤与身份会错乱。
"""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import asdict, dataclass


@dataclass
class AuthSession:
    """一次登录会话，供启动参数消费。"""

    username: str                 # 玩家名
    uuid: str                     # 无横线的 32 位 UUID
    access_token: str
    user_type: str = "legacy"     # legacy / msa
    xuid: str = ""
    is_offline: bool = True
    account_label: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "AuthSession":
        allowed = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in allowed})


# Mojang 允许的玩家名规则
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_]{1,16}$")
OFFLINE_TOKEN = "0" * 32


def is_valid_username(name: str) -> bool:
    return bool(USERNAME_PATTERN.match(name or ""))


def offline_uuid(username: str) -> str:
    """按 Minecraft 规则计算离线 UUID（返回无横线的小写形式）。"""
    digest = hashlib.md5(("OfflinePlayer:" + username).encode("utf-8")).digest()
    data = bytearray(digest)
    data[6] = (data[6] & 0x0F) | 0x30
    data[8] = (data[8] & 0x3F) | 0x80
    return uuid.UUID(bytes=bytes(data)).hex


def offline_session(username: str) -> AuthSession:
    """构造一个离线登录会话。"""
    if not is_valid_username(username):
        raise ValueError("玩家名只能包含字母、数字和下划线，长度 1-16 位")
    return AuthSession(
        username=username,
        uuid=offline_uuid(username),
        access_token=OFFLINE_TOKEN,
        user_type="legacy",
        is_offline=True,
        account_label=f"{username}（离线）",
    )
