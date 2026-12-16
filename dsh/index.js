import { join } from 'node:path'
import { readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { startBridge } from './bridge.js'

export const name = 'dsh-paper-translate'
export const inject = ['llm']

export function apply(ctx) {
  let folder = join(homedir(), '.paper-translate-dsh')
  try { folder = JSON.parse(readFileSync(new URL('./local-path.json', import.meta.url), 'utf8')) } catch {}
  const tokenPath = join(folder, 'token.txt')
  ctx.effect(() => {
    const bridge = startBridge(ctx.llm, { tokenPath })
    bridge.ready.catch(error => {
      ctx.logger.warn(error.code === 'EADDRINUSE'
        ? '论文翻译无法启动。请检查是否已运行另一个 DSH 实例或本机端口 19382 已被占用。'
        : '论文翻译无法启动本机连接。')
    })
    return () => bridge.close()
  })
}



