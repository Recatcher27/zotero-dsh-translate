// The DSH plugin is a dependency-free ESM bundle. Registering a local link
// avoids re-resolving, downloading or executing any other desktop packages.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { randomUUID } from 'node:crypto'

const id = 'dsh-paper-translate'
const source = fs.realpathSync(fileURLToPath(new URL('../dsh/', import.meta.url)))
const spec = 'link:' + source.replaceAll('\\', '/')
const [action, profileArg, mode] = process.argv.slice(2)
const install = action === 'Install'

function check(ok, problem) {
  if (!ok) throw new Error(problem)
}
function same(a,b) {
  return path.resolve(a).toLowerCase() === path.resolve(b).toLowerCase()
}
function fileStat(file) {
  return fs.lstatSync(file, { throwIfNoEntry: false })
}
function read(file) {
  check(fileStat(file)?.isFile(), '需要普通文件 ' + file)
  return fs.readFileSync(file, 'utf8')
}
const parse = text => JSON.parse(text.replace(/^\uFEFF/, ''))
const eol = text => text.includes('\r\n') ? '\r\n' : '\n'

function matchesLink(value,profile) {
  return typeof value === 'string' && value.startsWith('link:') &&
    same(path.resolve(profile,value.slice(5)),source)
}

function manifestChange(text,profile) {
  const obj = parse(text)
  const list = obj.dsh?.profile?.bundles
  check(obj.name === 'dsh-profile-desktop' && Array.isArray(list), '这不是已初始化的 DSH 桌面配置。')
  if (!obj.dependencies && install) obj.dependencies = {}
  const deps = obj.dependencies ?? {}
  check(!Array.isArray(deps) && typeof deps === 'object', '插件依赖清单无效。')
  const existing = deps[id]
  check(existing === undefined || matchesLink(existing,profile), '发现相同名称的其他插件来源，已停止。')
  let changed = false
  if (install) {
    if (existing === undefined) { deps[id] = spec; changed = true }
    if (!list.includes(id)) { list.push(id); changed = true }
  } else {
    if (existing !== undefined) { delete deps[id]; changed = true }
    if (list.includes(id)) {
      obj.dsh.profile.bundles = list.filter(x => x !== id)
      changed = true
    }
  }
  if (!changed) return text
  const indent = text.match(/\r?\n([ \t]+)"/)?.[1]
  const json = JSON.stringify(obj, null, indent).replaceAll('\n', eol(text))
  return (text.startsWith('\uFEFF') ? '\uFEFF' : '') + json + (text.endsWith('\n') ? eol(text) : '')
}

// Accept pnpm v9 format only. Do not parse and re-serialize unrelated YAML.
function yamlLink(value) {
  // The '#...' in e.g. 'C:/Users/Anna #2/' must not start a YAML comment.
  return /\s#|:\s/.test(value) ? "'" + value.replaceAll("'","''") + "'" : value
}
function unquote(value) {
  if (/^'.*'$/.test(value)) return value.slice(1,-1).replaceAll("''","'")
  if (/^".*"$/.test(value)) return JSON.parse(value)
  return value
}

function lockChange(text, profile) {
  if (text.startsWith('\uFEFF')) return '\uFEFF' + lockChange(text.slice(1),profile)
  check(/^lockfileVersion: ['"]?9\.0['"]?\s*$/m.test(text), '无法安全增量更新此版本的 pnpm 锁文件。')
  const lines = text.split(eol(text))
  if (lines.includes('  excludeLinksFromLockfile: true')) return text
  const root = lines.findIndex((s,i) => /^  \.:(?: \{\})?$/.test(s) && lines.slice(0,i).includes('importers:'))
  check(root >= 0,'未找到 pnpm 根项目。')
  if (lines[root] === '  .: {}') {
    if (!install) return text
    lines[root] = '  .:'
  }
  let deps = root + 1
  while (deps < lines.length && (/^    /.test(lines[deps]) || lines[deps] === '') &&
         !lines[deps].startsWith('    dependencies:')) deps++
  if (lines[deps] === '    dependencies: {}') {
    if (!install) return text
    lines[deps] = '    dependencies:'
  }
  if (lines[deps] !== '    dependencies:') {
    if (!install) return text
    check(!lines.slice(root+1,deps+1).some(line=>/^    dependencies:/.test(line)), '不支持内联依赖表。')
    lines.splice(root+1,0,'    dependencies:')
    deps = root + 1
  }
  let end = deps + 1
  while (end < lines.length && /^      /.test(lines[end])) end++
  const key = '      ' + id + ':'
  const relative = path.relative(profile,source).replaceAll('\\','/')
  const version = 'link:' + relative
  const rows = [key, '        specifier: ' + yamlLink(spec), '        version: ' + yamlLink(version)]
  const indexes = []
  for (let i=deps+1;i<end;i++) {
    const m = /^      (\S+):/.exec(lines[i])
    if (m && unquote(m[1])===id) indexes.push(i)
  }
  check(indexes.length < 2, 'pnpm 锁文件中出现重复的同名依赖，已停止。')
  if (indexes.length) {
    const index = indexes[0]
    check(lines[index].endsWith(':') &&
      ['specifier','version'].every((field,i)=>{
        const prefix='        '+field+': '
        const row=lines[index+i+1] || ''
        return row.startsWith(prefix) && matchesLink(unquote(row.slice(prefix.length)),profile)
      }) && !/^        /.test(lines[index+3]??''),
      'pnpm 锁文件中存在其他来源的同名依赖，已停止。')
    if (!install) {
      lines.splice(index,3)
      if (end === deps+4) {
        lines.splice(deps,1)
        if (deps===root+1 && !/^    /.test(lines[deps]??'')) lines[root]='  .: {}'
      }
    }
  } else if (install) {
    check(!lines.slice(deps+1,end).some(l=>l.includes(id+':') || l.includes(id+"':") || l.includes(id+'":')),
      'pnpm 锁文件中存在未知格式的同名依赖。')
    lines.splice(end,0,...rows)
  }
  return lines.join(eol(text))
}

function atomic(file, before, after) {
  const temp = file + '.paper-' + randomUUID() + '.tmp'
  fs.writeFileSync(temp, after, {encoding:'utf8',flag:'wx'})
  try {
    check(read(file) === before, '配置在操作期间已变化，请重新运行。')
    fs.renameSync(temp,file)
  } finally {
    if (fileStat(temp)?.isFile()) fs.unlinkSync(temp)
  }
}

function main() {
  check(['Install','Uninstall'].includes(action) && ['apply','preview'].includes(mode) && profileArg, '请使用 dsh-install.ps1。')
  check(parse(read(path.join(source,'package.json'))).name === id, '安装包内容不正确。')
  for (const rel of ['index.js','bridge.js','cordis.patch.yml']) read(path.join(source,rel))
  const profile = fs.realpathSync(profileArg)
  const modules = path.join(profile,'node_modules')
  const moduleDir = fileStat(modules)
  check(!moduleDir || moduleDir.isDirectory(),'DSH 的插件目录类型异常。')
  const link = path.join(modules,id)
  const isOurLink = () => fileStat(link)?.isSymbolicLink() && same(fs.realpathSync(link), source)
  const linked = Boolean(fileStat(link))
  check(!linked || isOurLink(), '目标已存在且不指向本安装包，已停止。')
  const lock = path.join('node_modules','.pnpm','lock.yaml')
  const changes = []
  for (const rel of ['pnpm-lock.yaml',lock,'package.json']) {
    const file = path.join(profile,rel)
    if (rel !== 'package.json' && !fileStat(file)) continue
    if (rel === lock) check(fileStat(path.dirname(file))?.isDirectory(), '内部锁文件目录不是普通目录。')
    const before = read(file)
    const after = rel === 'package.json' ? manifestChange(before,profile) : lockChange(before,profile)
    if (before !== after) changes.push({file,before,after,rel})
  }
  const result = {action,profile,mode,changed:changes.map(c=>c.rel),linkChanged:linked!==install}
  if (mode === 'apply' && (changes.length || linked!==install)) {
    const backups = path.join(profile,'.paper-translate-backups')
    if (!fileStat(backups)) fs.mkdirSync(backups)
    check(fileStat(backups)?.isDirectory(),'DSH 配置备份目录类型异常。')
    const backup = path.join(backups,Date.now()+'-'+randomUUID().slice(0,6))
    fs.mkdirSync(backup)
    result.backup = backup
    for (const {rel,before} of changes) {
      const target = path.join(backup,rel)
      fs.mkdirSync(path.dirname(target),{recursive:true})
      fs.writeFileSync(target,before,{flag:'wx'})
    }
    const updated = []
    let created = false
    try {
      if (install && !linked) {
        if (!moduleDir) fs.mkdirSync(modules)
        fs.symlinkSync(source,link,'junction')
        created = true
        check(isOurLink(), '插件目录链接未通过检查。')
      }
      for (const c of changes) {
        atomic(c.file,c.before,c.after)
        updated.push(c)
      }
      if (!install && linked) {
        check(isOurLink(), '目标链接已经变化，停止卸载。')
        fs.unlinkSync(link)
      }
    } catch (err) {
      for (const c of updated.reverse()) {
        if (read(c.file) === c.after) atomic(c.file,c.after,c.before)
      }
      if (created && isOurLink()) fs.unlinkSync(link)
      throw new Error(err.message+' 原始配置备份位于 '+backup)
    }
  }
  console.log(JSON.stringify(result))
}
try { main() } catch (err) { console.error(err.message); process.exitCode = 1 }
