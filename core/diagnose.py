"""把崩溃 / 报错日志翻译成人话，并给出下一步建议。

规则是「特征子串 → (结论, 建议)」——按从具体到笼统的顺序匹配，
命中第一条即返回。只依赖标准库，方便单独测试。
"""

from __future__ import annotations

# (特征列表, 结论, 建议)
_RULES: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (
        ("OutOfMemoryError", "Java heap space", "GC overhead limit exceeded"),
        "内存不够用",
        "把「最大内存」调大一些（比如 4096 MB），关闭占内存的后台程序，并把渲染距离降到 8 区块以内。",
    ),
    (
        (
            "UnsupportedClassVersionError",
            "has been compiled by a more recent version of the Java Runtime",
        ),
        "Java 版本偏低",
        "这个游戏版本需要更高版本的 Java。到「设置 → Java」换一个较新的 Java，或让启动器自动下载对应版本。",
    ),
    (
        ("MixinApplyError", "ModLoadingException", "MixinTransformerError", "Mod Loading has failed"),
        "模组加载失败 / 模组冲突",
        "检查 mods 文件夹：是否有版本不匹配、重复安装或缺少前置模组的模组。可以先把 mods 清空，再逐个放回排查。",
    ),
    (
        (
            "GLFW error",
            "Pixel format not accelerated",
            "WGL: The driver does not appear to support OpenGL",
            "OpenGL 3.2",
        ),
        "显卡驱动或 OpenGL 不支持",
        "更新显卡驱动；老显卡或核显建议装 Sodium / OptiFine 并降低画质设置。",
    ),
    (
        (
            "Could not create the Java Virtual Machine",
            "Error occurred during initialization of VM",
            "Invalid maximum heap size",
        ),
        "JVM 启动参数不对",
        "多半是内存设置超出范围：确认「最大内存」不超过物理内存，且「最小内存」不大于「最大内存」。",
    ),
    (
        ("NoClassDefFoundError", "ClassNotFoundException", "NoSuchMethodError", "LinkageError"),
        "依赖库缺失或版本不匹配",
        "让启动器重新校验并补齐文件（在「版本管理」里点启动会自动检查）；仍然报错就删掉这个版本重新安装。",
    ),
    (
        (
            "UnknownHostException",
            "SocketTimeoutException",
            "Connection reset",
            "ConnectionResetError",
            "DownloadException",
            "Failed to download",
        ),
        "网络连接失败",
        "到「设置 → 下载源」换一个源后重试；如果用了代理/VPN，先关掉再试。",
    ),
    (
        ("The game crashed", "Crash report saved to", "Exception in thread"),
        "游戏崩溃",
        "查看日志里第一条红色错误，或到「日志目录」打开 latest.log / crash-*.txt 进一步查看。",
    ),
)


def diagnose_line(line: str) -> tuple[str, str] | None:
    """检查一行日志，命中规则则返回 (结论, 建议)。"""
    if not line:
        return None
    for needles, title, advice in _RULES:
        for needle in needles:
            if needle in line:
                return title, advice
    return None
