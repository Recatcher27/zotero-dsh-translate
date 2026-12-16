<p align="center"><img src="zotero/mark.svg" width="72" height="72" alt=""></p>
<h1 align="center">译页 | Zotero DSH Translate</h1>
<p align="center">在 Zotero 里读英文原文和中文译本. DeepSeek Harness 负责翻译文字, PDF2zh 在本机排版.</p>
<p align="center">
  <a href="https://github.com/Recatcher27/zotero-dsh-translate/releases/latest"><b>下载 Windows x64 安装包</b></a> &nbsp; / &nbsp;
  <a href="tools/安装说明.txt">安装说明</a> &nbsp; / &nbsp;
  <a href="BUILD.md">从源码构建</a>
</p>

把一篇英文 PDF 导入 Zotero 后, 译页会等待元数据识别完成. 你选定的 DSH 模型翻译正文, 本地服务处理版面和公式, 最后把中文 PDF 放回同一条目. 原文与译本可分别打开, 不生成双语对照版.

![译页翻译面板, 使用模拟任务展示并行进度和归档操作](docs/panel.png)

*图中是测试数据. 可选模型和推理档位取决于本机 DSH 配置.*

## 三步完成首次翻译

1. 在 Windows 10/11 x64 上安装并分别打开一次 [Zotero 10](https://www.zotero.org/download/) 和 DeepSeek Harness 桌面版. 确认 DSH 里至少有一个可用模型, 然后完全退出两个程序, 包括系统托盘中的 DSH.
2. 从 [Releases](https://github.com/Recatcher27/zotero-dsh-translate/releases) 下载名称以 Windows-x64.exe 结尾的文件, 用日常使用 Zotero 的 Windows 账号运行, 点击 "安装 / 更新". 安装包内含双端插件, 本地服务, Python, Node.js, 字体和版面模型. 系统盘建议保留 4 GB 可用空间.
3. 先启动 DSH, 再打开 Zotero. 进入 "工具 > PDF 全文翻译 (DSH)", 刷新模型, 选择提供方和模型并保存. 右键一篇已有英文文献, 选择 "PDF 全文翻译 (DSH) > 翻译所选文献".

看不到菜单时, 在安装程序中点击 "定位 XPI", 把选中的文件拖入 Zotero 的 "工具 > 插件" 窗口并确认启用. 如果提示缺失运行库, 先安装[微软官方 Visual C++ x64 运行库](https://aka.ms/vc14/vc_redist.x64.exe).

## 通过插件市场安装

已用完整 EXE 安装的用户, 继续用 EXE 更新即可. 想让两个客户端各自管理插件时, 可从 v1.3.2 起按下表安装. 三部分缺一不可.

| 组件 | 安装方法 |
| --- | --- |
| Zotero 10 | 在插件市场搜索 "译页". 如暂未收录, 从 [Releases](https://github.com/Recatcher27/zotero-dsh-translate/releases/latest) 下载 .xpi, 拖入 "工具 > 插件". |
| DeepSeek Harness 桌面版 | 在 "插件 > 实验性插件" 启用自定义插件索引, 然后在 "发现 > 添加索引源" 粘贴下面的地址. 核对仓库和 dsh 子目录, 安装并启用译页. |
| 本地排版服务 | 完全退出两个客户端, 在 Windows 安装包中勾选 "仅安装本地排版服务" 再安装. 此模式保留两个市场管理的插件. |

~~~text
https://raw.githubusercontent.com/Recatcher27/zotero-dsh-translate/main/dsh-index.json
~~~

首次启动时请先打开 DSH. 在 Zotero 刷新模型, 保存设置, 再选择一份英文 PDF 测试. 如果打算从完整安装切换为市场管理, 请先用原安装器卸载旧版, 再按上表操作. 更新会沿用已有的安装模式.

## 翻译和归档

| 需要做什么 | 怎么设置 |
| --- | --- |
| 自动处理新文献 | 勾选 "自动翻译新增英文 PDF" 并保存. 首次安装默认关闭, 不扫描历史文库. |
| 给一篇文章换模型 | 在条目右键菜单选择 "指定模型翻译". 临时选择只对本次任务生效. |
| 同时处理多篇 | 默认 2 篇, 可选 1 到 5 篇. 内存不足时排队, 遇到模型限流时降低请求速度. |
| 跟踪进度 | 可暂停, 重试和定位条目. 可开启整批完成通知, 按状态清理历史记录. |
| 保留原文 | 父条目保留原有标题. 受管附件按英文标题和中文标题分别命名. 清理任务历史不会删除文库里的 PDF. |

译页会尽量保留图表, 公式, 作者姓名和参考文献原文. 复杂跨栏, 扫描页和特殊字体仍可能影响结果. 纯扫描件需先进行 OCR. 建议对照英文原文复核公式, 数值和单位.

## 数据和费用

- PDF 解析和排版在本机完成. 译页通过 DSH 将待译文本发送给所选模型. 模型可能需要联网并消耗额度, 请先确认文献可交给该提供方处理.
- 插件从 DSH 读取可用模型. 账号和模型密钥仍由 DSH 管理. 默认选择模型支持的最高推理档位, 也可自己调整.
- 两个组件仅监听本机回环地址, 使用端口 19381 和 19382. 每台电脑单独配对. 请勿分享用户目录下的 .paper-translate-dsh 文件夹, 其中包含配对密钥和任务数据.

## 更新和卸载

先完成任务, 退出 Zotero 和 DSH. 再次运行安装包可以更新或卸载. 卸载保留文库, PDF, 用户设置, 配对文件和任务记录. 端口仍被占用时, 请等待空闲排版服务退出, 通常约 10 分钟.

安装程序未进行代码签名. 可用随版本发布的 SHA256.txt 核对下载文件. 遇到问题可[提交反馈](https://github.com/Recatcher27/zotero-dsh-translate/issues), 请先隐去个人路径, 文献内容, 账号和密钥.

## 开发和许可

详见 [构建及测试](BUILD.md), [DSH 接口](dsh/README.md) 和 [第三方组件](THIRD_PARTY.md). 项目使用 [GNU AGPL v3](LICENSE). 感谢 [zotero-pdf2zh](https://github.com/guaguastandup/zotero-pdf2zh), [PDF2zh Next](https://github.com/PDFMathTranslate-next/PDFMathTranslate-next) 和 [BabelDOC](https://github.com/funstory-ai/BabelDOC).

这是独立社区项目. Zotero 和 DeepSeek Harness 客户端需单独安装.
