# Third-party software and resources

The application source is distributed under the [GNU Affero General Public License v3](LICENSE). Individual components retain their own licenses. This project is independent of Zotero and DeepSeek Harness.

## Adapted source

The reference and table policies in [engine/vendor](engine/vendor) come from the [zotero-pdf2zh v4.3.0 server utilities](https://github.com/guaguastandup/zotero-pdf2zh/tree/44d81457e3e8f41e044d8675942525cdfaeb7c74/server/utils). Imports have been made package-relative. The table runtime retains the protected_run helper. The PDF attachment checks in [zotero/zotero.js](zotero/zotero.js) adapt the upstream attachment utilities for this queue and its Chinese-only output. See the [upstream license](engine/vendor/LICENSE).

## Windows distribution

- [PDF2zh Next 2.10.2](https://pypi.org/project/pdf2zh-next/2.10.2/) and [BabelDOC 0.7.1](https://pypi.org/project/BabelDOC/0.7.1/) provide PDF parsing and typesetting. [PyMuPDF](https://pypi.org/project/PyMuPDF/) handles PDF inspection and output checks.
- [CPython 3.12](https://www.python.org/downloads/) is bundled with its license in python/LICENSE.txt. The Python distribution metadata and package license files are under python/Lib/site-packages. See [engine/requirements.lock](engine/requirements.lock) for the build environment and [tools/portable_runtime.py](tools/portable_runtime.py) for the distribution selection.
- [Node.js 24.18.0](https://nodejs.org/dist/v24.18.0/) is used to register the local DSH plugin. Its license and bundled notices are in node/LICENSE.
- [Layout assets](notices/README.md) include fonts, Adobe character maps, the DocLayout-YOLO ONNX model, and tokenizer data. See [notices](notices) for their terms, sources and checksums.
- The system Visual C++ x64 runtime is a separate prerequisite. The public build does not copy files out of Windows System32.

The source for this application and its installer is available in the [tagged repository](https://github.com/Recatcher27/zotero-dsh-translate/tree/v1.3.1). For build and test instructions see [BUILD.md](BUILD.md).
