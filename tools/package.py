"""Rebuild distributable files without local secrets or user data."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import json
base=Path(__file__).resolve().parents[1]
out=base/'output'
out.mkdir(exist_ok=True)
xpi=out/'PaperTranslateDSH.xpi'
with ZipFile(xpi,'w',ZIP_DEFLATED) as z:
    for p in (base/'zotero').iterdir():
        if p.is_file() and p.suffix in {'.js','.json','.xhtml','.css','.svg','.png','.ftl'}:
            z.write(p,p.name)
    z.write(base/'LICENSE','LICENSE')
with ZipFile(xpi) as z:
    assert z.testzip() is None and json.loads(z.read('manifest.json'))['applications']['zotero']['id']=='paper-dsh@local.zotero'
with ZipFile(out/'PaperTranslateDSH-source.zip','w',ZIP_DEFLATED) as z:
    for spec in ('LICENSE','*.md','service.py','backend/*.py','zotero/*.*','engine/*.py','engine/*.lock',
                'engine/vendor/*.py','engine/vendor/LICENSE','dsh/*.js','dsh/locale/*.json','dsh/mark.svg','dsh/LICENSE','dsh/package.json','dsh/*.md','dsh/*.yml','dsh/test/*.mjs',
                'notices/*','docs/panel.png','tools/Setup.cs','tools/Setup.manifest','tools/安装说明.txt','tools/*.py','tools/*.ps1','tools/*.mjs','tests/*.py','tests/*.cjs','testhost/*.py','testhost/*.js','testhost/README.md','output/PaperTranslateDSH.xpi'):
        for p in base.glob(spec):
            if p.is_file(): z.write(p,p.relative_to(base))
print(xpi.name,xpi.stat().st_size)
