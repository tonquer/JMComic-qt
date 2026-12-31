<div align="center">

<img src="res/icon/logo_round.png" alt="JMComic-qt Logo" width="96" />

# JMComic-qt

**跨平台禁漫天堂 PC 客户端（基于 Python & PySide6 / Qt6）**

[![License](https://img.shields.io/github/license/tonquer/JMComic-qt)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)](#安装与使用)
[![Release](https://img.shields.io/github/v/release/tonquer/JMComic-qt)](https://github.com/tonquer/JMComic-qt/releases)
[![Downloads](https://img.shields.io/github/downloads/tonquer/JMComic-qt/total.svg)](https://github.com/tonquer/JMComic-qt/releases)
[![CI](https://github.com/tonquer/JMComic-qt/actions/workflows/CI.yml/badge.svg)](https://github.com/tonquer/JMComic-qt/actions/workflows/CI.yml)

[功能特性](#功能特性) · [安装与使用](#安装与使用) · [常见问题](#常见问题) · [源码运行与编译](#源码运行与编译) · [相关项目](#相关项目) · [致谢](#致谢)

</div>

> [!IMPORTANT]
> 本项目仅供技术研究与学习交流使用，请勿用于任何其他用途。
> 如果觉得本项目对你有帮助，欢迎点个 **Star** 支持；使用中遇到问题或有功能建议，欢迎提交 [Issue](https://github.com/tonquer/JMComic-qt/issues)。

---

## 功能特性

### 多模式流畅阅读器
- **7 种阅读模式**：上下滚动、等宽模式、左右翻页、左右双页、右左双页、左右滚动、右左滚动。
- **顺滑体验**：基于 Qt6 与 VSync 平滑滚动，支持多页预加载、画面缩放、快捷键自定义与离线模式阅读。

### 下载、格式转换与 NAS 备份
- **批量下载管理**：支持多线程下载、失败自动重试。
- **自定义格式转换**：支持为下载/转换任务配置静态图与动图格式转换规则（`JPG` / `PNG` / `WebP` / `GIF` / `JXL` / `APNG`）。
- **网络存储备份**：支持将已下载漫画备份至 **WebDAV**、**SMB / SMBv3** 或本地目录。

### 本地漫画阅读
- 支持直接导入本地文件夹以及 `.zip`、`.cbz`、`.pdf` 格式漫画文件，配合本地目录分组管理，离线即开即看。

### AI 图像超分辨率（sr-vulkan）
- 基于 [`sr-vulkan`](https://github.com/moecodelab/sr-ncnn-vulkan)（Vulkan GPU / CPU 推理），支持阅读实时超分、下载自动超分、单图超分工具与**批量超分工具**。
- 支持按场景与规则自动路由模型，兼容[`多系列模型`](https://github.com/moecodelab/sr-ncnn-vulkan-models)，并支持加载外部模型目录（[sr-ncnn-vulkan-models](https://github.com/moecodelab/sr-ncnn-vulkan-models)）。

### 网络与分流优化
- 内置多线路分流测速与切换，支持 HTTP / SOCKS5 / 系统代理。
- 支持 DoH（DNS over HTTPS）、ECH、HTTP/3、自定义 API/图片域名与优选 CDN IP。

### 界面与个性化
- **多主题外观**：内置浅色/深色主题，支持跟随系统自动切换明暗模式。
- **多语言与适配**：支持简体中文、繁體中文、English，支持高分屏缩放、字体自定义、系统托盘。

---

## 安装与使用

前往 [Releases 页面](https://github.com/tonquer/JMComic-qt/releases) 下载对应平台的最新版本安装包：

| 平台 | 发布格式 | 说明 |
| :--- | :--- | :--- |
| **Windows (x64)** | `*_windows_x64.7z` | 免安装绿色版，解压即用 |
| **macOS (Universal2)** | `*_macos_universal2.dmg` | 原生支持 Apple Silicon 与 Intel |
| **Linux (通用 x64)** | `*_linux-glibc2.28.AppImage` / `*_linux-glibc2.39.AppImage` | 按系统 glibc 版本选择 |
| **Ubuntu / Deepin / UOS** | `*_ubuntu_amd64.deb` / `*_uos_amd64.deb` | Debian 系安装包 |

### Windows
1. 从 [Releases](https://github.com/tonquer/JMComic-qt/releases) 下载最新的 `windows_x64.7z` 压缩包并解压（可使用 7-Zip 等工具）。
2. 进入解压目录，双击运行 `start.exe`。
3. 后续更新时，只需下载新版本并覆盖原目录文件即可（数据与配置会保留）。
4. 若超分功能无法初始化或提示缺少 DLL，请安装以下运行库：
   - [Microsoft Visual C++ Redistributable (x64)](https://aka.ms/vs/17/release/vc_redist.x64.exe)
   - [Vulkan Runtime](https://sdk.lunarg.com/sdk/download/1.3.239.0/windows/VulkanRT-1.3.239.0-Installer.exe)

### macOS
1. 从 [Releases](https://github.com/tonquer/JMComic-qt/releases) 下载最新的 `macos_universal2.dmg` 文件并双击挂载。
2. 将 `JMComic.app` 拖入「应用程序 (Applications)」文件夹中。
3. 从启动台 (Launchpad) 打开 `JMComic`。
4. 如果系统提示“应用已损坏，无法打开”，请在终端执行以下命令解除隔离属性后重新打开：
   ```bash
   sudo xattr -r -d com.apple.quarantine /Applications/JMComic.app
   ```

### Linux
- **使用 AppImage（推荐）**：
  1. 下载对应 glibc 版本的 `.AppImage` 文件（可通过 `ldd --version` 查看当前系统 glibc 版本）。
  2. 赋予执行权限并运行：
     ```bash
     chmod +x jmcomic_*.AppImage
     ./jmcomic_*.AppImage
     ```
- **使用 `.deb` 安装包（Ubuntu / Deepin / UOS）**：
  ```bash
  sudo apt install ./jmcomic_*.deb
  ```
  > [!TIP]
  > Deepin / UOS 系统若缺少 Qt 相关 `xcb` 依赖，可先安装 `libxcb-util1`：
  > ```bash
  > wget http://ftp.br.debian.org/debian/pool/main/x/xcb-util/libxcb-util1_0.4.0-1+b1_amd64.deb
  > sudo dpkg -i ./libxcb-util1_0.4.0-1+b1_amd64.deb
  > ```

---

## 常见问题

<details>
<summary><b>1. 超分模型如何配置或扩展？</b></summary>

可在「设置 → 超分设置」中配置本地模型目录。更多预训练模型可前往 [sr-ncnn-vulkan-models](https://github.com/moecodelab/sr-ncnn-vulkan-models) 下载，超分相关配置说明可参考 [超分使用讨论](https://github.com/tonquer/picacg-qt/discussions/76)。

</details>

<details>
<summary><b>2. 无法连接或图片加载缓慢怎么办？</b></summary>

- 点击左下角分流状态进行测速并切换可用线路。
- 在「设置 → 代理与分流」中尝试开启/调整 DoH、ECH、优选 CDN IP，或配置 HTTP / SOCKS5 / 系统代理。
- 详细说明可参考 [代理与分流配置讨论](https://github.com/tonquer/picacg-qt/discussions/48)。

</details>

<details>
<summary><b>3. Windows 下无法使用 GPU 超分或提示 DLL 错误？</b></summary>

请先更新显卡驱动以支持 Vulkan，并安装 [VC++ x64 运行库](https://aka.ms/vs/17/release/vc_redist.x64.exe) 与 [Vulkan Runtime](https://sdk.lunarg.com/sdk/download/1.3.239.0/windows/VulkanRT-1.3.239.0-Installer.exe)。

</details>

---

## 源码运行与编译

### 环境要求
- Python `3.11+`
- 推荐使用虚拟环境（`venv` 或 `conda`）

### 本地运行
```bash
# 1. 克隆仓库
git clone https://github.com/tonquer/JMComic-qt.git
cd JMComic-qt

# 2. 安装 Python 依赖
pip install -r src/requirements.txt

# 3. 编译 Qt 资源文件（生成 src/images_rc.py）
python script/build_qrc.py

# 4. 启动客户端
python src/start.py
```

### 运行单元测试
```bash
python -m unittest discover -s tests -v
```
> 在无图形界面的 Linux 环境中运行测试时，可添加 `QT_QPA_PLATFORM=offscreen`。

### 常用开发脚本

| 脚本 | 用途 |
| :--- | :--- |
| `python script/build_qrc.py` | 将 `res/images.qrc` 编译为 `src/images_rc.py` |
| `python script/build_ui.py` | 将 `ui/*.ui` 编译为 `src/interface/*.py` |
| `python script/build_theme.py` | 重新生成浅色/深色主题 QSS 资源 |
| `python script/build_translate.py` | 提取并编译繁体中文与英文翻译文件（`.ts` → `.qm`）并重建 `images_rc.py` |

### 使用 GitHub Actions 自动打包
项目已配置完整的 [CI](.github/workflows/CI.yml) 与 [Release](.github/workflows/release.yml) 工作流，支持自动构建 Windows、macOS（Universal2）与 Linux（AppImage / deb）产物。Fork 仓库后可在 [GitHub Actions](https://github.com/tonquer/JMComic-qt/actions) 页面手动触发或推送 Tag 自动打包。

---

## 相关项目

[![picacg-qt](https://github-readme-stats-fast.vercel.app/api/pin/?username=tonquer&repo=picacg-qt)](https://github.com/tonquer/picacg-qt)
[![ehentai-qt](https://github-readme-stats-fast.vercel.app/api/pin/?username=tonquer&repo=ehentai-qt)](https://github.com/tonquer/ehentai-qt)

## 致谢

### 禁漫协议与参考
[![JMComic-Crawler-Python](https://github-readme-stats-fast.vercel.app/api/pin/?username=hect0x7&repo=JMComic-Crawler-Python)](https://github.com/hect0x7/JMComic-Crawler-Python)

### 超分辨率引擎与模型
[![sr-vulkan](https://github-readme-stats-fast.vercel.app/api/pin/?username=tonquer&repo=sr-vulkan)](https://github.com/moecodelab/sr-ncnn-vulkan)
[![sr-ncnn-vulkan-models](https://github-readme-stats-fast.vercel.app/api/pin/?username=moecodelab&repo=sr-ncnn-vulkan-models)](https://github.com/moecodelab/sr-ncnn-vulkan-models)

---

## 开源协议

本项目基于 [LGPL-3.0](./LICENSE) 协议开源。
