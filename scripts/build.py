"""把启动器打包成单文件 exe。

前置条件：
    <venv>/Scripts/python.exe -m pip install pyinstaller
    <venv>/Scripts/python.exe -m pip install -r requirements.txt

运行：
    <venv>/Scripts/python.exe scripts/build.py

产物：
    dist/MCLauncher.exe
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import __version__  # noqa: E402  版本号唯一来源：core/__init__.py

ENTRY = ROOT / "main.py"
APP_NAME = "MCLauncher"
COMPANY = "Walve Corporation"


def _version_quad(version: str) -> str:
    """「1.0.0」→「1, 0, 0, 0」。Windows 资源要求四段版本号。"""
    parts = (version.split(".") + ["0", "0", "0", "0"])[:4]
    return ", ".join(parts)


def write_version_file(path: Path) -> None:
    """生成 PyInstaller 的 --version-file。

    没有它，exe 右键属性 → 详细信息就是「三无」：
    产品名、公司、版本号全空。内容是 Python 语法（PyInstaller 会 exec 它），
    语言用 0804 简体中文，FileDescription 会显示在任务管理器进程名旁边。
    """
    quad = _version_quad(__version__)
    path.write_text(
        f"""# UTF-8
# 由 scripts/build.py 自动生成，勿手改；版本号改 core/__init__.py 的 __version__
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({quad}),
    prodvers=({quad}),
    mask=0x3F,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0),
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          "080404b0",
          [
            StringStruct("CompanyName", "{COMPANY}"),
            StringStruct("FileDescription", "Minecraft Java 版启动器"),
            StringStruct("FileVersion", "{__version__}"),
            StringStruct("InternalName", "{APP_NAME}"),
            StringStruct("LegalCopyright", "仅供学习交流使用"),
            StringStruct("OriginalFilename", "{APP_NAME}.exe"),
            StringStruct("ProductName", "{APP_NAME}"),
            StringStruct("ProductVersion", "{__version__}"),
          ],
        )
      ]
    ),
    VarFileInfo([VarStruct("Translation", [2052, 1200])]),
  ],
)
""",
        encoding="utf-8",
    )


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("未安装 PyInstaller，请先执行：")
        print(f"  {sys.executable} -m pip install pyinstaller")
        return 1

    for stale in (ROOT / "build", ROOT / "dist"):
        if stale.is_dir():
            shutil.rmtree(stale, ignore_errors=True)

    icon = ROOT / "assets" / "app.ico"
    if not icon.is_file():
        print("图标缺失，正在生成 …")
        subprocess.run([sys.executable, str(ROOT / "scripts" / "make_icon.py")], cwd=str(ROOT))

    version_file = ROOT / "build" / "version_info.txt"
    version_file.parent.mkdir(parents=True, exist_ok=True)
    write_version_file(version_file)

    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        f"--name={APP_NAME}",
        f"--version-file={version_file}",
        # 没有 --icon 时 PyInstaller 会塞自己的默认图标（蓝底黄蛇）
        f"--icon={ROOT / 'assets' / 'app.ico'}",
        # 输出到 dist_new：dist 里的旧 exe 可能正在运行（被 Windows 锁定），
        # 直接覆盖会失败；装好新版后再手动替换或关闭旧程序。
        f"--distpath={ROOT / 'dist_new'}",
        # 界面用到 Qt 的网络模块（微软登录走 HTTPS）与 SVG（主题图标）
        "--collect-submodules=PySide6.QtNetwork",
        # 砍掉用不到的大块依赖，显著缩小体积
        "--exclude-module=PySide6.Qt3DCore",
        "--exclude-module=PySide6.Qt3DRender",
        "--exclude-module=PySide6.QtCharts",
        "--exclude-module=PySide6.QtDataVisualization",
        "--exclude-module=PySide6.QtMultimedia",
        "--exclude-module=PySide6.QtMultimediaWidgets",
        "--exclude-module=PySide6.QtQuick3D",
        "--exclude-module=PySide6.QtWebEngineCore",
        "--exclude-module=PySide6.QtWebEngineWidgets",
        "--exclude-module=PySide6.QtWebEngineQuick",
        "--exclude-module=tkinter",
        "--exclude-module=matplotlib",
        "--exclude-module=numpy",
        "--exclude-module=PIL",
        f"--paths={ROOT}",
        str(ENTRY),
    ]

    print("执行打包命令：")
    print("  " + " ".join(command))
    result = subprocess.run(command, cwd=str(ROOT))
    if result.returncode != 0:
        print("\n打包失败。")
        return result.returncode

    exe = ROOT / "dist_new" / f"{APP_NAME}.exe"
    if exe.is_file():
        size_mb = exe.stat().st_size / 1024 / 1024
        print(f"\n打包完成：{exe}  ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
