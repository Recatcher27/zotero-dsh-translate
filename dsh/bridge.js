import { createServer } from 'node:http'
import { readFile } from 'node:fs/promises'
import { timingSafeEqual } from 'node:crypto'
import { addAbortListener } from 'node:events'

const HOST = '127.0.0.1'
const MAX_BYTES = 2 * 1024 * 1024
const MODELS_TIMEOUT = 25000
const TRANSLATE_TIMEOUT = 15 * 60000
class BridgeError extends Error {
  constructor(status, code, message) {
    super(message)
    this.status = status
    this.code = code
  }
}

// Provider errors may contain private endpoint details, source text or credentials.
// Only forward explicitly known error codes and fixed user-facing messages.
function failure(code) {
  switch (code) {
    case 'MISSING_CREDENTIAL': case 'INVALID_CREDENTIAL': case 'ACCOUNT_SIGN_IN_REQUIRED': case 'AUTH':
      return new BridgeError(409, code, '当前提供方需要登录或重新授权，请在 DSH 中检查。')
    case 'RATE_LIMIT':
      return new BridgeError(429, code, '当前模型被限流，请稍后继续。')
    case 'QUOTA': case 'ACCOUNT_QUOTA':
      return new BridgeError(402, code, '当前提供方额度不足。')
    case 'CONTEXT_WINDOW_EXCEEDED': case 'LENGTH':
      return new BridgeError(422, code, '当前批次超出模型长度限制，请减小批次后重试。')
    case 'NO_ADAPTER': case 'UNKNOWN_MODEL': case 'INVALID_CONFIG':
      return new BridgeError(409, code, '所选模型不可用，请刷新 DSH 模型列表后重新选择。')
    case 'UNSUPPORTED_REASONING_EFFORT':
      return new BridgeError(409, code, '此模型不支持所选推理强度，请刷新模型列表。')
    case 'ABORTED':
      return new BridgeError(503, code, '翻译被中止。')
    default:
      return new BridgeError(502, 'MODEL_ERROR', '模型未正常完成翻译，请检查 DSH 中的模型和连接。')
  }
}

function effortIds(info) {
  // DSH's provider contract advertises reasoning levels in increasing order.
  const values = (info.reasoning?.efforts ?? []).map(e => e.id)
  const ranks = ['off', 'minimal', 'low', 'medium', 'high', 'xhigh', 'max']
  if (values.every(id => ranks.includes(id))) values.sort((a, b) => ranks.indexOf(a) - ranks.indexOf(b))
  return values
}

function controls(info, effort) {
  const list = effortIds(info)
  const value = effort === 'highest' ? list.at(-1) : effort
  if (value == null) return {}
  if (!list.includes(value)) throw failure('UNSUPPORTED_REASONING_EFFORT')
  return { reasoningEffort: value }
}

// Bound a slow or unavailable provider so the other catalogs stay usable.
function within(operation, signal) {
  signal.throwIfAborted()
  return new Promise((resolve, reject) => {
    const listener = addAbortListener(signal, () => reject(signal.reason))
    Promise.resolve().then(operation).then(resolve, reject).finally(() => listener[Symbol.dispose]())
  })
}

async function readModels(llm, signal) {
  const warnings = []
  const groups = await Promise.all(llm.listProviders().map(async ({ id: provider, name }) => {
    const timeout = AbortSignal.any([signal, AbortSignal.timeout(12000)])
    try {
      const models = await within(() => llm.listModels(provider), timeout)
      const entries = []
      let next = 0
      // Avoid a burst of credential checks for providers with large catalogs.
      const worker = async () => {
        while (next < models.length && !timeout.aborted) {
          const i = next++
          const item = models[i]
          if (item.inputModalities && !item.inputModalities.includes('text')) continue
          try {
            const info = await within(() => llm.resolveModelInfo(provider, item.id, timeout), timeout)
            entries[i] = {
              provider, providerLabel: name || provider, model: item.id, label: item.name,
              efforts: effortIds(info), contextWindow: info.context?.contextWindow,
              maxTokens: info.defaultMaxTokens
            }
          } catch { /* An unresolved entry must not be silently used. */ }
        }
      }
      await Promise.all(Array.from({ length: Math.min(3, models.length) }, worker))
      const usable = entries.filter(Boolean)
      if (usable.length !== models.length) warnings.push(provider + ' 的部分模型不支持文本或暂不可用。')
      return usable
    } catch {
      warnings.push(provider + ' 暂时无法读取模型目录。')
      return []
    }
  }))
  signal.throwIfAborted()
  return { models: groups.flat(), warnings }
}

const isString = value => typeof value === 'string' && value.trim().length > 0
async function translate(llm, request, signal) {
  const { provider, model, text, effort = 'highest', maxTokens } = request ?? {}
  if (![provider, model, effort, text].every(isString) ||
      (maxTokens !== undefined && (!Number.isSafeInteger(maxTokens) || maxTokens < 1))) {
    throw new BridgeError(400, 'BAD_INPUT', '需要有效的提供方、模型、推理档位和翻译文本。')
  }
  // DSH can dispatch even an unlisted model. Check current membership first.
  if (!llm.listProviders().some(p => p.id === provider)) throw failure('NO_ADAPTER')
  const models = await llm.listModels(provider)
  signal.throwIfAborted()
  const entry = models.find(m => m.id === model)
  if (!entry || (entry.inputModalities && !entry.inputModalities.includes('text'))) throw failure('UNKNOWN_MODEL')

  // Bind the option resolution and the stream to one adapter generation. No
  // session, agent loop, saved conversation, tools, retry or fallback providers.
  const base = { provider, model, ...(maxTokens !== undefined && { maxTokens }) }
  const prepared = await llm.prepareCall(base, signal,
    (defaults, info) => ({ ...defaults, ...controls(info, effort) }))
  const options = {
    ...prepared.config,
    messages: [{ role: 'user', content: [{ type: 'text', text }] }],
    signal
  }
  let output = ''
  let done = false
  const usage = {}
  for await (const part of prepared.stream(options)) {
    signal.throwIfAborted()
    if (part.type === 'text-delta') {
      output += part.text
      if (output.length > MAX_BYTES) throw failure('LENGTH')
    } else if (part.type === 'usage') {
      for (const [key, value] of Object.entries(part.usage ?? {})) {
        if (/^[A-Za-z]+Tokens$/.test(key) && Number.isFinite(value)) usage[key] = value
      }
    } else if (part.type === 'finish') {
      if (part.reason?.kind !== 'stop') {
        if (part.reason?.kind === 'length') throw failure('LENGTH')
        throw failure(part.reason?.failure?.code)
      }
      done = true
      break
    }
  }
  // Some third-party routes inline reasoning rather than using reasoning-delta.
  output = output.trim().replace(/^<think>[\s\S]*?<\/think>\s*/i, '').trim()
  if (!done || !output || /<\/?think>/i.test(output)) throw failure('EMPTY_RESPONSE')
  return { text: output, usage, effort: prepared.config.reasoningEffort ?? 'default' }
}

async function checkAuth(req, tokenPath) {
  const key = await readFile(tokenPath, 'utf8').then(s => s.trim(), e => { throw new BridgeError(503, 'NOT_PAIRED', '配对文件无法读取（' + (e.code || 'IO') + '）。') })
  if (key.length < 24) throw new BridgeError(503, 'NOT_PAIRED', '未配置有效的本机配对密钥。')
  const expected = Buffer.from('Bearer ' + key)
  const supplied = Buffer.from(req.headers.authorization || '')
  if (supplied.length !== expected.length || !timingSafeEqual(supplied, expected)) {
    throw new BridgeError(401, 'AUTH_REQUIRED', '本机配对失败，请检查密钥。')
  }
}

async function body(req) {
  if (!/^application\/json(?:;|$)/i.test(req.headers['content-type'] || '')) {
    throw new BridgeError(415, 'CONTENT_TYPE', '只接受 JSON。')
  }
  let bytes = 0
  const chunks = []
  for await (const chunk of req) {
    bytes += chunk.length
    if (bytes > MAX_BYTES) throw new BridgeError(413, 'PAYLOAD_LIMIT', '请求内容过长。')
    chunks.push(chunk)
  }
  try { return JSON.parse(Buffer.concat(chunks).toString('utf8')) }
  catch { throw new BridgeError(400, 'BAD_JSON', '请求格式有误。') }
}

function reply(res, status, data) {
  if (res.destroyed || res.writableEnded) return
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'
  })
  res.end(JSON.stringify(data))
}

export function startBridge(llm, { tokenPath, port = 19382 }) {
  const closing = new AbortController()
  const server = createServer({ requestTimeout: 30000, headersTimeout: 10000 }, async (req, res) => {
    const disconnect = new AbortController()
    res.once('close', () => { if (!res.writableEnded) disconnect.abort() })
    const isTranslation = req.method === 'POST' && req.url === '/translate'
    const deadline = AbortSignal.timeout(isTranslation ? TRANSLATE_TIMEOUT : MODELS_TIMEOUT)
    const signal = AbortSignal.any([disconnect.signal, closing.signal, deadline])
    try {
      const address = HOST + ':' + req.socket.localPort
      if (req.headers.host !== address || req.headers.origin || req.headers['sec-fetch-site'] === 'cross-site') {
        throw new BridgeError(403, 'LOCAL_ONLY', '仅接受本机客户端连接。')
      }
      await checkAuth(req, tokenPath)
      if (req.method === 'GET' && req.url === '/health') {
        reply(res, 200, { ok: true, service: 'dsh-paper-translate', version: 1 })
      } else if (req.method === 'GET' && req.url === '/models') {
        reply(res, 200, await within(() => readModels(llm, signal), signal))
      } else if (isTranslation) {
        const request = await body(req)
        reply(res, 200, await within(() => translate(llm, request, signal), signal))
      } else {
        throw new BridgeError(404, 'NOT_FOUND', '接口不存在。')
      }
    } catch (error) {
      disconnect.abort()
      const safe = deadline.aborted ? new BridgeError(504, 'TIMEOUT', '等待 DSH 响应超时。') :
        (error instanceof BridgeError ? error : failure(error?.code))
      reply(res, safe.status, { error: safe.message, code: safe.code })
    }
  })
  server.keepAliveTimeout = 5000
  server.on('clientError', (_, socket) => socket.destroy())
  const ready = new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(port, HOST, () => resolve(server.address().port))
  })
  return {
    ready,
    close() {
      if (closing.signal.aborted) return
      closing.abort()
      server.close()
      server.closeAllConnections()
    }
  }
}




