"""微软正版账户登录。

完整链路（任一步失败都会抛出带中文说明的异常）：

    1. OAuth 设备码流程      获取 Microsoft 账户令牌
    2. Xbox Live 认证        用 MSA 令牌换 XBL 令牌
    3. XSTS 授权             用 XBL 令牌换 XSTS 令牌
    4. Minecraft 登录        换 Minecraft 专用访问令牌
    5. 读取玩家档案          拿到正版 ID 与玩家名

设备码流程的好处是不需要内嵌浏览器、不需要监听本地端口，
用户只要在浏览器里输入一个短码即可，对桌面启动器最友好。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass

import requests

from .offline import AuthSession

# 微软公开客户端 ID，多个开源启动器共用；用户可在设置中替换为自己的应用 ID
DEFAULT_CLIENT_ID = "00000000402b5328"

DEVICE_CODE_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/devicecode"
TOKEN_URL = "https://login.microsoftonline.com/consumers/oauth2/v2.0/token"
XBL_AUTH_URL = "https://user.auth.xboxlive.com/user/authenticate"
XSTS_AUTH_URL = "https://xsts.auth.xboxlive.com/xsts/authorize"
MC_LOGIN_URL = "https://api.minecraftservices.com/authentication/login_with_xbox"
MC_PROFILE_URL = "https://api.minecraftservices.com/minecraft/profile"

SCOPE = "XboxLive.signin offline_access"

# XSTS 返回的常见错误码
XSTS_ERRORS = {
    "2148916233": "该微软账户还没有 Xbox 账户，请先前往 xbox.com 登录一次以创建。",
    "2148916235": "Xbox Live 在你所在的国家或地区不可用。",
    "2148916236": "该账户需要完成成年人验证。",
    "2148916237": "该账户需要完成成年人验证。",
    "2148916238": "该账户是未成年账户，需要先加入微软家庭组。",
}


class AuthError(Exception):
    """认证流程中的通用错误。"""


class XboxAccountMissing(AuthError):
    """微软账户没有对应的 Xbox 账户。"""


class XboxChildAccount(AuthError):
    """未成年账户限制。"""


class GameNotOwned(AuthError):
    """该账户未购买 Minecraft。"""


@dataclass
class DeviceCodeInfo:
    """设备码流程第一步返回的信息，用于提示用户去浏览器授权。"""

    device_code: str
    user_code: str
    verification_uri: str
    interval: int
    expires_in: int
    message: str

    @property
    def expires_minutes(self) -> int:
        return max(1, self.expires_in // 60)


@dataclass
class MSATokens:
    """微软账户令牌。"""

    access_token: str
    refresh_token: str = ""
    expires_in: int = 0


class MicrosoftAuth:
    """微软账户认证客户端。"""

    def __init__(self, client_id: str = DEFAULT_CLIENT_ID, timeout: int = 30) -> None:
        self.client_id = client_id
        self.timeout = timeout
        self.session = requests.Session()

    # ------------------------------------------------------------------
    # 1. 设备码流程
    # ------------------------------------------------------------------
    def start_device_flow(self) -> DeviceCodeInfo:
        """申请设备码。"""
        try:
            response = self.session.post(
                DEVICE_CODE_URL,
                data={"client_id": self.client_id, "scope": SCOPE},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise AuthError(f"无法连接微软登录服务：{exc}") from exc

        if response.status_code != 200:
            raise AuthError(
                f"申请设备码失败（HTTP {response.status_code}），"
                "请检查网络或稍后重试。"
            )

        data = response.json()
        return DeviceCodeInfo(
            device_code=data["device_code"],
            user_code=data["user_code"],
            verification_uri=data.get("verification_uri", "https://microsoft.com/link"),
            interval=int(data.get("interval", 5)),
            expires_in=int(data.get("expires_in", 900)),
            message=data.get("message", ""),
        )

    def poll_for_token(
        self,
        info: DeviceCodeInfo,
        cancel_event: threading.Event | None = None,
        on_wait: callable | None = None,
    ) -> MSATokens:
        """轮询授权结果，直到用户完成授权、超时或被取消。"""
        deadline = time.monotonic() + info.expires_in
        interval = max(1, info.interval)

        while time.monotonic() < deadline:
            if cancel_event is not None and cancel_event.is_set():
                raise AuthError("已取消登录")

            if on_wait:
                on_wait()

            try:
                response = self.session.post(
                    TOKEN_URL,
                    data={
                        "client_id": self.client_id,
                        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                        "device_code": info.device_code,
                    },
                    timeout=self.timeout,
                )
            except requests.RequestException:
                time.sleep(interval)
                continue

            if response.status_code == 200:
                data = response.json()
                return MSATokens(
                    access_token=data.get("access_token", ""),
                    refresh_token=data.get("refresh_token", ""),
                    expires_in=int(data.get("expires_in", 0)),
                )

            try:
                error = response.json().get("error", "")
            except ValueError:
                error = ""

            if error == "authorization_pending":
                time.sleep(interval)
                continue
            if error == "slow_down":
                interval += 5
                time.sleep(interval)
                continue
            if error in ("expired_token", "code_expired"):
                raise AuthError("设备码已过期，请重新开始登录。")
            if error in ("authorization_declined", "access_denied"):
                raise AuthError("用户取消了授权。")

            raise AuthError(f"微软返回了未预期的错误：{error or response.status_code}")

        raise AuthError("登录超时，请重新开始。")

    def refresh(self, refresh_token: str) -> MSATokens:
        """用刷新令牌换取新的访问令牌。"""
        try:
            response = self.session.post(
                TOKEN_URL,
                data={
                    "client_id": self.client_id,
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "scope": SCOPE,
                },
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise AuthError(f"刷新登录状态失败：{exc}") from exc

        if response.status_code != 200:
            raise AuthError("登录状态已失效，请重新登录微软账户。")

        data = response.json()
        return MSATokens(
            access_token=data.get("access_token", ""),
            refresh_token=data.get("refresh_token", refresh_token),
            expires_in=int(data.get("expires_in", 0)),
        )

    # ------------------------------------------------------------------
    # 2~3. Xbox Live / XSTS
    # ------------------------------------------------------------------
    def authenticate_xbox(self, msa_token: str) -> tuple[str, str]:
        """用微软令牌换 XSTS 令牌，返回 (xsts_token, user_hash)。"""
        try:
            response = self.session.post(
                XBL_AUTH_URL,
                json={
                    "Properties": {
                        "AuthMethod": "RPS",
                        "SiteName": "user.auth.xboxlive.com",
                        "RpsTicket": f"d={msa_token}",
                    },
                    "RelyingParty": "http://auth.xboxlive.com",
                    "TokenType": "JWT",
                },
                headers={"Accept": "application/json"},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise AuthError(f"Xbox Live 认证请求失败：{exc}") from exc

        if response.status_code != 200:
            raise AuthError(f"Xbox Live 认证失败（HTTP {response.status_code}）")

        xbl_token = response.json().get("Token")
        if not xbl_token:
            raise AuthError("Xbox Live 未返回有效令牌")

        try:
            response = self.session.post(
                XSTS_AUTH_URL,
                json={
                    "Properties": {
                        "SandboxId": "RETAIL",
                        "UserTokens": [xbl_token],
                    },
                    "RelyingParty": "rp://api.minecraftservices.com/",
                    "TokenType": "JWT",
                },
                headers={"Accept": "application/json"},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise AuthError(f"XSTS 授权请求失败：{exc}") from exc

        if response.status_code == 401:
            # 401 里带 XErr 时才是账户问题
            try:
                xerr = str(response.json().get("XErr", ""))
            except ValueError:
                xerr = ""
            if xerr in XSTS_ERRORS:
                message = XSTS_ERRORS[xerr]
                if xerr == "2148916233":
                    raise XboxAccountMissing(message)
                if xerr == "2148916238":
                    raise XboxChildAccount(message)
                raise AuthError(message)
            raise AuthError("XSTS 授权失败，请确认该账户可以正常使用 Xbox Live。")

        if response.status_code != 200:
            raise AuthError(f"XSTS 授权失败（HTTP {response.status_code}）")

        data = response.json()
        xsts_token = data.get("Token")
        claims = data.get("DisplayClaims", {}).get("xui", [{}])
        user_hash = claims[0].get("uhs", "") if claims else ""

        if not xsts_token or not user_hash:
            raise AuthError("XSTS 返回的数据不完整")

        return xsts_token, user_hash

    # ------------------------------------------------------------------
    # 4~5. Minecraft 服务
    # ------------------------------------------------------------------
    def login_minecraft(self, xsts_token: str, user_hash: str) -> tuple[str, int]:
        """用 XSTS 令牌换 Minecraft 访问令牌，返回 (token, 有效期秒数)。"""
        try:
            response = self.session.post(
                MC_LOGIN_URL,
                json={"identityToken": f"XBL3.0 x={user_hash};{xsts_token}"},
                headers={"Accept": "application/json"},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise AuthError(f"Minecraft 登录请求失败：{exc}") from exc

        if response.status_code != 200:
            raise AuthError(f"Minecraft 登录失败（HTTP {response.status_code}）")

        data = response.json()
        token = data.get("access_token")
        if not token:
            raise AuthError("Minecraft 未返回有效令牌")
        return token, int(data.get("expires_in", 86400))

    def fetch_profile(self, mc_token: str) -> tuple[str, str]:
        """读取玩家档案，返回 (uuid, 玩家名)。"""
        try:
            response = self.session.get(
                MC_PROFILE_URL,
                headers={"Authorization": f"Bearer {mc_token}"},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise AuthError(f"读取玩家档案失败：{exc}") from exc

        if response.status_code == 404:
            raise GameNotOwned("该微软账户还没有购买 Minecraft Java 版。")
        if response.status_code == 401:
            raise AuthError("Minecraft 令牌已失效，请重新登录。")
        if response.status_code != 200:
            raise AuthError(f"读取玩家档案失败（HTTP {response.status_code}）")

        data = response.json()
        player_uuid = data.get("id", "")
        name = data.get("name", "")
        if not player_uuid or not name:
            raise AuthError("玩家档案数据不完整，该账户可能尚未创建角色名。")
        return player_uuid, name

    # ------------------------------------------------------------------
    # 组合流程
    # ------------------------------------------------------------------
    def login_with_device_code(
        self,
        cancel_event: threading.Event | None = None,
        on_device_code: callable | None = None,
        on_wait: callable | None = None,
    ) -> tuple[AuthSession, str]:
        """完整的设备码登录，返回 (会话, 刷新令牌)。

        刷新令牌需要保存下来，下次可以直接静默续期，无需再走一遍浏览器授权。
        """
        info = self.start_device_flow()
        if on_device_code:
            on_device_code(info)

        tokens = self.poll_for_token(info, cancel_event=cancel_event, on_wait=on_wait)
        session = self.session_from_msa(tokens.access_token)
        return session, tokens.refresh_token

    def session_from_msa(self, msa_access_token: str) -> AuthSession:
        """把微软访问令牌一路换成 Minecraft 会话。"""
        xsts_token, user_hash = self.authenticate_xbox(msa_access_token)
        mc_token, _ = self.login_minecraft(xsts_token, user_hash)
        player_uuid, name = self.fetch_profile(mc_token)

        return AuthSession(
            username=name,
            uuid=player_uuid.replace("-", "").lower(),
            access_token=mc_token,
            user_type="msa",
            xuid=user_hash,
            is_offline=False,
            account_label=f"{name}（正版）",
        )

    def login_with_refresh_token(self, refresh_token: str) -> tuple[AuthSession, str]:
        """用刷新令牌静默登录，返回 (会话, 新的刷新令牌)。"""
        tokens = self.refresh(refresh_token)
        session = self.session_from_msa(tokens.access_token)
        return session, tokens.refresh_token or refresh_token
