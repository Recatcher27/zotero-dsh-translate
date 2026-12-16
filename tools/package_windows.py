"""Build the Windows release using only project sources and verified offline resources."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'tmp/deploy-build'
PYTHON = ROOT / 'tmp/deploy-runtime/python'
NODE = ROOT / 'tmp/deploy-dsh/node'
ASSETS = BUILD / 'assets.zip'
RUNTIME = BUILD / 'runtime.zip'
VERSION = json.loads((ROOT / 'zotero/manifest.json').read_text('utf8'))['version']
OUT = ROOT / 'output' / ('双端部署-' + VERSION)
EXE = OUT / f'Zotero-DSH-Translate-{VERSION}-Windows-x64.exe'
SOURCES = '''LICENSE service.py backend/*.py engine/__init__.py engine/portraits.py
engine/requirements.lock engine/vendor/*.py engine/vendor/LICENSE
dsh/LICENSE dsh/mark.svg dsh/locale/*.json dsh/index.js dsh/bridge.js dsh/cordis.patch.yml dsh/package.json dsh/README.md
dsh/test/bridge.test.mjs tools/deploy_zotero.py tools/deploy_dsh.py tools/dsh-profile.mjs
tests/parallel_smoke.py docs/panel.png notices/* THIRD_PARTY.md README.md BUILD.md'''.split()
ZOTERO = 'bootstrap.js manifest.json mark.svg panel.css panel.xhtml preferences.xhtml ui.js zotero.js'.split()


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def assets():
    from babeldoc.assets.assets import generate_all_assets_file_list, get_cache_file_path, verify_file
    from fontTools.ttLib import TTFont
    licenses = {}
    inventory = generate_all_assets_file_list()
    with ZipFile(ASSETS.with_suffix('.tmp'), 'w', ZIP_DEFLATED, compresslevel=4) as z:
        for kind, files in inventory.items():
            print('Validating', kind, len(files), flush=True)
            for f in files:
                name = f['name']
                path = get_cache_file_path(name, kind)
                if Path(name).name != name or not verify_file(path, f['sha3_256']):
                    raise ValueError('Invalid BabelDOC asset ' + name)
                z.write(path, 'layout-assets/' + kind + '/' + name)
                if kind == 'fonts':
                    with TTFont(path, lazy=True, fontNumber=0) as font:
                        names = font['name']
                        label = '\n'.join(filter(None, (names.getDebugName(i) for i in (0, 13, 14))))
                        licenses.setdefault(label, []).append(name)
        z.writestr('layout-assets/NOTICE.txt', 'BabelDOC offline assets\nhttps://github.com/funstory-ai/BabelDOC\n\n' +
                   '\n\n'.join('\n'.join(names) + '\n' + label for label, names in licenses.items()))
    ASSETS.with_suffix('.tmp').replace(ASSETS)


def runtime():
    if not ASSETS.exists():
        assets()
    for f in (PYTHON/'python.exe', PYTHON/'pythonw.exe', NODE/'node.exe', NODE/'LICENSE'):
        if not f.is_file():
            raise RuntimeError('Missing staged runtime ' + str(f))
    work = RUNTIME.with_suffix('.tmp')
    shutil.copyfile(ASSETS, work)
    with ZipFile(work, 'a', ZIP_DEFLATED, compresslevel=4) as z:
        for directory in (NODE, PYTHON):
            print('Archiving', directory.name, flush=True)
            for p in sorted(directory.rglob('*')):
                if p.is_symlink() or p.is_junction():
                    raise ValueError('Unexpected linked dependency: ' + str(p))
                if directory == PYTHON and p.parent == directory and p.name.lower() in {'msvcp140.dll','msvcp140_1.dll','vcomp140.dll'}:
                    continue
                if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc':
                    rel = p.relative_to(directory.parent).as_posix()
                    if p.name.lower() in {'token.txt','local-path.json','direct_url.json','.env','pyvenv.cfg'}:
                        raise ValueError('Unexpected local configuration: ' + rel)
                    z.write(p, rel)
        print(len(z.filelist), 'runtime files', sum(f.file_size for f in z.filelist), 'bytes')
    work.replace(RUNTIME)


def icon():
    import pymupdf
    from PIL import Image
    with pymupdf.open(ROOT/'zotero/mark.svg') as doc:
        im = doc[0].get_pixmap(matrix=pymupdf.Matrix(6, 6), alpha=True)
        Image.open(io.BytesIO(im.tobytes('png'))).save(BUILD/'app.ico', sizes=[(n,n) for n in (16,24,32,48,64,128,256)])


def market_packages(xpi):
    """Package exactly the client files, without workstation-specific paths."""
    package = json.loads((ROOT/'dsh/package.json').read_text('utf8'))
    assert package['version'] == VERSION and not package.get('private')
    assert Path(package['dsh']['bundle']['patch']).as_posix() in package['files']
    tgz = OUT / f'{package["name"]}-{VERSION}.tgz'
    with tarfile.open(tgz, 'w:gz') as archive:
        for filename in ['package.json', *package['files']]:
            src = ROOT/'dsh'/filename
            assert src.resolve().is_relative_to((ROOT/'dsh').resolve()) and src.is_file()
            assert filename != 'local-path.json'
            record = tarfile.TarInfo('package/' + filename)
            record.size = src.stat().st_size
            with src.open('rb') as stream:
                archive.addfile(record, stream)
    standalone = OUT/f'Zotero-DSH-Translate-{VERSION}.xpi'
    shutil.copyfile(xpi, standalone)
    spec = json.loads((ROOT/'zotero/manifest.json').read_text('utf8'))['applications']['zotero']
    update = {
        'version': VERSION,
        'update_link': f'https://github.com/Recatcher27/zotero-dsh-translate/releases/download/v{VERSION}/{standalone.name}',
        'update_hash': 'sha256:' + digest(standalone),
        'applications': {'zotero': {k:spec[k] for k in ('strict_min_version','strict_max_version')}},
    }
    updates = OUT/'updates.json'
    updates.write_text(json.dumps({'addons':{spec['id']:{'updates':[update]}}},indent=2)+'\n', 'utf8')
    return standalone, tgz, updates


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    icon()
    xpi = ROOT / 'output/PaperTranslateDSH.xpi'
    with ZipFile(xpi, 'w', ZIP_DEFLATED) as z:
        for filename in ZOTERO:
            z.write(ROOT / 'zotero' / filename, filename)
        z.write(ROOT / 'LICENSE', 'LICENSE')
    with ZipFile(xpi) as z:
        assert z.testzip() is None
        assert json.loads(z.read('manifest.json'))['applications']['zotero']['id'] == 'paper-dsh@local.zotero'
    payload = BUILD/'payload.zip'
    shutil.copyfile(RUNTIME, payload)
    guide = OUT / '安装说明.txt'
    guide.write_text((ROOT/'tools/安装说明.txt').read_text('utf8'), encoding='utf-8-sig')
    with ZipFile(payload, 'a', ZIP_DEFLATED) as z:
        for spec in SOURCES:
            paths = sorted(ROOT.glob(spec))
            if not paths:
                raise ValueError(spec)
            for p in paths:
                z.write(p, p.relative_to(ROOT).as_posix())
        z.writestr('tools/__init__.py', '')
        z.write(ROOT/'tools/deploy.py', 'setup.py')
        z.write(xpi, xpi.name)
        z.write(guide, guide.name)
        z.writestr('release.json', json.dumps({'version':VERSION, 'xpi':digest(xpi)}))
        names = z.namelist()
        assert len(names) == len(set(n.casefold() for n in names))
        print('Payload', len(names), 'files,', sum(f.file_size for f in z.filelist), 'bytes', flush=True)
    # The complete text sources of the application and installer are available inside the EXE.
    with ZipFile(payload, 'a', ZIP_DEFLATED) as z:
        for spec in ('tools/Setup.cs', 'tools/Setup.manifest', 'tools/package_windows.py',
                     'tools/portable_runtime.py', 'tools/安装说明.txt', 'tools/deploy.py'):
            z.write(ROOT/spec, spec)
        for name in ZOTERO:
            z.write(ROOT/'zotero'/name, 'zotero/' + name)
    check = BUILD/'payload.sha256'
    check.write_text(digest(payload), 'ascii')
    compiler = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    subprocess.run([str(compiler), '/nologo', '/target:winexe', '/platform:x64', '/optimize+', '/codepage:65001',
                    '/r:System.IO.Compression.dll', '/r:System.Windows.Forms.dll', '/r:System.Drawing.dll',
                    '/win32manifest:' + str(ROOT/'tools/Setup.manifest'), '/win32icon:' + str(BUILD/'app.ico'),
                    '/resource:' + str(payload) + ',paperdata', '/resource:' + str(check) + ',paperhash',
                    '/out:' + str(EXE), str(ROOT/'tools/Setup.cs')], cwd=ROOT, check=True)
    checksum = digest(EXE)
    packages = market_packages(xpi)
    (OUT/'SHA256.txt').write_text(checksum + '  ' + EXE.name + '\n' +
        ''.join(digest(p) + '  ' + p.name + '\n' for p in packages), 'ascii')
    print(EXE, EXE.stat().st_size, checksum)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('step', nargs='?', default='all', choices=['all','assets','runtime','build'])
    step = parser.parse_args().step
    BUILD.mkdir(parents=True, exist_ok=True)
    if step in ('all','assets'):
        assets()
    if step in ('all','runtime'):
        if step == 'all':
            from portable_runtime import stage_python
            from deploy_dsh import stage_node
            if not (PYTHON/'python.exe').exists():
                stage_python(PYTHON)
            if not (NODE/'node.exe').exists():
                stage_node(NODE)
        runtime()
    if step in ('all','build'):
        build()
