"""Minecraft 版本 JSON 的 rules 条件判定。

Mojang 用一套 `rules` 数组来自描述「某个库文件 / 某个游戏参数在什么平台上生效」。
判定规则（官方行为）：

    - rules 为空或缺失  -> 默认生效
    - 按顺序遍历规则，最后一条匹配成功的规则决定结果
      action: allow -> 生效
      action: disallow -> 不生效
    - 一条规则内部多个条件之间是 AND 关系

这套逻辑是启动器最容易出错的地方，所以单独抽出来并覆盖测试。
"""

from __future__ import annotations

import platform
import re
from typing import Any, Mapping


def current_os() -> str:
    """返回 Mojang 风格的操作系统名：windows / osx / linux。"""
    if platform.system() == "Windows":
        return "windows"
    if platform.system() == "Darwin":
        return "osx"
    return "linux"


def current_arch() -> str:
    """返回 Mojang 风格的架构名：x86 / x86_64 / arm64 / arm32。"""
    machine = platform.machine().lower()
    if machine in ("amd64", "x86_64", "x64"):
        return "x86_64"
    if machine in ("i386", "i686", "x86"):
        return "x86"
    if machine in ("aarch64", "arm64"):
        return "arm64"
    if machine.startswith("arm"):
        return "arm32"
    return machine


def _os_version_string() -> str:
    """用于匹配 Windows 的 os.version 正则（例如 "^10\\."）。"""
    if current_os() == "windows":
        return platform.version()
    return platform.release()


def _match_one(rule: Mapping[str, Any], features: Mapping[str, bool]) -> bool:
    """判断单条规则的所有条件是否同时满足。"""
    os_rule = rule.get("os")
    if os_rule:
        name = os_rule.get("name")
        if name and name != current_os():
            return False

        arch = os_rule.get("arch")
        if arch:
            # 注意：老版本会用 "x86" 表示 32 位，Mojang 对 arch 的匹配是精确匹配
            if arch != current_arch():
                # 特殊兼容：规则写 x86 但实际是 x86_64 时，很多启动器选择不匹配
                return False

        version_re = os_rule.get("version")
        if version_re:
            try:
                if not re.search(version_re, _os_version_string()):
                    return False
            except re.error:
                # 正则本身不合法时，保守地判定为不匹配
                return False

    feat_rule = rule.get("features")
    if feat_rule:
        for key, expected in feat_rule.items():
            if bool(features.get(key, False)) != bool(expected):
                return False

    return True


def allowed_by_rules(
    rules: list[Mapping[str, Any]] | None,
    features: Mapping[str, bool] | None = None,
) -> bool:
    """根据 rules 判定该条目在当前环境是否生效。

    features 用于提供 has_custom_resolution、is_demo_user 等运行期特性开关。
    """
    if not rules:
        return True

    feats = features or {}
    result = False
    for rule in rules:
        if _match_one(rule, feats):
            result = rule.get("action") == "allow"
    return result


def matches_os_name(names: list[str] | None) -> bool:
    """部分加载器（如 Forge 的旧版库）用 `os.name` 字段做粗略平台过滤。"""
    if not names:
        return True
    return current_os() in names
