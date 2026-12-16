"""Zotero integration fixture. Always start a fresh profile and local library."""

import argparse
import http.server
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ZOTERO = Path(r"C:\Program Files\Zotero\zotero.exe")
RUNS = ROOT / "runs"
ID = "test-paper-host@localhost"
CAPTURE = b"\nZotero.testBatches=[];PaperUI.notify=jobs=>Zotero.testBatches.push(jobs.map(j=>j.id));\n"


def write(f, s):
    f.write_text(s, encoding="utf-8")


def make_xpi(profile, addon, config):
    base = profile / "extensions"
    base.mkdir(exist_ok=True)
    manifest = {
        "manifest_version": 2,
        "name": "PaperDSH integration test",
        "version": "1.0.0",
        "applications": {
            "zotero": {
                "id": ID,
                "update_url": "https://example.invalid/test-extension/updates.json",
                "strict_min_version": "10.0",
                "strict_max_version": "10.999.999",
            }
        },
    }
    with zipfile.ZipFile(base / f"{ID}.xpi", "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest))
        z.writestr(
            "bootstrap.js",
            "var fixture="
            + json.dumps(config)
            + ";\n"
            + (ROOT / "driver.js").read_text(encoding="utf-8"),
        )
    if addon:
        target = base / "paper-dsh@local.zotero.xpi"
        if addon.is_dir():
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
                for p in addon.rglob("*"):
                    if config["extended"] and p.name == "ui.js":
                        z.writestr(
                            "ui.js",
                            p.read_bytes() + CAPTURE,
                        )
                        continue
                    if p.is_file() and p.suffix in (
                        ".js",
                        ".xhtml",
                        ".css",
                        ".svg",
                        ".png",
                        ".json",
                        ".ftl",
                        ".dtd",
                        ".properties",
                    ):
                        z.write(p, p.relative_to(addon))
        elif config["extended"]:
            # Instrument only the disposable test copy, keeping the release XPI intact.
            with zipfile.ZipFile(addon) as pkg, zipfile.ZipFile(target, "w") as z:
                for member in pkg.infolist():
                    content = pkg.read(member)
                    if member.filename == "ui.js":
                        content += CAPTURE
                    z.writestr(member, content)
        else:
            shutil.copyfile(addon, target)


def launch(args, root, cfg):
    profile = root / "profile"
    data = root / "data"
    profile.mkdir()
    data.mkdir()
    cfg.update(profile=str(profile), data=str(data), root=str(root), smoke=args.smoke)
    prefs = {
        "extensions.autoDisableScopes": 14,
        "extensions.startupScanScopes": 1,
        "extensions.zotero.useDataDir": True,
        "extensions.zotero.dataDir": str(data),
        "extensions.zotero.firstRun2": False,
        "extensions.zotero.firstRunGuidance": False,
        "extensions.zotero.httpServer.enabled": False,
        "extensions.zotero.sync.autoSync": False,
        "extensions.zotero.automaticScraperUpdates": False,
        "extensions.zotero.automaticSnapshots": False,
        "extensions.zotero.autoRecognizeFiles": False,
        "extensions.zoteroWinWordIntegration.skipInstallation": True,
        "extensions.zoteroOpenOfficeIntegration.skipInstallation": True,
        "extensions.update.enabled": False,
        "extensions.logging.enabled": True,
        "network.proxy.type": 1,
        "network.proxy.http": "127.0.0.1",
        "network.proxy.http_port": 9,
        "network.proxy.ssl": "127.0.0.1",
        "network.proxy.ssl_port": 9,
        "network.proxy.no_proxies_on": "127.0.0.1,localhost",
        "app.update.auto": False,
    }
    if cfg.get("port"):
        prefs["extensions.zotero.paperDsh.testPort"] = cfg["port"]
        prefs["extensions.zotero.paperDsh.testHome"] = str(root / "home")
    write(
        profile / "user.js",
        "".join(
            "user_pref(" + json.dumps(k) + ", " + json.dumps(v) + ");\n"
            for k, v in prefs.items()
        ),
    )
    make_xpi(profile, None if args.smoke else args.addon, cfg)
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    env = dict(os.environ, MOZ_NO_REMOTE="1")
    for key in ["APPDATA", "LOCALAPPDATA", "USERPROFILE"]:
        folder = root / "environment" / key
        folder.mkdir(parents=True)
        if not args.live or key != "USERPROFILE":
            env[key] = str(folder)
    assert (
        profile.is_relative_to(RUNS)
        and data.is_relative_to(RUNS)
        and not any(data.iterdir())
    )
    cmd = [
        str(ZOTERO),
        "-wait-for-browser",
        "-no-remote",
        "-new-instance",
        "-profile",
        str(profile),
        "-datadir",
        str(data),
        "-ZoteroDebugText",
        "-ZoteroSkipBundledFiles",
    ]
    if args.live:
        cmd.remove("-ZoteroDebugText")
    with open(root / "debug.log", "wb") as log:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=root,
            startupinfo=startup,
        )
        print("Isolated directory:", root, "PID:", proc.pid, flush=True)
        start = time.monotonic()
        last = ""
        while time.monotonic() - start < args.timeout:
            time.sleep(0.5)
            path = root / "state.json"
            if not path.is_file():
                continue
            try:
                current = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            if current["phase"] != last:
                print(current["phase"], flush=True)
                last = current["phase"]
            if last in ["error", "ok"]:
                try:
                    proc.wait(12)
                except subprocess.TimeoutExpired:
                    pass
                break
        if proc.poll() is None:
            print("Isolated process timeout; terminating only test child", proc.pid)
            proc.terminate()
            proc.wait(10)
    state = root / "state.json"
    if state.is_file():
        return json.loads(state.read_text(encoding="utf-8"))
    raise RuntimeError("Test extension did not start in isolated profile")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--addon", type=Path, default=ROOT.parent / "zotero")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument(
        "--extended",
        action="store_true",
        help="Exercise parallel jobs, UI, history cleanup, and delayed metadata recognition with the stub.",
    )
    ap.add_argument("--timeout", type=int, default=80)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--notify-demo", action="store_true")
    ap.add_argument("--model")
    ap.add_argument("--provider")
    ap.add_argument("--pdf", type=Path)
    ap.add_argument(
        "--title", default="Microstructure and mechanical properties of alloys"
    )
    ap.add_argument("--zh-title", default="合金的显微组织与力学性能")
    args = ap.parse_args()
    if args.extended and (args.live or args.smoke):
        ap.error("Extended suite requires mock mode")
    if args.live and not (
        args.model and args.provider and args.pdf and args.pdf.is_file()
    ):
        ap.error("Live mode requires --pdf --provider --model")
    root = RUNS / (time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3))
    root.mkdir(parents=True)
    cfg = {"timeout": args.timeout, "extended": args.extended, "notifyDemo": args.notify_demo and not args.live}
    if not args.smoke:
        prepare(root, cfg, args)
    result = launch(args, root, cfg)
    if result.get("phase") == "ok" and not args.smoke:
        result["preservedOriginal"] = any(
            Path(attachment["path"]).read_bytes()
            == (root / "test-original.pdf").read_bytes()
            for attachment in result["attachments"]
            if attachment["id"] == result["id"]
        )
        if not result["preservedOriginal"]:
            raise ValueError("Original PDF changed")
        if not args.live:
            posts = [
                r
                for r in json.loads((root / "hits.json").read_text("utf8"))
                if r == ["POST", "/jobs"]
            ]
            if len(posts) != len(cfg["papers"]) + int(args.extended):
                raise AssertionError("Unexpected submission count")
            if args.extended:
                verify_parallel(root, cfg, result)
    write(root / "state.json", json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result.get("phase") != "ok")


def verify_parallel(root, cfg, result):
    # Distinct source/translated bytes catch swaps even if the attachment names look right.
    report = result["parallel"]
    records = report["records"]
    stats = json.loads((root / "parallel.json").read_text("utf8"))
    if stats["peak"] != 2 or stats["completed"] != [1, 2, 0, 3]:
        raise AssertionError(f"Expected two active jobs and B, C, A, then late metadata, got {stats}")
    if len(records) != 3 or len({r["parent"] for r in records}) != 3:
        raise AssertionError("Unexpected number of distinct parents")
    late = result["metadata"]
    if late["parent"] in {r["parent"] for r in records}:
        raise AssertionError("Standalone PDF was archived under a previous paper")
    for rec, paper in zip([*records, late], [*cfg["papers"], cfg["metadata"]], strict=True):
        for name in ("source", "translated"):
            actual = Path(rec[name]).resolve()
            if not actual.is_relative_to(root / "data"):
                raise AssertionError("Attachment outside the test library")
            if actual.read_bytes() != Path(paper[name]).read_bytes():
                raise AssertionError(f"{name} content mismatch under {paper['title']}")
    report.update(peak=stats["peak"], completed=stats["completed"][:3], attachmentsVerified=True)
    late.update(attachmentsVerified=True, submissions=1)


def stub(root, cfg):
    key = secrets.token_hex(32)
    home = root / "home"
    home.mkdir()
    write(home / "token.txt", key)
    jobs = {}
    hits = []
    papers = [*cfg["papers"], cfg["metadata"]] if cfg["extended"] else cfg["papers"]
    indices = {paper["title"]: i for i, paper in enumerate(papers)}
    stats = {"peak": 0, "completed": []}

    class Stub(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def send(self, payload, status=200):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.headers.get("Authorization") != "Bearer " + key:
                return self.send({"error": "token mismatch"}, 401)
            path = self.path.split("?")[0]
            req = json.loads(
                self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}"
            )
            hits.append([self.command, path])
            write(root / "hits.json", json.dumps(hits))
            if path == "/models":
                return self.send(
                    {
                        "models": [
                            {
                                "provider": "test",
                                "model": "mock",
                                "label": "Fixture",
                                "efforts": ["low", "max"],
                            },
                            {
                                "provider": "test2",
                                "model": "mock2",
                                "label": "Secondary",
                                "efforts": [],
                            },
                        ]
                    }
                )
            if path == "/health":
                return self.send({"ok": True})
            if path == "/concurrency":
                limit = req.get("concurrency")
                if type(limit) is not int or limit not in range(1, 6):
                    return self.send({"error": "bad concurrency"}, 400)
                return self.send({"concurrency": limit})
            if path == "/jobs":
                if not (
                    Path(req["source"]).resolve().is_relative_to(root / "data")
                    and req["provider"] == "test"
                    and req["model"] == "mock"
                    and req["effort"] == "highest"
                    and req["title"] in indices
                ):
                    return self.send({"error": "bad test request"}, 400)
                if not re.fullmatch("[A-Za-z0-9_-]{1,100}", req["id"]):
                    return self.send({"error": "bad id"}, 400)
                idx = indices[req["title"]]
                paper = papers[idx]
                active = sum(j["status"] == "running" for j in jobs.values())
                if cfg["extended"] and (
                    req.get("concurrency") != 2 or active >= 2 or idx != len(jobs)
                ):
                    return self.send({"error": "incorrect limit or dispatch order"}, 400)
                if req.get("zhTitle") != paper["zhTitle"] or (
                    Path(req["source"]).read_bytes() != Path(paper["source"]).read_bytes()
                ):
                    return self.send({"error": "wrong title or source"}, 400)
                out = home / "jobs" / req["id"] / "result.pdf"
                out.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(paper["translated"], out)
                jobs[req["id"]] = {
                    **req,
                    "output": str(out),
                    "status": "running",
                    "progress": 56,
                    "stage": "文字翻译",
                }
                stats["peak"] = max(stats["peak"], active + 1)
                write(
                    root / "jobs.json", json.dumps(jobs, indent=2, ensure_ascii=False)
                )
                return self.send(jobs[req["id"]])
            if path.startswith("/jobs/"):
                job = jobs.get(path.split("/")[2])
                if job:
                    idx = indices[job["title"]]
                    # A cannot finish until the driver observes both B and C archived.
                    # A serial dispatcher or a queue polling only A cannot pass this gate.
                    held = cfg["extended"] and idx == 0 and not (root / "release-first").exists()
                    if self.command == "GET" and job["status"] == "running" and not held:
                        job.update(status="done", progress=100, stage="已完成")
                        stats["completed"].append(idx)
                        write(root / "parallel.json", json.dumps(stats))
                        write(root / "jobs.json", json.dumps(jobs, indent=2, ensure_ascii=False))
                    return self.send(job)
            return self.send({"error": "not found"}, 404)

        do_POST = do_GET

    srv = http.server.HTTPServer(("127.0.0.1", 0), Stub)
    assert srv.server_port not in (19381, 19382)
    cfg.update(port=srv.server_port)
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def prepare(root, cfg, args):
    source = root / "test-original.pdf"
    if not args.live:
        from reportlab.pdfbase import pdfmetrics
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont
        from reportlab.pdfgen import canvas

        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        def pdf(f, title, body, font):
            c = canvas.Canvas(str(f))
            c.setFont(font, 15)
            c.drawString(42, 710, title)
            c.setFont(font, 12)
            c.drawString(42, 640, body)
            c.save()
        articles = [
            (args.title, args.zh_title,
             "Annealing of alloys improved the yield strength from 350 MPa to 580 MPa.",
             "合金退火后屈服强度从 350 MPa 提升至 580 MPa。"),
            ("The effect of cooling rate on grain size", "冷却速率对晶粒尺寸的影响",
             "The grain size of the material decreased after rapid cooling.",
             "快速冷却后，材料的晶粒尺寸减小。"),
            ("The thermal conductivity of copper films", "铜薄膜的热导率",
             "We measured the thermal conductivity of two thin copper films.",
             "我们测量了两种铜薄膜的热导率。"),
            ("Friction of coatings after heat treatment", "热处理后涂层的摩擦性能",
             "A longer heat treatment reduced the friction coefficient of the coating.",
             "延长热处理时间降低了涂层的摩擦系数。"),
        ]
        cfg["papers"] = []
        for idx, (title, zh, body, translation) in enumerate(articles if args.extended else articles[:1]):
            original = root / (f"test-original-{idx}.pdf" if idx else source.name)
            translated = root / (f"test-translated-{idx}.pdf" if idx else "test-translated.pdf")
            pdf(original, title, body, "Times-Roman")
            pdf(translated, zh, translation, "STSong-Light")
            cfg["papers"].append(dict(title=title, zhTitle=zh, source=str(original), translated=str(translated)))
        if args.extended:
            cfg["metadata"] = cfg["papers"].pop()
        stub(root, cfg)
    else:
        if not args.pdf.is_file() or args.pdf.suffix.lower() != ".pdf":
            raise ValueError("Supply a synthetic PDF")
        shutil.copyfile(args.pdf, source)
    cfg.update(
        provider=args.provider if args.live else "test",
        model=args.model if args.live else "mock",
        source=str(source),
        title=args.title,
        zhTitle=args.zh_title,
        live=args.live,
    )


if __name__ == "__main__":
    sys.exit(main())

