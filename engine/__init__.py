"""Offline PDF2zh Next / BabelDOC renderer for Zotero. AGPL-3.0.

Expose only the text callback to the translation service. The native engine owns
the layout, paragraph segmentation, formula positions, typesetting and writing.
"""
from __future__ import annotations

import gc
import os
import re
import shutil
import tempfile
import threading
from collections import Counter
from concurrent.futures import CancelledError
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path
from typing import Callable
from unittest.mock import patch

# Reference layout integration in PDF2zh 4.3.0 temporarily wraps library hooks.
# Keep one document per process. The supervisor uses a fresh process per job.
_job_lock = threading.Lock()
_FORMULA = re.compile(r"\{v\d+\}")
_ZH = re.compile(r"[\u3400-\u9fff]")
_LABELS = {
    "Parse PDF and Create Intermediate Representation": "提取 PDF 文字与图形",
    "DetectScannedFile": "检查文字层",
    "Parse Page Layout": "识别页面布局",
    "Parse Table": "识别表格",
    "Parse Paragraphs": "划分段落",
    "Parse Formulas and Styles": "保护公式与样式",
    "Translate Paragraphs": "翻译正文",
    "Typesetting": "排版中文译文",
    "Add Fonts": "嵌入中文字体",
    "Generate drawing instructions": "还原页面图形",
    "Subset font": "压缩字体",
    "Save PDF": "生成中文 PDF",
}


@lru_cache(maxsize=1)
def check_assets():
    """Refuse missing assets before BabelDOC can initiate a fallback download."""
    # The portable distribution has its own verified fonts and models.
    packed = Path(__file__).resolve().parents[1] / "layout-assets"
    if packed.is_dir():
        import babeldoc.const as constants
        constants.CACHE_FOLDER = packed
        constants.TIKTOKEN_CACHE_FOLDER = packed / "tiktoken"
        os.environ["TIKTOKEN_CACHE_DIR"] = str(constants.TIKTOKEN_CACHE_FOLDER)
    from babeldoc.assets.assets import generate_all_assets_file_list, verify_file, get_cache_file_path

    assets = generate_all_assets_file_list()
    for kind, files in assets.items():
        for f in files:
            path = get_cache_file_path(f["name"], kind)
            if not path.is_file() or not verify_file(path, f["sha3_256"]):
                raise RuntimeError(f"BabelDOC 离线资源缺失或已损坏，请修复资源后重试：{path}")
    return sum(len(items) for items in assets.values())


@lru_cache(maxsize=1)
def _prepare_translator_caches():
    """Keep the two unused library caches private to each rendering process.

    Both libraries open cache.v1.db in WAL mode during import even with
    ignore_cache=True. Initializing that file concurrently on a clean PC can
    fail before the first paragraph. Our own resumable per-job DB is separate.
    """
    from peewee import SqliteDatabase
    init = SqliteDatabase.init

    def private_cache(self, database, *args, **kwargs):
        if database and Path(database).name == "cache.v1.db":
            database = ":memory:"
        return init(self, database, *args, **kwargs)

    # Called under _job_lock, once per worker, before any renderer threads.
    with patch.object(SqliteDatabase, "init", private_cache):
        import babeldoc.translator.cache
        import pdf2zh_next.translator.cache


def _build_config(source, folder, relay, stack):
    from pdf2zh_next import high_level
    from pdf2zh_next.config.model import SettingsModel
    from pdf2zh_next.translator.base_translator import BaseTranslator
    from .vendor.reference_skip import install_reference_skip_policy
    from .vendor.table_native import install_native_table_policy

    class TextOnlyTranslator(BaseTranslator):
        name = "dsh-text"
        model = "selected-in-dsh"

        def __init__(self):
            # No SDK, provider token, persistent translation cache or extra calls.
            self.lang_in = "en"
            self.lang_out = "zh"
            self.translate_call_count = self.translate_cache_call_count = 0

        def translate(self, text, ignore_cache=False, rate_limit_params=None):
            return relay(text)

        def do_translate(self, text, rate_limit_params=None):
            return relay(text)

    adapter = TextOnlyTranslator()
    settings = SettingsModel(
        translate_engine_settings=None,
        report_interval=0.25,
        translation=dict(
            lang_in="en", lang_out="zh", output=str(folder),
            ignore_cache=True, no_auto_extract_glossary=True,
            qps=12, pool_max_workers=12, term_qps=12, min_text_length=3,
        ),
        pdf=dict(
            no_dual=True, no_mono=False, watermark_output_mode="no_watermark",
            disable_rich_text_translate=True, translate_table_text=False,
            no_remove_non_formula_lines=True,
        ),
    )
    stack.callback(install_reference_skip_policy())
    # In ambiguous layouts leave the source table untouched. Translate native
    # cells only when all words fit a single disjoint rectangle.
    stack.callback(install_native_table_policy("fixed"))
    # Substitution applies solely while constructing this document's config.
    # Both translator slots are supplied, even though glossary extraction is off.
    with patch.object(high_level, "get_translator", return_value=adapter), \
         patch.object(high_level, "get_term_translator", return_value=adapter):
        config = high_level.create_babeldoc_config(settings, source)
    if config.translator is not adapter or not config.no_dual or config.no_mono:
        raise RuntimeError("PDF2zh 配置不兼容，已停止生成")
    config.disable_same_text_fallback = True
    return config


def translate_pdf(
    src: Path,
    dest: Path,
    translate: Callable[[str], str],
    progress: Callable[[float, str], None],
    cancelled: Callable[[], bool],
) -> Path:
    """Render a Chinese-only copy. Only a fully validated result reaches dest.

    The caller's callback gets paragraphs concurrently. Formula markers such as
    {v0} must remain intact. Progress is expressed as a percentage in [0, 100].
    """
    src, dest = Path(src).resolve(), Path(dest).resolve()
    if not src.is_file() or src == dest or (dest.exists() and src.samefile(dest)):
        raise ValueError("输入文件不存在，或译文路径与原文相同")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if cancelled():
        raise CancelledError("用户已取消")
    with _job_lock, tempfile.TemporaryDirectory(
        dir=dest.parent, prefix=".pdf2zh-"
    ) as directory, ExitStack() as stack:
        # PyMuPDF references can form cycles during outline migration.
        # Release them before deleting the job folder on Windows.
        stack.callback(gc.collect)
        progress(0, "检查 PDF2zh 离线资源")
        check_assets()
        _prepare_translator_caches()
        import pymupdf
        from babeldoc.format.pdf import high_level
        from babeldoc.progress_monitor import ProgressMonitor

        folder = Path(directory)
        source = folder / "original.pdf"
        shutil.copyfile(src, source)
        with pymupdf.open(source) as original:
            if original.needs_pass or not original.is_pdf or not original.page_count:
                raise ValueError("PDF 受密码保护、格式错误或页数为空")
            n_pages = original.page_count

        abort = threading.Event()
        fault = []
        fault_lock = threading.Lock()
        translated = threading.Event()

        def relay(text):
            if abort.is_set() or cancelled():
                abort.set()
                raise CancelledError("翻译已停止")
            if not text or not text.strip():
                return text
            try:
                value = translate(text)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError("段落译文为空")
                if Counter(_FORMULA.findall(text)) != Counter(_FORMULA.findall(value)):
                    raise ValueError("译文中的公式占位符不完整")
                if _ZH.search(value):
                    translated.set()
                return value
            except Exception as error:
                # Native translation may catch or downgrade Python exceptions.
                # Preserve the first failure and never publish a partial document.
                with fault_lock:
                    if not fault:
                        fault.append(error)
                abort.set()
                raise

        current = 0.0

        def report(**evt):
            nonlocal current
            if cancelled():
                abort.set()
                return
            if "overall_progress" in evt:
                current = max(current, min(98.0, float(evt["overall_progress"])))
                progress(current, _LABELS.get(evt.get("stage"), "生成译文"))

        config = _build_config(source, folder, relay, stack)
        with ProgressMonitor(
            high_level.get_translation_stage(config), progress_change_callback=report,
            finish_callback=lambda **_: None, cancel_event=abort, report_interval=0.25,
        ) as monitor:
            try:
                result = high_level.do_translate(monitor, config)
            finally:
                if fault:
                    raise fault[0]
                if cancelled():
                    raise CancelledError("用户已取消")
        if not translated.is_set() or not result.mono_pdf_path:
            raise ValueError("未生成有效的中文译文，请检查 PDF 文字层和所选模型")
        product = Path(result.mono_pdf_path)
        from .portraits import reflow_portraits
        product = reflow_portraits(source, product, folder / "portrait-checked.pdf")
        progress(99, "核对译文页数和文字层")
        with pymupdf.open(product) as rendered:
            if rendered.page_count != n_pages:
                raise ValueError("译文与原文的页数不一致")
            if not any(_ZH.search(page.get_text()) for page in rendered):
                raise ValueError("译文缺少中文文字层，请检查排版结果")
        if cancelled():
            raise CancelledError("用户已取消")
        os.replace(product, dest)
        progress(100, "中文 PDF 已生成")
        return dest
