# 从源码构建 zotero-dsh-translate 1.3.2

适用于 Windows 10/11 x64. 在干净的仓库根目录打开 PowerShell 7.4 或更新版本, 按顺序在同一个窗口执行. 首次准备依赖和资源需要联网. 构建及默认测试无需登录 DSH, 也不调用付费模型.

## 1. 准备工具和依赖

- 安装完整的 CPython 3.12 x64, 包含 Python 启动器, 标准库, DLLs 和 pythonw.exe. 构建程序会从基础解释器复制这些文件.
- 构建机和目标电脑都需要 [Microsoft Visual C++ v14 x64 运行库](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170). 可用 [微软官方安装程序](https://aka.ms/vc14/vc_redist.x64.exe). 发布版不会从构建机的 System32 复制 DLL.
- 安装程序使用 .NET Framework 的 64 位 C# 编译器. 下面的命令会先检查编译器路径和 Python 版本.

~~~powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
Get-Item -LiteralPath $csc
py -3.12 -c "import sys, struct
assert sys.version_info[:2] == (3, 12) and struct.calcsize('P') == 8"
py -3.12 -m venv .venv
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
& $python -m pip install -r .\engine\requirements.lock
& $python -m pip check
~~~

如需指定另一套完整的 CPython 3.12 x64, 将环境变量 PAPER_DSH_BUILD_PYTHON 指向包含 python.exe 和 Lib 的基础目录. 项目依赖仍从 .venv 读取.

## 2. 准备 BabelDOC 离线资源

项目锁定 PDF2zh Next 2.10.2 和 BabelDOC 0.7.1. 下面的 --warmup 会从上游补齐当前用户 %USERPROFILE%\.cache\babeldoc 下的字体, 版面模型, 分词表和字符映射.

~~~powershell
& .\.venv\Scripts\babeldoc.exe --warmup
& $python -B -X utf8 -c "from engine import check_assets
n = check_assets()
print(n)
assert n == 182"
~~~

check_assets() 按 BabelDOC 的资源清单逐个核对 SHA3-256. 预期共 182 项, 包括 34 个字体, 1 个 ONNX 模型, 1 个分词表和 146 个字符映射文件. 如校验失败, 先检查报错文件和下载网络, 补齐后重新校验.

若需在另一台机器上复用资源, 可在联网机器上生成 [BabelDOC 离线资源包](https://github.com/funstory-ai/BabelDOC). 这一步可选.

~~~powershell
& .\.venv\Scripts\babeldoc.exe --generate-offline-assets .\tmp\babeldoc-assets
~~~

将生成的 offline_assets_*.zip 保留原文件名, 复制到另一台构建机的 tmp\babeldoc-assets 目录. 在该机器上用以下命令替代 --warmup, 然后执行上面的 check_assets() 校验. 两端使用相同的 BabelDOC 版本.

~~~powershell
& .\.venv\Scripts\babeldoc.exe --restore-offline-assets .\tmp\babeldoc-assets
~~~

## 3. 下载并校验 Node.js

安装包固定使用 [Node.js 24.18.0 Windows x64](https://nodejs.org/en/blog/release/v24.18.0) 和[该版本的 LICENSE](https://raw.githubusercontent.com/nodejs/node/v24.18.0/LICENSE). 两个文件的 SHA-256 与 tools/deploy_dsh.py 一致. 使用原始字节下载 LICENSE, 编辑器转换换行可能导致校验失败.

~~~powershell
$nodeDir = New-Item -ItemType Directory -Force -Path .\tmp\build-node
$env:PAPER_DSH_NODE_DIR = $nodeDir.FullName
$node = Join-Path $nodeDir.FullName 'node.exe'
$license = Join-Path $nodeDir.FullName 'LICENSE'
Invoke-WebRequest 'https://nodejs.org/dist/v24.18.0/win-x64/node.exe' -OutFile $node
Invoke-WebRequest 'https://raw.githubusercontent.com/nodejs/node/v24.18.0/LICENSE' -OutFile $license
if ((Get-FileHash -LiteralPath $node -Algorithm SHA256).Hash -ne '9a4eb5f1c29c6a2e93852ead46b999e284a6a5ca8bab4d4e241d587d025a52de') {
    throw 'node.exe SHA-256 mismatch'
}
if ((Get-FileHash -LiteralPath $license -Algorithm SHA256).Hash -ne '148eacf7863ef4329224a29398623077200a27194aa075569faf4a0a85566ca5') {
    throw 'LICENSE SHA-256 mismatch'
}
~~~

## 4. 生成安装包

~~~powershell
& $python -B -X utf8 .\tools\package_windows.py all
~~~

完整构建会准备 Python 和 Node.js 运行环境, 校验并打包排版资源, 生成 XPI, 最后编译 Windows 安装程序. 请保留仓库中的 LICENSE, engine/vendor/LICENSE, notices 目录和 [第三方组件说明](THIRD_PARTY.md). 只改应用源码时可以用 build 替换 all, 复用已有的 tmp\deploy-build\runtime.zip. 更换依赖或运行环境后, 请在全新的源码目录完整构建, 避免复用旧文件.

安装包, 两端独立插件, 更新清单, 安装说明及 SHA256.txt 位于 output\双端部署-1.3.2. output\PaperTranslateDSH.xpi 仅含 Zotero 端插件.

## 5. 测试

先完成构建, 再运行以下测试, 以覆盖 Windows 安装和独立 Python 环境. 并行排版测试使用两份合成 PDF 和模拟模型, 会在本机启动临时回环服务.

~~~powershell
& $python -B -X utf8 -m unittest discover -s tests -p 'test_*.py'
& $node --test tests/zotero.test.cjs dsh/test/bridge.test.mjs
& $python -B -X utf8 .\tests\parallel_smoke.py
~~~

DSH 宿主兼容性测试默认跳过. 如已安装 DeepSeek Harness, 可把 DSH_RUNTIME 环境变量设为桌面版安装目录下的 resources\app\dsh 完整路径, 再运行 Node 测试.

可选的 UI 测试需要 Microsoft Edge 和 npm. 上面单独下载的 node.exe 不含 npm. 在安装了 npm 的环境中执行以下命令.

~~~powershell
npm.cmd install --no-save --package-lock=false playwright
& $node --test tests/ui.test.cjs
~~~

如需验证真实 Zotero 界面, 安装 Zotero 10 和 ReportLab, 参见 [测试宿主说明](testhost/README.md). 默认扩展测试使用独立配置和临时文库.

~~~powershell
& $python -m pip install reportlab
& $python -B -X utf8 .\testhost\test_host.py --extended --addon .\output\PaperTranslateDSH.xpi
~~~

## 6. 校验并自测安装包

下面的命令会比对安装包摘要, 然后在隔离目录中测试首次安装, 更新, 模拟翻译和卸载. 日志文件必须是新路径. 请等进程退出并检查退出码.

~~~powershell
$out = (Resolve-Path '.\output\双端部署-1.3.2').Path
$exe = Join-Path $out 'Zotero-DSH-Translate-1.3.2-Windows-x64.exe'
$expected = ((Get-Content -LiteralPath (Join-Path $out 'SHA256.txt') -Raw) -split '\s+')[0]
if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ne $expected) {
    throw 'Installer SHA-256 mismatch'
}
$log = Join-Path $out ("self-test-" + [guid]::NewGuid() + ".log")
$process = Start-Process -FilePath $exe -ArgumentList @('--self-test', '--log', ('"' + $log + '"')) -WindowStyle Hidden -PassThru -Wait
Get-Content -LiteralPath $log -Encoding utf8 -Tail 15
if ($process.ExitCode -ne 0) {
    throw "Self-test failed. Exit code $($process.ExitCode)"
}
~~~

发布前请排除测试日志, 临时目录, 配对文件和本机配置. 发布同目录的 EXE, XPI, DSH tgz, updates.json, SHA256.txt 和安装说明. 保持 XPI 的文件名与 updates.json 一致. DSH 索引 dsh-index.json 的来源必须固定到已经包含该版本 dsh 目录的完整 Git 提交.
