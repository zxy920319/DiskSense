# 第三方组件

源码包通过声明文件安装依赖，不含依赖二进制、机器配置或用户数据。发布自己构建的可执行文件时请保留对应依赖的版权和许可文本，核实最终构建中包含的原生组件，并提供可重建和替换依赖的源码及说明。

- Python 与 Tkinter 使用本机 Python 发行版；参见 Python 发行版中的 LICENSE.txt 和 Tcl/Tk 授权文本。
- [PyInstaller](https://github.com/pyinstaller/pyinstaller) 用于打包，参见其分发许可及 bootloader 例外。
- [pystray](https://github.com/moses-palmer/pystray) 0.19.5 使用 LGPL v3 或更高版本。保留 COPYING 和 COPYING.LGPL。可在项目虚拟环境替换该库后用 build.ps1 重新构建。
- [Pillow](https://github.com/python-pillow/Pillow)、[psutil](https://github.com/giampaolo/psutil)、[six](https://github.com/benjaminp/six) 和 [pnpm](https://github.com/pnpm/pnpm) 的版本见 requirements.txt 与 package-lock.json。分别参见各发行包的 LICENSE 文本。
- Git、Node.js、uv、Docker Desktop、Ollama 和显卡驱动是可选的本机外部工具，源码包不包含这些程序。
- [PyYAML](https://github.com/yaml/pyyaml) 6.0.4 使用 MIT 许可证，用于只读解析 YAML 配置。
- [pywin32](https://github.com/mhammond/pywin32) 312 用于 Windows 进程管理与可选配对加密。许可文本见发行包。Codex CLI 由用户自行安装。
