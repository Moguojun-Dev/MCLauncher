"""并发文件下载器。

负责下载 client.jar、libraries、assets 等资源，特性：
    - 多线程并发
    - SHA1 校验（防止镜像返回损坏文件）
    - 失败自动重试并切换备用 URL
    - 真·断点续传（Range 续传 .part，断流不用从头再来）
    - 大文件多段并行（一个 jar 切成几段同时拉，单连接跑不满带宽时尤其有效）
    - 全局限流闸门（BMCLAPI 现在带 X-RateLimit，16 线程齐发必 429）
    - 坏源熔断（某个 host 连续失败就把它排到候选末尾）
    - 实时进度回调（节流，避免刷爆 UI）
"""

from __future__ import annotations

import hashlib
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable
from urllib.parse import urlsplit

import requests

from .mojang import DEFAULT_HEADERS

CHUNK_SIZE = 1 << 16  # 64 KiB

# 同一个 host 连续失败多少次就判定为「坏源」，后续请求优先走备用 URL
BAD_HOST_THRESHOLD = 3

# 多段并行的门槛：小于此体积的文件走单连接（省得为几十 KB 付建连开销）
PARALLEL_MIN_SIZE = 6 << 20        # 6 MiB
# 每段至少这么大，段太多对镜像不礼貌，也更容易踩限流
PARALLEL_MIN_PART = 3 << 20        # 3 MiB
# 首选段数。实测 BMCLAPI 在 6 段并发时会直接 429，4 段是它的舒适区
PARALLEL_MAX_PARTS = 4


class RateGate:
    """全局请求闸门：匀速放行 + 命中限流时全体暂停。

    为什么需要它：BMCLAPI 现在几乎全站返回 302 跳转到签名 CDN，并在响应头
    里给出 ``X-RateLimit-Limit-short`` / ``X-RateLimit-Reset-short``；
    并发 16 线程拉上千个 asset 时，几秒内就能把短期配额打穿，之后所有
    请求一起 429，退避再重试又继续打穿 —— 表现为「一直下不动」。

    这里用一个共享令牌桶：常态按 ``rps`` 匀速放行；收到 429 / 503 时按
    服务端给的 ``Retry-After``（或 Reset 头）让**所有**线程一起停一会儿，
    而不是各自盲目重试。
    """

    def __init__(self, rps: float = 12.0, burst: int | None = None) -> None:
        self.rps = max(0.5, float(rps))
        self.capacity = float(burst if burst is not None else max(1, int(self.rps)))
        self._tokens = self.capacity
        self._updated = time.monotonic()
        self._cooldown_until = 0.0
        self._lock = threading.Lock()

    def acquire(self) -> None:
        """取一个令牌，必要时阻塞等待。"""
        while True:
            with self._lock:
                now = time.monotonic()
                if now < self._cooldown_until:
                    wait = self._cooldown_until - now
                else:
                    self._tokens = min(
                        self.capacity, self._tokens + (now - self._updated) * self.rps
                    )
                    self._updated = now
                    if self._tokens >= 1.0:
                        self._tokens -= 1.0
                        return
                    wait = (1.0 - self._tokens) / self.rps
            time.sleep(min(max(wait, 0.01), 1.0))

    def penalize(self, response: requests.Response | None = None, seconds: float | None = None) -> float:
        """命中限流后让全体线程暂停，返回实际等待秒数。"""
        delay = seconds
        if delay is None and response is not None:
            delay = self._parse_delay(response)
        delay = min(max(delay or 1.5, 1.0), 60.0)
        with self._lock:
            self._cooldown_until = max(self._cooldown_until, time.monotonic() + delay)
            self._tokens = 0.0
            self._updated = time.monotonic()
        return delay

    @staticmethod
    def _parse_delay(response: requests.Response) -> float | None:
        headers = getattr(response, "headers", None) or {}
        retry_after = headers.get("Retry-After")
        if retry_after:
            try:
                return float(retry_after)
            except (TypeError, ValueError):
                pass
        # BMCLAPI 的 Reset-short 表示「还有多少秒重置」，直接拿来当冷却
        for key in ("X-RateLimit-Reset-short", "X-RateLimit-Reset-long"):
            value = headers.get(key)
            if value:
                try:
                    return max(float(value), 1.0)
                except (TypeError, ValueError):
                    continue
        return None


@dataclass
class DownloadTask:
    """一次文件下载任务。"""

    url: str
    dest: Path
    sha1: str | None = None
    size: int | None = None
    fallback_urls: list[str] = field(default_factory=list)
    label: str = ""

    @property
    def display_name(self) -> str:
        return self.label or self.dest.name


@dataclass
class DownloadResult:
    succeeded: list[DownloadTask] = field(default_factory=list)
    skipped: list[DownloadTask] = field(default_factory=list)
    failed: list[tuple[DownloadTask, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failed

    @property
    def total_done(self) -> int:
        return len(self.succeeded) + len(self.skipped)


def file_sha1(path: Path, chunk_size: int = 1 << 20) -> str:
    """计算文件 SHA1。"""
    digest = hashlib.sha1()
    with open(path, "rb") as fp:
        while True:
            chunk = fp.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


class ProgressTracker:
    """线程安全的下载进度统计，带节流回调。"""

    def __init__(
        self,
        total_files: int,
        total_bytes: int,
        callback: Callable[[int, int, int, int, str], None] | None = None,
        interval: float = 0.12,
    ) -> None:
        self.total_files = max(total_files, 1)
        self.total_bytes = max(total_bytes, 1)
        self._done_files = 0
        self._done_bytes = 0
        self._callback = callback
        self._interval = interval
        self._last_emit = 0.0
        self._lock = threading.Lock()
        self._current = ""

    def add_bytes(self, count: int, label: str = "") -> None:
        with self._lock:
            self._done_bytes += count
            if label:
                self._current = label
            self._emit_locked(force=False)

    def rollback_bytes(self, count: int) -> None:
        with self._lock:
            self._done_bytes = max(0, self._done_bytes - count)

    def complete_file(self, label: str = "") -> None:
        with self._lock:
            self._done_files += 1
            if label:
                self._current = label
            self._emit_locked(force=True)

    def set_label(self, label: str) -> None:
        with self._lock:
            self._current = label
            self._emit_locked(force=False)

    def _emit_locked(self, force: bool) -> None:
        if not self._callback:
            return
        now = time.monotonic()
        if not force and now - self._last_emit < self._interval:
            return
        self._last_emit = now
        self._callback(
            self._done_files,
            self.total_files,
            self._done_bytes,
            self.total_bytes,
            self._current,
        )

    @property
    def done_bytes(self) -> int:
        with self._lock:
            return self._done_bytes

    @property
    def done_files(self) -> int:
        with self._lock:
            return self._done_files


class Downloader:
    """并发下载执行器。"""

    def __init__(
        self,
        workers: int = 8,
        retries: int = 3,
        timeout: tuple[int, int] = (10, 60),
        progress_callback: Callable[[int, int, int, int, str], None] | None = None,
        session: requests.Session | None = None,
        rate_limit: float = 60.0,
        resume: bool = True,
        parallel: bool = True,
    ) -> None:
        self.workers = max(1, workers)
        self.retries = max(1, retries)
        self.timeout = timeout
        self.progress_callback = progress_callback
        self.session = session
        self.rate_limit = float(rate_limit)
        self.resume = resume
        self.parallel = parallel
        # 常态只是「防突发」，真正的刹车交给 429 触发的冷却
        self.gate = RateGate(rps=rate_limit, burst=max(4, self.workers))
        # host -> 连续失败次数；达到阈值后该 host 的 URL 会被排到候选末尾
        self._host_failures: dict[str, int] = {}
        self._host_lock = threading.Lock()
        # 这些 host 已经证明「并发 Range 会 429」，不再对它们切段
        self._range_bad_hosts: set[str] = set()

    # ---- 内部工具 -----------------------------------------------------
    def _make_session(self) -> requests.Session:
        if self.session is not None:
            return self.session
        session = requests.Session()
        # 必须带上浏览器 UA：BMCLAPI 会 302 到高校镜像（lzu），
        # 该镜像按 User-Agent 反爬，requests 默认 UA 一律 403。
        session.headers.update(DEFAULT_HEADERS)
        adapter = requests.adapters.HTTPAdapter(
            pool_connections=self.workers * 4,
            pool_maxsize=self.workers * 4 + PARALLEL_MAX_PARTS,
        )
        session.mount("https://", adapter)
        session.mount("http://", adapter)
        return session

    @staticmethod
    def _is_satisfied(task: DownloadTask) -> bool:
        """判断目标文件是否已存在且可信。

        优先用体积做快速判断（避免每次启动都重算大文件 SHA1），
        体积无法判断时才退回校验哈希。
        """
        dest = task.dest
        if not dest.is_file():
            return False
        try:
            actual_size = dest.stat().st_size
        except OSError:
            return False

        # 显式声明为空文件时，存在即满足
        if task.size is not None:
            return actual_size == task.size

        if task.sha1:
            return file_sha1(dest) == task.sha1.lower()

        return actual_size > 0

    # ---- 坏源熔断 -------------------------------------------------------
    @staticmethod
    def _host_of(url: str) -> str:
        try:
            return urlsplit(url).netloc.lower()
        except ValueError:
            return ""

    def _order_urls(self, urls: list[str]) -> list[str]:
        """把连续失败的 host 排到候选末尾。

        典型场景：BMCLAPI 的某个签名 CDN 节点彻底挂了，而它排在首位。
        熔断后先走官方源，比死磕一个挂掉的节点快得多。
        """
        with self._host_lock:
            failures = dict(self._host_failures)

        def rank(url: str) -> int:
            return 1 if failures.get(self._host_of(url), 0) >= BAD_HOST_THRESHOLD else 0

        return sorted(urls, key=rank)

    def _note_success(self, url: str) -> None:
        host = self._host_of(url)
        with self._host_lock:
            self._host_failures.pop(host, None)

    def _note_failure(self, url: str) -> None:
        host = self._host_of(url)
        if not host:
            return
        with self._host_lock:
            self._host_failures[host] = self._host_failures.get(host, 0) + 1

    def _note_range_limited(self, url: str) -> None:
        """记下「这个 host 并发切段会被限流」，后续大文件直接走单连接。"""
        host = self._host_of(url)
        if not host:
            return
        with self._host_lock:
            self._range_bad_hosts.add(host)

    # ---- 大文件多段并行 -----------------------------------------------
    @staticmethod
    def _part_path(task: DownloadTask, index: int) -> Path:
        return task.dest.with_name(f"{task.dest.name}.p{index}")

    def _should_parallelize(self, task: DownloadTask, url: str = "") -> bool:
        """只有「大且有哈希」的文件才值得切段。

        小文件切段的收益还抵不上建连开销，而没有 sha1 就无法确认拼出来的
        东西是对的 —— 这两种情况一律走单连接。
        """
        if not (self.parallel and task.sha1 and task.size and task.size >= PARALLEL_MIN_SIZE):
            return False
        host = self._host_of(url)
        with self._host_lock:
            # 这个 host 已经证明「并发 Range 会 429」，就别再招它了
            return host not in self._range_bad_hosts

    @staticmethod
    def _part_ladder(size: int) -> list[int]:
        """段数梯次：先冲 4 段，被限流就退到 2 段，再不行交给单连接。"""
        best = max(2, min(PARALLEL_MAX_PARTS, size // PARALLEL_MIN_PART))
        ladder = [best]
        if best > 2:
            ladder.append(2)
        return ladder

    @staticmethod
    def _is_rate_limited(exc: Exception) -> bool:
        response = getattr(exc, "response", None)
        return getattr(response, "status_code", None) in (403, 429)

    def _download_parallel(
        self,
        session: requests.Session,
        task: DownloadTask,
        urls: list[str],
        tmp_path: Path,
        tracker: ProgressTracker,
        count: int,
    ) -> bool:
        """把一个文件切成 count 段并行拉，拼装后校验。

        返回 True 表示成功；返回 False 表示拼出来的哈希不对（调用方退回
        单连接）。抛异常则表示这一段路线走不通，同样交给调用方兜底。
        """
        size = task.size or 0
        bounds = [size * i // count for i in range(count + 1)]
        paths = [self._part_path(task, i) for i in range(count)]
        tmp_path.parent.mkdir(parents=True, exist_ok=True)

        def work(index: int) -> None:
            self._download_part(
                session, task, urls, paths[index], bounds[index], bounds[index + 1] - 1, tracker
            )

        with ThreadPoolExecutor(max_workers=count, thread_name_prefix="part") as pool:
            futures = [pool.submit(work, i) for i in range(count)]
            for future in futures:
                future.result()  # 任一段失败就让整条并行路线终止

        # 拼装 + 边拼边算哈希，避免再读一遍 20MB
        digest = hashlib.sha1()
        with open(tmp_path, "wb") as out:
            for path in paths:
                with open(path, "rb") as fp:
                    while True:
                        chunk = fp.read(1 << 20)
                        if not chunk:
                            break
                        digest.update(chunk)
                        out.write(chunk)

        if digest.hexdigest().lower() != (task.sha1 or "").lower():
            for path in paths:
                path.unlink(missing_ok=True)
            tmp_path.unlink(missing_ok=True)
            return False

        if task.dest.exists():
            task.dest.unlink()
        tmp_path.replace(task.dest)
        for path in paths:
            path.unlink(missing_ok=True)
        tracker.complete_file(task.display_name)
        return True

    def _download_part(
        self,
        session: requests.Session,
        task: DownloadTask,
        urls: list[str],
        path: Path,
        start: int,
        end: int,
        tracker: ProgressTracker,
    ) -> None:
        need = end - start + 1
        have = path.stat().st_size if path.exists() else 0
        if have > need:
            path.unlink(missing_ok=True)
            have = 0
        if have >= need:
            return

        last_error: Exception | None = None
        attempts = self.retries + 1
        for attempt in range(attempts):
            url = urls[attempt % len(urls)]
            try:
                self._fetch_range(session, task, url, path, start + have, end, tracker)
                return
            except (requests.RequestException, OSError, ValueError) as exc:
                last_error = exc
                have = path.stat().st_size if path.exists() else 0
                if have >= need:
                    return
                if attempt < attempts - 1:
                    time.sleep(self._retry_delay(exc, attempt, len(urls)))

        raise RuntimeError(f"分段下载失败: {task.display_name} ({last_error})")

    def _fetch_range(
        self,
        session: requests.Session,
        task: DownloadTask,
        url: str,
        path: Path,
        first: int,
        last: int,
        tracker: ProgressTracker,
    ) -> None:
        expected = last - first + 1
        headers = dict(DEFAULT_HEADERS)
        headers["Range"] = f"bytes={first}-{last}"

        self.gate.acquire()
        with session.get(url, stream=True, timeout=self.timeout, headers=headers) as response:
            status = response.status_code
            if status in (403, 429, 503):
                self.gate.penalize(response)
            response.raise_for_status()
            if status != 206:
                # 服务端无视 Range 直接给全文，分段就没有意义了
                raise ValueError("服务端不支持 Range")

            written = 0
            with open(path, "ab" if first > 0 else "wb") as fp:
                for chunk in response.iter_content(CHUNK_SIZE):
                    if not chunk:
                        continue
                    fp.write(chunk)
                    written += len(chunk)
                    tracker.add_bytes(len(chunk), task.display_name)
                    if written >= expected:
                        break

    def _clear_parts(self, task: DownloadTask, tracker: ProgressTracker) -> None:
        """放弃并行路线：删掉段文件，并把已计入的字节退回进度条。"""
        freed = 0
        for path in task.dest.parent.glob(f"{task.dest.name}.p*"):
            try:
                freed += path.stat().st_size
                path.unlink()
            except OSError:
                continue
        tmp_path = task.dest.with_name(task.dest.name + ".part")
        tmp_path.unlink(missing_ok=True)
        if freed:
            tracker.rollback_bytes(freed)

    # ---- 单个文件 -------------------------------------------------------
    def _download_one(
        self,
        session: requests.Session,
        task: DownloadTask,
        tracker: ProgressTracker,
    ) -> None:
        urls = self._order_urls([u for u in [task.url, *task.fallback_urls] if u])
        if not urls:
            raise RuntimeError(f"下载失败: {task.display_name} (没有可用地址)")

        tmp_path = task.dest.with_name(task.dest.name + ".part")
        last_error: Exception | None = None

        # 大文件先走多段并行：单连接跑不满带宽时，这是唯一能明显提速的路。
        # 段数按梯次降级 —— BMCLAPI 并发 6 段会 429，4 段才是它的舒适区，
        # 再被限流就退到 2 段，最后交回单连接。
        if self._should_parallelize(task, urls[0]):
            for count in self._part_ladder(task.size or 0):
                try:
                    if self._download_parallel(session, task, urls, tmp_path, tracker, count):
                        self._note_success(urls[0])
                        return
                    break  # 哈希对不上：并行这条路本身不靠谱，直接走单连接
                except (requests.RequestException, OSError, ValueError, RuntimeError) as exc:
                    last_error = exc
                    self._clear_parts(task, tracker)
                    if self._is_rate_limited(exc):
                        self._note_range_limited(urls[0])
                        continue  # 退一段再试
                    break

        # 每条 URL 至少试一轮，再叠加 retries 轮
        attempts = max(len(urls), self.retries + 1) * len(urls)

        for attempt in range(attempts):
            url = urls[attempt % len(urls)]
            try:
                self._transfer(session, task, url, tmp_path, tracker)
                self._note_success(url)
                return
            except (requests.RequestException, OSError, ValueError) as exc:
                last_error = exc
                self._note_failure(url)
                if attempt < attempts - 1:
                    time.sleep(self._retry_delay(exc, attempt, len(urls)))

        raise RuntimeError(f"下载失败: {task.display_name} ({last_error})")

    def _transfer(
        self,
        session: requests.Session,
        task: DownloadTask,
        url: str,
        tmp_path: Path,
        tracker: ProgressTracker,
    ) -> None:
        """下载单个 URL 到 .part，支持 Range 续传。

        续传为什么重要：BMCLAPI 现在会把 client.jar 跳到境外的签名 CDN，
        实测 13 MB 在 40 秒左右会断流。没有续传的话，重试就是从 0 重下，
        三次之后必然放弃；有续传则只补剩余字节。
        """
        tmp_path.parent.mkdir(parents=True, exist_ok=True)

        resume_from = 0
        if self.resume and task.sha1:
            # 只对可校验的文件续传：万一拼错了还能靠 sha1 发现
            try:
                resume_from = tmp_path.stat().st_size
            except OSError:
                resume_from = 0
            if task.size is not None and resume_from > task.size:
                tmp_path.unlink(missing_ok=True)
                resume_from = 0

        headers = dict(DEFAULT_HEADERS)
        if resume_from:
            headers["Range"] = f"bytes={resume_from}-"

        self.gate.acquire()
        with session.get(url, stream=True, timeout=self.timeout, headers=headers) as response:
            status = response.status_code
            if status in (403, 429, 503):
                # 先让全体线程一起停，再抛出去重试
                self.gate.penalize(response)
            if status == 416 and resume_from:
                # 碎片比目标还大，说明不可信，丢掉重来
                tmp_path.unlink(missing_ok=True)
                raise ValueError("断点区间无效，重新下载")
            response.raise_for_status()

            digest = hashlib.sha1()
            if resume_from and status == 206:
                mode = "ab"
                # 先把已计过的量扣掉，再随读取重新计入 —— 否则重试时
                # 同一批字节会被算两遍，进度条冲到 120%。
                tracker.rollback_bytes(resume_from)
                with open(tmp_path, "rb") as fp:
                    while True:
                        chunk = fp.read(1 << 20)
                        if not chunk:
                            break
                        digest.update(chunk)
                        tracker.add_bytes(len(chunk), task.display_name)
            else:
                # 服务端不认 Range（返回 200 全量），或本来就没有碎片
                resume_from = 0
                mode = "wb"

            written = 0
            try:
                with open(tmp_path, mode) as fp:
                    for chunk in response.iter_content(CHUNK_SIZE):
                        if not chunk:
                            continue
                        fp.write(chunk)
                        digest.update(chunk)
                        written += len(chunk)
                        tracker.add_bytes(len(chunk), task.display_name)
            except (requests.RequestException, OSError):
                # 保留 .part，下一次尝试从这里续
                tracker.rollback_bytes(written)
                raise

        total = resume_from + written
        if task.size is not None and total != task.size:
            tmp_path.unlink(missing_ok=True)
            tracker.rollback_bytes(written)
            raise ValueError(f"体积不符（期望 {task.size}，实得 {total}）")

        if task.sha1 and digest.hexdigest().lower() != task.sha1.lower():
            # 碎片被不同源拼过，直接丢弃，别留着继续污染下一次
            tmp_path.unlink(missing_ok=True)
            tracker.rollback_bytes(written)
            raise ValueError(
                f"哈希不匹配（期望 {task.sha1[:12]}…，实际 {digest.hexdigest()[:12]}…）"
            )

        # 空文件是合法的：清单里会显式声明 size=0，
        # 例如 Java 运行时的 lib/security/trusted.libraries。
        if total == 0 and task.size:
            tmp_path.unlink(missing_ok=True)
            raise ValueError("下载内容为空")

        if task.dest.exists():
            task.dest.unlink()
        tmp_path.replace(task.dest)
        tracker.complete_file(task.display_name)

    @staticmethod
    def _retry_delay(exc: Exception, attempt: int, url_count: int) -> float:
        """计算重试前的等待秒数。

        BMCLAPI 的 maven 会 302 到高校镜像（cernet → lzu），该镜像有两道门槛：
          - UA 拒绝名单：python-requests 默认 UA 稳定 403
            （已通过统一 User-Agent 绕开，见 core/mojang.py）
          - IP 限流：短时间高频请求会让所有 UA 变 429

        第二道门槛现在由 ``RateGate`` 统一冷却（按服务端返回的
        ``Retry-After`` / ``X-RateLimit-Reset-short`` 让全体线程一起停），
        所以这里只留一点点错峰时间，不再各自指数退避 —— 否则 16 个线程
        会同时醒来、同时再撞一次限流。
        """
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)

        if status in (403, 429, 503):
            return 0.4 + 0.2 * min(attempt, 5)

        # 普通网络抖动：小幅递增即可
        return 0.3 * (attempt + 1)

    # ---- 对外接口 -----------------------------------------------------
    def run(self, tasks: Iterable[DownloadTask]) -> DownloadResult:
        """执行一批下载任务。"""
        task_list = list(tasks)
        result = DownloadResult()
        if not task_list:
            return result

        # 预先剔除已完整的文件，让进度条总量更准确
        pending: list[DownloadTask] = []
        planned_bytes = 0
        for task in task_list:
            if self._is_satisfied(task):
                result.skipped.append(task)
                continue
            pending.append(task)
            planned_bytes += task.size or 0

        if not pending:
            return result

        tracker = ProgressTracker(
            total_files=len(pending),
            total_bytes=planned_bytes or len(pending),
            callback=self.progress_callback,
        )
        # 已跳过的文件直接计入完成量
        if result.skipped:
            for _ in result.skipped:
                tracker.complete_file("已存在")

        session = self._make_session()
        lock = threading.Lock()

        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            futures = {
                pool.submit(self._download_one, session, task, tracker): task
                for task in pending
            }
            for future in as_completed(futures):
                task = futures[future]
                try:
                    future.result()
                    with lock:
                        result.succeeded.append(task)
                except Exception as exc:  # noqa: BLE001 - 需要收集所有失败原因
                    with lock:
                        result.failed.append((task, str(exc)))

        if self.session is None:
            session.close()

        return result
