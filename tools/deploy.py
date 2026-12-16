"""Current-user deployment. Run from the launcher's verified extraction only."""
from __future__ import annotations

import argparse
import contextlib
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import uuid

from tools import deploy_zotero as zotero
from tools import deploy_dsh as dsh

ROOT = Path(__file__).resolve().parent
OWNER = 'paper-dsh@local.zotero'
MARKER = 'installation.json'
SERVICE_ONLY = 'service-only'


def say(message):
    print(message, flush=True)


def check(cond, message):
    if not cond:
        raise RuntimeError(message)


def regular(p):
    check(not p.is_symlink() and not p.is_junction(), f'安装路径中存在重定向，已停止操作。{p}')
    return p


def read_json(p):
    return json.loads(regular(p).read_text('utf-8-sig'))


def write_new(p, data):
    with p.open('x', encoding='utf8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def require_closed():
    import psutil
    names = {'zotero.exe', 'deepseek harness.exe', 'deepseekharness.exe', 'dsh.exe'}
    running = {p.info['name'] for p in psutil.process_iter(['name'])
               if (p.info['name'] or '').lower() in names}
    check(not running, '请先完全退出以下程序，检查系统托盘后再重试。' + '、'.join(sorted(running)))
    for port in (19381, 19382):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                sock.bind(('127.0.0.1', port))
            except OSError as exc:
                raise RuntimeError(f'本机端口 {port} 正在使用。请退出 DSH 和 Zotero。'
                                   '翻译服务空闲约 10 分钟后会退出，届时可重试。') from exc


@contextlib.contextmanager
def single_instance(base):
    import msvcrt
    base.mkdir(exist_ok=True)
    with regular(base/'.installer.lock').open('a+b') as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError('已有安装程序在运行，请等待它结束。') from exc
        yield


def profile_paths(z, d, previous, base):
    zp = zotero.resolve_profile(z or previous.get('zotero')).resolve()
    dp = Path(d or previous.get('dsh') or dsh.default_profile()).expanduser().resolve()
    check((dp/'package.json').is_file(), f'未找到 DSH 桌面配置。请启动一次 DSH 并完全退出，再重试。{dp}')
    for key, path in (('zotero', zp), ('dsh', dp)):
        check(not path.is_relative_to(base) and not base.is_relative_to(path),
              '安装文件夹不能和客户端配置文件夹重叠。')
        if previous:
            check(path == Path(previous[key]), '检测到不同的配置文件夹。请先卸载旧版本，再切换配置。')
    say(f'Zotero 配置  {zp}\nDSH 配置  {dp}')
    return zp, dp


def validate_release():
    meta = read_json(ROOT/'release.json')
    check(hashlib.sha256((ROOT/'PaperTranslateDSH.xpi').read_bytes()).hexdigest() == meta['xpi'],
          'Zotero 插件校验失败。')
    check((ROOT/'layout-assets').is_dir() and (ROOT/'python/pythonw.exe').is_file(),
          '缺少离线资源或运行环境，请重新获取安装包。')
    from engine import check_assets
    count = check_assets()
    try:
        import pymupdf, onnxruntime, psutil  # noqa: F401
    except (ImportError, OSError) as exc:
        raise RuntimeError('无法载入排版组件. 请检查 Microsoft Visual C++ x64 运行库, 然后重试. ' + str(exc)) from exc
    # Importing PDF2zh initializes its user database. Leave that to the renderer.
    check(importlib.util.find_spec('pdf2zh_next') is not None, '安装包缺少 PDF2zh。')
    say(f'通过校验  v{meta["version"]} · {count} 个本地排版资源')
    return meta


def discard(base, path):
    """Only discard our private staging/retired directories, never a profile or data folder."""
    regular(path)
    check(path.resolve().parent == base and path.name.startswith(('.new-', '.old-')),
          '安装临时目录不正确，已保留原目录。')
    try:
        shutil.rmtree(path)
    except OSError:
        say(f'部分旧程序文件仍在使用，已保留在 {path}')


def previous_install(app):
    if not app.exists():
        return {}
    check((app/MARKER).is_file(), '安装位置已有其他文件，未覆盖。' + str(app))
    info = read_json(app/MARKER)
    # Full releases through 1.3.1 did not include a mode field.
    mode = info.get('mode', 'full')
    if mode == SERVICE_ONLY:
        valid = info.get('version') and not any(k in info for k in ('xpi', 'zotero', 'dsh'))
    else:
        valid = mode == 'full' and all(info.get(k) for k in ('xpi', 'zotero', 'dsh'))
    check(info.get('owner') == OWNER and valid,
          '无法确认已有安装的来源，未更改任何文件。')
    return info


def stage_files(stage, *, service_only=False):
    """Publish only after every copy completed, keeping ACLs local to the destination."""
    stage.mkdir()
    files = []
    for folder, dirs, names in os.walk(ROOT, onerror=raise_walk_error):
        folder = Path(folder)
        target = stage/folder.relative_to(ROOT)
        if service_only and folder == ROOT:
            # The marketplaces own both clients. Do not stage their plugins
            # or the Node runtime used exclusively to register the DSH bundle.
            dirs[:] = [name for name in dirs if name not in ('node', 'dsh', 'zotero')]
            names = [name for name in names if name != 'PaperTranslateDSH.xpi']
        for name in dirs:
            regular(folder/name)
            (target/name).mkdir()
        files.extend((folder/name, target/name) for name in names)
    def copy(pair):
        source, destination = pair
        shutil.copyfile(regular(source), destination)
    with ThreadPoolExecutor(max_workers=6) as workers:
        for i, _ in enumerate(workers.map(copy, files), start=1):
            if i % 2500 == 0:
                say(f'正在复制本地组件…  {i} / {len(files)}')


def raise_walk_error(exc):
    raise exc


def apply_install(base, app, previous, zp, dp, test, *, service_only=False):
    meta = validate_release()
    token = regular(base/'token.txt')
    if token.exists():
        check(token.is_file() and len(token.read_text('utf-8-sig').strip()) >= 24, '已有配对文件无效，未覆盖。')
    old = base/('.old-' + uuid.uuid4().hex)
    stage = base/('.new-' + uuid.uuid4().hex)
    swapped = saved = paired = False
    xpi = None
    try:
        say('正在安装本地排版服务和运行环境，请稍候…')
        stage_files(stage, service_only=service_only)
        if service_only:
            marker = dict(owner=OWNER, version=meta['version'], mode=SERVICE_ONLY)
        else:
            write_new(stage/'dsh/local-path.json', str(base))
            marker = dict(meta, owner=OWNER, mode='full', zotero=str(zp), dsh=str(dp))
        write_new(stage/MARKER, marker)
        if not test:
            require_closed()
        if previous:
            app.rename(old)
            saved = True
        stage.rename(app)
        swapped = True
        if not service_only:
            dsh.install_dsh(app, dp, preview=True)
        if not token.exists():
            with token.open('x', encoding='ascii') as f:
                paired = True
                f.write(secrets.token_hex(32))
        if not service_only:
            say('正在配置 Zotero 插件…')
            xpi = zotero.install(zp, app/'PaperTranslateDSH.xpi', regular(base/'backups'))
            check(xpi['sha256'] == meta['xpi'], 'Zotero 插件版本校验失败。')
            say('正在注册 DeepSeek Harness 插件…')
            dsh.install_dsh(app, dp)
    except Exception:
        say('安装未完成，正在恢复之前的文件…')
        try:
            if xpi:
                zotero.rollback(xpi)
        finally:
            if paired:
                token.unlink(missing_ok=True)
            if swapped:
                regular(app).rename(stage)
            if saved:
                old.rename(app)
        raise
    finally:
        if stage.exists():
            discard(base, stage)
    if saved:
        discard(base, old)
    if service_only:
        say('本地排版服务安装完成. 请在 Zotero 和 DSH 中分别安装并启用译页插件.')
    else:
        say('双端安装完成。请先启动 DSH，再打开 Zotero 的「工具 → PDF 全文翻译（DSH）」，刷新模型并保存设置。')


def apply_uninstall(base, app, previous, zp, dp):
    old = base/('.old-' + uuid.uuid4().hex)
    if previous.get('mode') == SERVICE_ONLY:
        app.rename(old)
        discard(base, old)
        say('本地排版服务已卸载. 保留双端插件, 配对文件和任务数据.')
        return
    say('正在核对已有插件和配对目录…')
    dsh.uninstall_dsh(app, dp, preview=True)
    xpi = zotero.uninstall(zp, regular(base/'backups'), expected_sha256=previous['xpi'])
    try:
        dsh.uninstall_dsh(app, dp)
    except Exception:
        zotero.rollback(xpi)
        raise
    try:
        app.rename(old)
    except Exception:
        try:
            dsh.install_dsh(app, dp)
        finally:
            zotero.rollback(xpi)
        raise
    discard(base, old)
    say('双端插件及排版程序已卸载。保留 Zotero 文库、附件、设置、任务记录、配对文件和备份。')


def deploy(action, z=None, d=None, *, sandbox=None, service_only=False):
    home = Path.home().resolve()
    base = regular(home/'.paper-translate-dsh')
    app = regular(base/'app')
    if sandbox:
        check(home == sandbox.resolve() and ROOT != app, '测试目录隔离失败。')
    else:
        require_closed()
    check(not ROOT.is_relative_to(base) and not base.is_relative_to(ROOT), '请运行独立安装包。')
    check(not (base/'start.vbs').exists(), '已检测到开发版部署，未覆盖。请在目标电脑运行本安装包。')
    with single_instance(base):
        previous = previous_install(app)
        if action == 'uninstall':
            check(previous, '未检测到此安装包部署的版本。')
        if previous:
            installed_service = previous.get('mode') == SERVICE_ONLY
            check(not service_only or installed_service,
                  '已安装双端版. 如需改用仅本地服务模式, 请先卸载双端版.')
            # Updates and removals retain the original ownership boundary.
            service_only = installed_service
        if service_only:
            say('安装模式  仅本地服务')
            zp = dp = None
        else:
            zp, dp = profile_paths(z, d, previous, base)
            if sandbox:
                check(zp.is_relative_to(home) and dp.is_relative_to(home), '测试配置不在隔离目录内。')
        if action == 'install':
            apply_install(base, app, previous, zp, dp, sandbox is not None, service_only=service_only)
        else:
            apply_uninstall(base, app, previous, zp, dp)


def self_test():
    # Never probe live profiles, start desktop clients or call a real model.
    with tempfile.TemporaryDirectory(prefix='PT-test-') as temp:
        home = Path(temp).resolve()/'测试 用户'
        config = home/'AppData/Roaming/Zotero/Zotero'
        zp = config/'Profiles/test.default'
        zp.mkdir(parents=True)
        (config/'profiles.ini').write_text('[Profile0]\nName=default\nIsRelative=1\nPath=Profiles/test.default\nDefault=1\n', 'utf8')
        (zp/'prefs.js').write_text('// test', 'utf8')
        dp = home/'.dsh/profiles/desktop'
        (dp/'node_modules').mkdir(parents=True)
        manifest = dict(name='dsh-profile-desktop', dsh=dict(profile=dict(bundles=[])), dependencies={})
        write_new(dp/'package.json', manifest)
        os.environ.update(USERPROFILE=str(home), HOME=str(home), APPDATA=str(config.parent.parent),
                          LOCALAPPDATA=str(home/'AppData/Local'), DSH_HOME=str(home/'.dsh'),
                          PATH=os.environ['SystemRoot'] + r'\System32', TEMP=str(home), TMP=str(home))
        for key in ('DSH_RUNTIME','NODE_OPTIONS','NODE_PATH','PYTHONPATH','PYTHONHOME','TIKTOKEN_CACHE_DIR'):
            os.environ.pop(key, None)
        base = home/'.paper-translate-dsh'
        app = base/'app'
        link = dp/'node_modules/dsh-paper-translate'
        xpi = zp/'extensions'/zotero.XPI_NAME
        deploy('install', sandbox=home)
        assert xpi.read_bytes() == (ROOT/'PaperTranslateDSH.xpi').read_bytes()
        assert link.is_junction() and link.resolve() == app/'dsh'
        assert read_json(app/'dsh/local-path.json') == str(base)
        assert 'dsh-paper-translate' in read_json(dp/'package.json')['dsh']['profile']['bundles']
        token = (base/'token.txt').read_bytes()
        assert len(token) == 64
        (base/'jobs').mkdir()
        (base/'jobs/test.txt').write_text('preserve')
        say('Checking update and pairing persistence')
        deploy('install', str(zp), str(dp), sandbox=home)
        assert (base/'token.txt').read_bytes() == token and link.resolve() == app/'dsh'
        for cmd in ([app/'node/node.exe', '--test', app/'dsh/test/bridge.test.mjs'],
                    [app/'python/python.exe', '-E','-s','-B','-u','-X','utf8',app/'tests/parallel_smoke.py']):
            subprocess.run(cmd, check=True, cwd=home, timeout=210)
        assert not (app/'layout-assets/cache.v1.db').exists()
        assert not (home/'.cache/pdf2zh_next/cache.v1.db').exists()
        deploy('uninstall', sandbox=home)
        assert not app.exists() and not xpi.exists() and not os.path.lexists(link)
        assert read_json(dp/'package.json') == manifest and (zp/'prefs.js').read_text() == '// test'
        assert (base/'jobs/test.txt').read_text() == 'preserve'
        say('PASS Windows install, update, offline PDF translation, DSH pairing and uninstall')
        say('Checking separate service with marketplace-managed plugins')
        xpi.write_bytes((ROOT/'PaperTranslateDSH.xpi').read_bytes())
        link.mkdir()
        (link/'package.json').write_bytes((ROOT/'dsh/package.json').read_bytes())
        deploy('install', sandbox=home, service_only=True)
        assert (app/'service.py').is_file() and (app/'python/pythonw.exe').is_file()
        assert not (app/'node').exists() and not (app/'dsh').exists() and not (app/'PaperTranslateDSH.xpi').exists()
        assert (base/'token.txt').read_bytes() == token
        deploy('uninstall', sandbox=home)
        assert xpi.read_bytes() == (ROOT/'PaperTranslateDSH.xpi').read_bytes()
        assert (link/'package.json').read_bytes() == (ROOT/'dsh/package.json').read_bytes()
        assert read_json(dp/'package.json') == manifest and not app.exists()
        say('PASS service-only installation and removal preserved both marketplace plugins')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('install','uninstall','self-test'))
    parser.add_argument('--zotero')
    parser.add_argument('--dsh')
    parser.add_argument('--service-only', action='store_true',
                        help='Install the local service without managing client plugins')
    args = parser.parse_args()
    if args.action == 'self-test':
        self_test()
    else:
        try:
            deploy(args.action, args.zotero, args.dsh, service_only=args.service_only)
        except Exception as error:
            say('操作未完成。' + str(error))
            sys.exit(1)
