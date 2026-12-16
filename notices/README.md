# BabelDOC offline resources

This directory covers the 182 layout resources used by BabelDOC 0.7.1.
The resources are distributed without changes to the files listed in
[ASSETS.sha3-256](ASSETS.sha3-256). The paths in that list are relative to
the installed `layout-assets` directory. [SOURCES.txt](SOURCES.txt) records
the upstream sources of the license texts.

## Fonts

The 34 font files come from [BabelDOC-Assets](https://github.com/funstory-ai/BabelDOC-Assets).
See [Font-copyrights.txt](Font-copyrights.txt) for the copyright notices from
the distributed font files. Each family uses the SIL Open Font License 1.1.
Reserved names and the full license texts are included in the linked files.

| Family | Files | License and notices |
| --- | ---: | --- |
| [Go Noto Kurrent](https://github.com/satbyy/go-noto-universal) | 2 | [Go Noto font and build script terms](GoNoto-LICENSE.txt) |
| [Klee One](https://github.com/fontworks-fonts/Klee) | 1 | [Klee One](KleeOne-OFL.txt) |
| [LXGW WenKai GB 1.520](https://github.com/lxgw/LxgwWenKaiGB/tree/v1.520) | 1 | [LXGW GB](LXGW-WenKaiGB-OFL.txt) |
| [LXGW WenKai TC 1.520](https://github.com/lxgw/LxgwWenKaiTC/tree/v1.520) | 1 | [LXGW TC](LXGW-WenKaiTC-OFL.txt) |
| [NAVER Maru Buri](https://hangeul.naver.com/font) | 1 | [NAVER notices and Korean and English license](MaruBuri-OFL.txt) |
| [Noto Sans and Noto Serif](https://github.com/notofonts/latin-greek-cyrillic) | 8 | [Noto](Noto-OFL.txt) |
| [Source Han Sans and Source Han Serif TrueType](https://github.com/Pal3love/Source-Han-TrueType) | 20 | [Source Han TrueType](Source-Han-TrueType-OFL.txt) |

## Character maps

The 146 JSON files come from the [BabelDOC-Assets CMap directory](https://github.com/funstory-ai/BabelDOC-Assets/tree/1eeeec2a63b05fe6fe7a1f45f0955a8fa98793c4/cmap).
The underlying [Adobe CMap resources](https://github.com/adobe-type-tools/cmap-resources)
are covered by the [Adobe copyright, conditions and disclaimer](Adobe-CMaps.txt).
The collections represented in the JSON files are Adobe-Japan1-7 (59),
Adobe-CNS1-7 (36), Adobe-GB1-5 (26), Adobe-Korea1-2 (20), Adobe-KR-9 (3)
and Adobe-Identity-0 (2).

## Layout model

The publisher of [DocLayout-YOLO-DocStructBench-onnx](https://huggingface.co/wybxc/DocLayout-YOLO-DocStructBench-onnx)
identifies [juliozhao/DocLayout-YOLO-DocStructBench](https://huggingface.co/juliozhao/DocLayout-YOLO-DocStructBench)
as the source of this ONNX conversion. Both model cards list
[Apache License 2.0](Apache-2.0.txt). The included file is
`doclayout_yolo_docstructbench_imgsz1024.onnx`.

## Tokenizer

[OpenAI tiktoken](https://github.com/openai/tiktoken) is distributed under
the [MIT License](tiktoken-MIT.txt). Its [public registry](https://github.com/openai/tiktoken/blob/main/tiktoken_ext/openai_public.py)
specifies the [o200k_base encoding](https://openaipublic.blob.core.windows.net/encodings/o200k_base.tiktoken).
The encoding data in the package matches the SHA-256 value published by that registry,
`446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d`.
