"""账户认证模块。

支持两种登录方式：
    - 离线模式：本地生成 UUID，可单机与局域网联机
    - 微软正版：OAuth 设备码流程 -> Xbox Live -> XSTS -> Minecraft 服务
"""

from .microsoft import (
    AuthError,
    DeviceCodeInfo,
    GameNotOwned,
    MicrosoftAuth,
    XboxAccountMissing,
    XboxChildAccount,
)
from .offline import AuthSession, offline_session

__all__ = [
    "AuthError",
    "AuthSession",
    "DeviceCodeInfo",
    "GameNotOwned",
    "MicrosoftAuth",
    "XboxAccountMissing",
    "XboxChildAccount",
    "offline_session",
]
