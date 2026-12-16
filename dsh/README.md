# 译页 | Zotero DSH Translate

这是译页的 DeepSeek Harness 桌面插件. 它把 DSH 中可用的模型提供给 Zotero 的翻译队列. PDF 解析, 排版和附件归档在本地完成. 需要 Windows x64, Zotero 10, 配套 XPI 和本地排版服务.

## 市场安装

如果已通过 [Windows 完整安装包](https://github.com/Recatcher27/zotero-dsh-translate/releases/latest) 部署双端, 无需再安装此包. 通过 DSH 市场安装本插件后, 请另装 Zotero 端的 .xpi, 然后退出两个客户端, 在 v1.3.2 或更新版 EXE 中选择 "仅安装本地排版服务". 按[项目首页的步骤](https://github.com/Recatcher27/zotero-dsh-translate#readme)选择模型并保存.

本插件只在本机监听 `127.0.0.1:19382`. 它使用 DSH 已注册的模型, 接受由 PDF2zh 整理好的翻译文本, 返回最终可见文字和可用的 Token 用量. 没有独立的账号, 密钥或模型清单. 翻译请求会发送给你选定的模型提供方, 具体计费, 数据处理与账号池行为由提供方和对应的 DSH 适配器决定.

## 从源码注册和移除本地开发版

请先确保 DSH 桌面版已经初始化并装有可用模型. 配套程序负责在 `%USERPROFILE%\.paper-translate-dsh\token.txt` 生成本机配对密钥. 请勿共享该文件.

在项目根目录打开 PowerShell 运行以下命令. 使用 Windows 自带 PowerShell 或 PowerShell 7 均可, 需要 Node.js 22 或更高版本.

```powershell
.\tools\dsh-install.ps1 -WhatIf
.\tools\dsh-install.ps1
```

安装程序将本目录链接到桌面插件目录, 增量更新依赖清单, 启用列表和已有的 pnpm 锁文件. 安装后应保留本目录原路径. 启动时 DSH 会加载此插件, 若 DSH 已在运行, 请先保存工作, 再从托盘完全退出并重新打开. 请回到 Zotero 的翻译设置中刷新模型列表并明确选定模型.

如需移除, 请在移动本目录前运行 `.\tools\dsh-install.ps1 -Uninstall` 并重启 DSH. 安装程序对变更的配置文件在桌面配置目录下 `.paper-translate-backups` 保留副本. 它不会删除文献, 账号或翻译历史.

## 翻译行为

- 每次提交前检查当前模型目录. 提供方或模型缺失时返回错误, 不自动改用其他模型.
- "最高"按所选模型公开的推理档位选择最高档. 没有可调推理档时使用该模型自身的默认设置. 手动指定不支持的档位会返回错误.
- 每批只提交一条用户消息, 不附带会话历史和工具. 端点不自行换号或重试. 若模型提供方自己的插件启用了账号池或内部重试, 请在该插件里核对配置.
- 模型返回的推理分片不传回排版端. 输出截断, 翻译为空, 模型异常都视为失败. 客户端断开或插件停用时中止在途请求.
- 此桥接端不记录论文正文, 令牌或模型原始错误详情. DSH 宿主和模型提供方仍可能按各自设置保留记录.

## 本机协议

三个端点均要求 `Authorization: Bearer <本机配对密钥>`. 翻译请求使用 `Content-Type: application/json`. 不接受来自网页的跨站请求.

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/health` | 检查插件是否在线, 返回 `ok`, `service` 和 `version` |
| GET | `/models` | 返回 `models`, 每项含 `provider`, `providerLabel`, `model`, `label`, `efforts` 及可选模型元数据 |
| POST | `/translate` | 发送 `provider`, `model`, `text`, 可选 `effort` 和 `maxTokens`, 返回 `text`, `usage` 和实际 `effort` |

`text` 应包含完整翻译指令和待译批次. `effort` 默认为 `highest`. 请求体限制 2 MiB, 翻译超时 15 分钟. 无法完成时返回非 200 状态, 简短中文 `error` 和稳定的 `code`.

## 离线验证

在本目录运行 `node --test test/bridge.test.mjs`. 设置环境变量 `DSH_RUNTIME` 指向已安装的 `resources\app\dsh` 目录后, 测试还会加载本机 Cordis 和 DSH 模型运行时, 使用模拟适配器验证模型选择, 报错, 用量与断开取消. 不请求真实模型.

