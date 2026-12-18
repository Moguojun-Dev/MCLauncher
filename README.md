# MCLauncher 🐱⛏️

一个基于 **Python + PySide6** 的 Minecraft Java 版启动器，界面清爽，开箱即用。

> 非官方项目，与 Mojang Studios / Microsoft 无关联。Minecraft 是 Mojang Studios 的商标。

## ✨ 功能特性

- 🔐 微软正版登录 / 离线模式
- 🧶 Fabric / Forge / NeoForge 一键安装
- ☕ Java 运行时自动检测、下载与装配
- 🌐 多下载源切换与自动测速
- 📦 Modrinth `.mrpack` 整合包导入
- 🗂️ 存档管理与游戏目录智能推荐
- 🧠 内存参数自动推荐与自定义
- 📋 实时日志面板与下载管理
- 🎨 深色主题、高 DPI 适配

## 📸 截图

> 截图待补充。

## 🚀 安装与运行

### 方式一：直接运行源码

要求：**Python 3.10+**，Windows 10/11。

```bash
git clone https://github.com/Moguojun-Dev/MCLauncher.git
cd MCLauncher
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

### 方式二：打包为 EXE

```bash
pip install pyinstaller
python scripts/build.py
```

打包产物位于 `dist_new/MCLauncher.exe`。

## 🛠️ 技术栈

| 技术 | 用途 |
| :--- | :--- |
| Python 3.10+ | 核心逻辑 |
| PySide6 6.8+ | 桌面 GUI |
| requests | 网络请求 |
| PyInstaller | 单文件 EXE 打包 |

## 📁 目录结构

```text
MCLauncher/
├── core/               # 核心引擎：登录、下载、安装、Java、启动
│   └── auth/           # 微软正版 / 离线登录
│   └── loaders/        # Fabric / Forge / NeoForge 安装器
├── ui/                 # PySide6 界面
│   └── pages/          # 首页、版本、账号、下载、存档、设置
├── assets/             # 图标与静态资源
├── scripts/            # 构建与诊断脚本
├── data/               # 本地运行数据（不纳入版本控制）
├── main.py             # 程序入口
├── requirements.txt    # Python 依赖
└── MCLauncher.spec     # PyInstaller 配置
```

## 🧪 测试与诊断

`scripts/` 目录提供了一系列冒烟测试和诊断脚本，覆盖下载源探测、Java 检测、整合包安装、日志面板等。

## ⚠️ 免责声明

- 本项目仅供学习交流，不提供任何游戏本体或付费资源。
- 微软正版登录需要你拥有合法的 Minecraft 账号。
- 使用本软件产生的一切问题由使用者自行承担。
- 本项目为非官方项目，与 Mojang Studios / Microsoft 无任何关联。

## 📄 许可证

本项目基于 [GNU General Public License v3.0](LICENSE) 开源。

你可以自由使用、修改和分发本项目，但需遵守 GPL-3.0 条款：

- 分发时必须保留原始版权声明和许可证
- 分发修改版本时必须以相同的 GPL-3.0 许可证开放源码
- 本项目不提供任何担保

Copyright (C) 2026 Moguojun-Dev
