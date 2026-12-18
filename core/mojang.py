"""Mojang 元数据 API 与下载源适配。

国内访问 Mojang 官方资源经常非常慢，因此这里抽象出「下载源」概念，
内置官方源和 BMCLAPI 镜像源两套 URL 规则，可在设置里切换。
"""

from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests

MANIFEST_URL = "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json"

# User-Agent 必须伪装，不能沿用 requests 的默认值。
#
# 踩过的坑：BMCLAPI 的 maven 会 302 重定向到高校镜像（cernet → lzu），
# 而该镜像有**两道**门槛，实测（scripts/diag_ua.py 三轮复现）：
#
#   1) UA 拒绝名单 —— 未限流时，python-requests 与 Chrome UA 稳定 403，
#      而 curl / Wget / Firefox / Java 都 200。requests 的默认 UA 必挂。
#   2) IP 限流 —— 短时间高频请求会让**所有** UA（含 curl）变成 429，
#      静置约一分钟才恢复。这一层只能靠退避重试解决。
#
# 因此 UA 取 curl 风格：既躲开拒绝名单，也最贴近「正常命令行工具」。
USER_AGENT = "curl/8.4.0"

DEFAULT_HEADERS: dict[str, str] = {
    "User-Agent": USER_AGENT,
    "Accept": "*/*",
    "Connection": "keep-alive",
}


def request_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    """统一的请求头，供不走 Session 的裸 requests 调用使用。"""
    headers = dict(DEFAULT_HEADERS)
    if extra:
        headers.update(extra)
    return headers


@dataclass
class VersionSummary:
    """版本清单里的一条记录。"""

    id: str
    type: str          # release / snapshot / old_beta / old_alpha
    url: str           # 该版本 JSON 的下载地址
    release_time: str = ""

    @property
    def type_label(self) -> str:
        return {
            "release": "正式版",
            "snapshot": "快照",
            "old_beta": "远古 Beta",
            "old_alpha": "远古 Alpha",
        }.get(self.type, self.type)


class DownloadSource:
    """下载源基类：定义各类资源的 URL 生成规则。"""

    key: str = "base"
    label: str = "基础源"
    manifest_url: str = MANIFEST_URL

    def version_json_url(self, version_id: str, declared_url: str) -> str:
        return declared_url

    def client_jar_url(self, version_id: str, declared_url: str | None) -> str | None:
        return declared_url

    def library_url(self, relative_path: str, declared_url: str | None) -> str | None:
        return declared_url

    def asset_url(self, file_hash: str) -> str:
        raise NotImplementedError

    def asset_index_url(self, declared_url: str) -> str:
        return declared_url

    def library_fallback_url(self, relative_path: str) -> str | None:
        """当主源下载失败时的备用地址。"""
        return None

    def library_fallback_urls(self, relative_path: str) -> list[str]:
        """库的多级备用地址（基类默认：用单个备用地址）。"""
        single = self.library_fallback_url(relative_path)
        return [single] if single else []

    def official_fallback(self, url: str | None) -> str | None:
        """把镜像 URL 还原成官方 URL，作为兜底。

        镜像节点偶尔会挂（例如 BMCLAPI 的 CDN 半途断开连接），
        此时退回官方源比让整个安装失败要好得多。
        """
        return None

    def official_fallbacks(self, url: str | None) -> list[str]:
        """返回该 URL 的全部官方备用地址，按可靠性排序。

        加载器（Forge / Fabric / NeoForge）用到的库并不在 Mojang 的
        libraries 主机上，而是发布在 Maven Central 或各自仓库。
        因此这里同时给出多条候选，让下载器逐个尝试。
        """
        primary = self.official_fallback(url)
        return [primary] if primary else []


class OfficialSource(DownloadSource):
    key = "official"
    label = "Mojang 官方"
    manifest_url = MANIFEST_URL

    def library_url(self, relative_path: str, declared_url: str | None) -> str | None:
        if declared_url:
            return declared_url
        return f"https://libraries.minecraft.net/{relative_path}"

    def asset_url(self, file_hash: str) -> str:
        return f"https://resources.download.minecraft.net/{file_hash[:2]}/{file_hash}"


class BMCLAPISource(DownloadSource):
    """BMCLAPI —— 国内社区维护的 Mojang 资源镜像。"""

    key = "bmclapi"
    label = "BMCLAPI 镜像（国内加速）"
    BASE = "https://bmclapi2.bangbang93.com"
    manifest_url = f"{BASE}/mc/game/version_manifest_v2.json"

    @staticmethod
    def _rewrite(url: str | None) -> str | None:
        """把 Mojang 域名替换成镜像域名。"""
        if not url:
            return url
        replacements = (
            ("https://piston-meta.mojang.com", BMCLAPISource.BASE),
            ("http://piston-meta.mojang.com", BMCLAPISource.BASE),
            ("https://launchermeta.mojang.com", BMCLAPISource.BASE),
            ("http://launchermeta.mojang.com", BMCLAPISource.BASE),
        )
        for old, new in replacements:
            if url.startswith(old):
                return new + url[len(old):]
        return url

    def version_json_url(self, version_id: str, declared_url: str) -> str:
        return f"{self.BASE}/version/{version_id}/json"

    def client_jar_url(self, version_id: str, declared_url: str | None) -> str | None:
        # 镜像直接按版本号提供，无需依赖 sha1 路径
        return f"{self.BASE}/version/{version_id}/client"

    def library_url(self, relative_path: str, declared_url: str | None) -> str | None:
        return f"{self.BASE}/maven/{relative_path}"

    def library_fallback_url(self, relative_path: str) -> str | None:
        return f"https://libraries.minecraft.net/{relative_path}"

    def library_fallback_urls(self, relative_path: str) -> list[str]:
        """库的多级备用地址。

        `libraries.minecraft.net` 只托管 Mojang 自家构件，第三方库
        （ASM、Mixin 等）在它上面是 404，因此还要带上 Maven Central。
        """
        return [
            f"https://libraries.minecraft.net/{relative_path}",
            f"https://repo1.maven.org/maven2/{relative_path}",
        ]

    def asset_url(self, file_hash: str) -> str:
        return f"{self.BASE}/assets/{file_hash[:2]}/{file_hash}"

    def asset_index_url(self, declared_url: str) -> str:
        return self._rewrite(declared_url) or declared_url

    def official_fallback(self, url: str | None) -> str | None:
        """镜像挂了就回退官方。"""
        if not url:
            return None
        if not url.startswith(self.BASE):
            return None
        tail = url[len(self.BASE):]
        if tail.startswith("/mc/game/"):
            # 版本清单：镜像现在 302 到签名 CDN，挂了就直接打官方
            return "https://piston-meta.mojang.com" + tail
        if tail.startswith("/maven/"):
            # 加载器库不在 Mojang 主机上，优先 Maven Central
            return "https://repo1.maven.org/maven2/" + tail[len("/maven/"):]
        if tail.startswith("/assets/"):
            return "https://resources.download.minecraft.net/" + tail[len("/assets/"):]
        return None

    def official_fallbacks(self, url: str | None) -> list[str]:
        """镜像库的完整备用链条。

        实测 BMCLAPI 的 maven 会重定向到第三方高校镜像（cernet → lzu），
        而该镜像对部分构件返回 403；此时需要多条候选依次尝试。
        """
        if not url or not url.startswith(self.BASE):
            return []

        tail = url[len(self.BASE):]
        if tail.startswith("/maven/"):
            path = tail[len("/maven/"):]
            return [
                f"https://repo1.maven.org/maven2/{path}",
                f"https://maven.minecraftforge.net/{path}",
                f"https://libraries.minecraft.net/{path}",
            ]
        if tail.startswith("/assets/"):
            path = tail[len("/assets/"):]
            return [f"https://resources.download.minecraft.net/{path}"]
        return []


SOURCES: dict[str, DownloadSource] = {
    "official": OfficialSource(),
    "bmclapi": BMCLAPISource(),
}


def get_source(key: str) -> DownloadSource:
    return SOURCES.get(key, SOURCES["official"])


# ---------------------------------------------------------------------------
# 下载源健康探测
# ---------------------------------------------------------------------------

PROBE_TIMEOUT = (4, 8)

_probe_cache: tuple[float, list[tuple[str, float | None]]] | None = None
_probe_lock = threading.Lock()


def probe_source(source: DownloadSource, timeout: tuple[int, int] = PROBE_TIMEOUT) -> float | None:
    """实测某个源拉完版本清单（约 280 KB）的耗时（秒）；不可用返回 None。

    为什么必须实测而不是写死优先级：BMCLAPI 现在把几乎全部请求 302 到
    签名 CDN（hurtmc / sakura.sld.tw / cernet 教育网），不同地区、
    不同运营商的体验能差出一个数量级 —— 有的满速，有的根本连不上。

    这里读完整个清单而不只是首字节：两个源的清单体积一致，耗时就直接
    反映「跳转 + 吞吐」的综合表现，比单看延迟更贴近真实下载体验。
    """
    session = make_session()
    moved = 0
    try:
        started = time.monotonic()
        with session.get(source.manifest_url, stream=True, timeout=timeout) as response:
            response.raise_for_status()
            for chunk in response.iter_content(1 << 16):
                moved += len(chunk)
        if not moved:
            return None
        return time.monotonic() - started
    except requests.RequestException:
        return None
    finally:
        session.close()


def probe_sources(
    keys: list[str] | None = None,
    timeout: tuple[int, int] = PROBE_TIMEOUT,
) -> list[tuple[str, float | None]]:
    """并发探测各源，可用且快的排前面；失败的排最后。"""
    keys = list(keys or SOURCES.keys())
    results: list[tuple[str, float | None]] = []

    with ThreadPoolExecutor(max_workers=max(1, len(keys))) as pool:
        futures = {pool.submit(probe_source, SOURCES[key], timeout): key for key in keys}
        for future, key in futures.items():
            try:
                results.append((key, future.result()))
            except Exception:  # noqa: BLE001 - 探测失败不该影响主流程
                results.append((key, None))

    results.sort(key=lambda item: (item[1] is None, item[1] if item[1] is not None else 0.0))
    return results


def pick_best_source(
    preferred: tuple[str, ...] = ("bmclapi", "official"),
    timeout: tuple[int, int] = PROBE_TIMEOUT,
    cache_seconds: float = 120.0,
) -> str:
    """挑一个当下最快的下载源；全部不可用时退回首个偏好项。

    结果缓存两分钟：设置页刷新、列表页重绘都会调它，不该每次都打网络。
    """
    global _probe_cache

    now = time.monotonic()
    with _probe_lock:
        if _probe_cache and now - _probe_cache[0] < cache_seconds:
            measured = _probe_cache[1]
        else:
            measured = probe_sources(timeout=timeout)
            _probe_cache = (now, measured)

    healthy = [(key, cost) for key, cost in measured if cost is not None]
    if not healthy:
        return preferred[0] if preferred else "official"

    # 在可用的源里，优先偏好顺序；镜像不比官方慢太多就用镜像
    by_key = dict(healthy)
    fastest = min(by_key.values())
    for key in preferred:
        cost = by_key.get(key)
        if cost is not None and cost <= fastest * 1.6 + 0.5:
            return key
    return min(by_key.items(), key=lambda item: item[1])[0]


# ---------------------------------------------------------------------------
# 会话与请求
# ---------------------------------------------------------------------------

def make_session() -> requests.Session:
    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    adapter = requests.adapters.HTTPAdapter(pool_connections=32, pool_maxsize=32)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


class MojangAPI:
    """封装版本清单与版本 JSON 的获取，带本地缓存。"""

    def __init__(self, source: DownloadSource, cache_dir: Path | None = None) -> None:
        self.source = source
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.session = make_session()
        self._manifest_cache: list[VersionSummary] | None = None

    # ---- 网络底座 ------------------------------------------------------
    def _get_with_fallback(
        self,
        url: str,
        fallback_urls: list[str] | None = None,
        timeout: tuple[int, int] = (10, 60),
        tries: int = 3,
    ) -> requests.Response:
        """带重试与官方回退的 GET。

        为什么必须存在：镜像 CDN 偶尔会**半途掐断连接**
        （实测 ConnectionResetError 10054 / ProxyError），而且往往重试
        一两次、或换个源就好了。之前版本清单和版本 JSON 的拉取是裸的
        session.get —— 一个_RESET_ 就让整个安装弹「安装失败」，
        用户除了骂街什么都做不了。

        策略：
          1. 每个 URL 内部先重试若干次（指数退避）—— CDN 抖动通常瞬时恢复
          2. 全部失败后换下一个候选 URL（镜像 → 官方）
          3. 全链失败才抛出最后一个异常
        """
        candidates = [url] + [u for u in (fallback_urls or []) if u and u != url]
        last_error: Exception | None = None

        for index, candidate in enumerate(candidates):
            for attempt in range(tries):
                try:
                    response = self.session.get(candidate, timeout=timeout)
                    response.raise_for_status()
                    return response
                except requests.RequestException as exc:
                    last_error = exc
                    if attempt < tries - 1:
                        # 退避：0.8s → 1.6s，避免对抖动节点火上浇油
                        time.sleep(0.8 * (2**attempt))

        assert last_error is not None
        raise last_error

    # ---- 版本清单 -----------------------------------------------------
    @property
    def _manifest_cache_file(self) -> Path | None:
        if not self.cache_dir:
            return None
        return self.cache_dir / f"version_manifest_{self.source.key}.json"

    def fetch_manifest(self, use_cache: bool = True, max_age: int = 1800) -> list[VersionSummary]:
        """获取全部版本清单。默认使用 30 分钟内的本地缓存。"""
        if self._manifest_cache is not None and use_cache:
            return self._manifest_cache

        cache_file = self._manifest_cache_file
        if use_cache and cache_file and cache_file.is_file():
            age = time.time() - cache_file.stat().st_mtime
            if age < max_age:
                try:
                    data = json.loads(cache_file.read_text(encoding="utf-8"))
                    self._manifest_cache = self._parse_manifest(data)
                    return self._manifest_cache
                except (OSError, json.JSONDecodeError, KeyError):
                    pass

        # 镜像清单挂掉时回退 Mojang 官方清单 —— 清单只有几 KB，
        # 慢一点完全可接受，远好于直接失败。
        response = self._get_with_fallback(
            self.source.manifest_url,
            fallback_urls=[] if self.source.key == "official" else [MANIFEST_URL],
            timeout=(10, 30),
        )
        data = response.json()

        if cache_file:
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                cache_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass

        self._manifest_cache = self._parse_manifest(data)
        return self._manifest_cache

    @staticmethod
    def _parse_manifest(data: dict[str, Any]) -> list[VersionSummary]:
        versions = []
        for item in data.get("versions", []):
            versions.append(
                VersionSummary(
                    id=item.get("id", ""),
                    type=item.get("type", "release"),
                    url=item.get("url", ""),
                    release_time=item.get("releaseTime", ""),
                )
            )
        return versions

    def find_version(self, version_id: str) -> VersionSummary | None:
        for item in self.fetch_manifest():
            if item.id == version_id:
                return item
        return None

    @property
    def latest_release(self) -> str:
        try:
            response = self._get_with_fallback(
                self.source.manifest_url,
                fallback_urls=[] if self.source.key == "official" else [MANIFEST_URL],
                timeout=(10, 30),
            )
            return response.json().get("latest", {}).get("release", "")
        except (requests.RequestException, ValueError):
            return ""

    # ---- 版本 JSON ----------------------------------------------------
    def fetch_version_json(self, summary: VersionSummary) -> dict[str, Any]:
        """下载某个版本的完整 JSON 定义。"""
        url = self.source.version_json_url(summary.id, summary.url)
        response = self._get_with_fallback(url, fallback_urls=[summary.url])
        return response.json()

    def fetch_version_json_by_id(self, version_id: str) -> dict[str, Any]:
        summary = self.find_version(version_id)
        if summary is None:
            raise ValueError(f"版本 {version_id} 不在 Mojang 版本清单中")
        return self.fetch_version_json(summary)

    # ---- 资源索引 -----------------------------------------------------
    def fetch_asset_index(self, declared_url: str) -> dict[str, Any]:
        url = self.source.asset_index_url(declared_url)
        response = self._get_with_fallback(url, fallback_urls=[declared_url], timeout=(10, 120))
        return response.json()
