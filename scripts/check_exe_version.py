"""读取 exe 的 Windows 版本资源，验证打包时嵌入了版本信息。

用法：python scripts/check_exe_version.py <exe路径>
不传路径时检查 dist_new/MCLauncher.exe。
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:  # noqa: BLE001
    pass

from core import __version__  # noqa: E402


def read_version_info(path: Path) -> dict[str, str] | None:
    """用 Win32 Version API 读出 exe 的字符串版本信息。"""
    kernel32 = ctypes.windll.kernel32
    version32 = ctypes.windll.version

    size = version32.GetFileVersionInfoSizeW(str(path), None)
    if not size:
        return None

    data = ctypes.create_string_buffer(size)
    if not version32.GetFileVersionInfoW(str(path), 0, size, data):
        return None

    # 先查语言代码页，再按它取字符串表
    # （Translation 结构是两个 16 位整数：语言 ID + 代码页）
    lang_ptr = ctypes.c_void_p()
    length = wt.UINT()
    if not version32.VerQueryValueW(
        data, "\\VarFileInfo\\Translation", ctypes.byref(lang_ptr), ctypes.byref(length)
    ):
        return None
    raw = ctypes.string_at(lang_ptr.value, 4)
    lang_id = raw[0] | (raw[1] << 8)
    code_page = raw[2] | (raw[3] << 8)
    prefix = f"\\StringFileInfo\\{lang_id:04x}{code_page:04x}\\"

    info: dict[str, str] = {}
    str_value = wt.LPWSTR()
    for key in (
        "CompanyName",
        "FileDescription",
        "FileVersion",
        "ProductName",
        "ProductVersion",
        "LegalCopyright",
        "OriginalFilename",
    ):
        if version32.VerQueryValueW(
            data, prefix + key, ctypes.byref(str_value), ctypes.byref(length)
        ):
            info[key] = str_value.value
    return info


def main() -> int:
    exe = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path(__file__).resolve().parent.parent / "dist_new" / "MCLauncher.exe"
    )
    print(f"目标：{exe}")
    if not exe.is_file():
        print("文件不存在")
        return 1

    info = read_version_info(exe)
    if info is None:
        print("[FAIL] exe 没有版本资源（右键属性 → 详细信息为空）")
        return 1

    print()
    for key, text in info.items():
        print(f"  {key:<18} {text}")

    print()
    failures: list[str] = []
    checks = [
        ("ProductName", "MCLauncher"),
        ("CompanyName", "Walve Corporation"),
        ("FileVersion", __version__),
        ("ProductVersion", __version__),
    ]
    for key, want in checks:
        got = info.get(key, "")
        ok = got == want
        print(f"  [{'OK ' if ok else 'FAIL'}] {key} = {got!r}（期望 {want!r}）")
        if not ok:
            failures.append(key)

    print()
    if failures:
        print(f"  {len(failures)} 项不符")
        return 1
    print("  版本资源完整 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
