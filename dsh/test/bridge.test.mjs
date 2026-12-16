import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtemp, writeFile, unlink, rmdir } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { randomBytes } from 'node:crypto'
import { createRequire } from 'node:module'
import { pathToFileURL } from 'node:url'
import { startBridge } from '../bridge.js'

const payload = {
  provider: 'a', model: 'test', effort: 'highest', maxTokens: 900,
  text: 'Translate only.\nThe strength increased to ⟦1⟧.'
}

function fixture(Base) {
  return new class extends Base {
    calls = []
    available = true
    listModels(provider) {
      if (provider === 'broken') throw new Error('private details')
      if (!this.available) return []
      return [{ id: 'test', provider, name: 'Test', inputModalities: ['text'] }]
    }
    async resolveModel(provider, id) {
      const efforts = ['max', 'low', 'high'].map(id => ({ id, name: id }))
      return { id, provider, name: 'Test', context: { contextWindow: 4096 },
        ...(provider === 'a' && {reasoning: {efforts}}) }
    }
    async *stream(options) {
      this.calls.push(options)
      const text = options.messages.at(-1).content[0].text
      if (text === 'abort') {
        this.started()
        await new Promise(resolve => options.signal.addEventListener('abort', () => {
          this.aborted()
          resolve()
        }, {once:true}))
        return
      }
      if (text === 'quota') {
        yield { type: 'finish', reason: { kind: 'error', failure: { code: 'QUOTA', message: 'do not leak' } } }
        return
      }
      yield { type: 'reasoning-delta', index: 0, text: 'ignored' }
      yield { type: 'text-delta', index: 1, text: '强度' }
      yield { type: 'text-delta', index: 1, text: '增至 ⟦1⟧。' }
      yield { type: 'usage', usage: { inputTokens: 42, outputTokens: 7, secret: 'sensitive' } }
      yield { type: 'finish', reason: { kind: text === 'truncated' ? 'length' : 'stop' } }
    }
  }()
}

async function run(t, llm, adapter) {
  const dir = await mkdtemp(join(tmpdir(),'paper-translate-test-'))
  const tokenPath = join(dir,'test.key')
  const key = randomBytes(32).toString('hex')
  await writeFile(tokenPath,key)
  const bridge = startBridge(llm,{tokenPath,port:0})
  t.after(async () => { bridge.close(); await unlink(tokenPath); await rmdir(dir) })
  const url = 'http://127.0.0.1:' + await bridge.ready
  const headers = {Authorization:'Bearer '+key, 'Content-Type':'application/json'}
  const send = (body,signal) => fetch(url+'/translate',{method:'POST',headers,body:JSON.stringify(body),signal})
  assert.equal((await fetch(url+'/models')).status,401)
  assert.equal((await fetch(url+'/models',{headers:{...headers,Origin:'http://example.invalid'}})).status,403)
  const models = await (await fetch(url+'/models',{headers})).json()
  assert.equal(models.warnings.length, 1)
  assert.equal(models.models.length, 2)
  assert.deepEqual(models.models[0].efforts,['low','high','max'])
  assert.deepEqual(models.models[1].efforts,[])
  assert.equal(models.models[0].contextWindow,4096)
  assert.equal((await send({...payload,model:'gone'})).status,409)
  assert.equal((await send({...payload,effort:'missing'})).status,409)
  assert.equal(adapter.calls.length,0)
  const translated = await (await send(payload)).json()
  assert.deepEqual(translated,{text:'强度增至 ⟦1⟧。',effort:'max',usage:{inputTokens:42,outputTokens:7}})
  assert.equal(adapter.calls.length,1)
  const [request] = adapter.calls
  assert.equal(request.provider,payload.provider)
  assert.equal(request.reasoningEffort,'max')
  assert.equal(request.tools?.length??0,0)
  assert.equal(request.maxTokens,900)
  assert.equal(request.messages.length,1)
  assert.equal(request.messages[0].content[0].text,payload.text)
  assert.equal((await (await send({...payload,provider:'b'})).json()).effort,'default')
  assert.equal((await (await send({...payload,effort:'low'})).json()).effort,'low')
  const quota = await send({...payload,text:'quota'})
  assert.equal(quota.status,402)
  assert.ok(!(await quota.text()).includes('do not leak'))
  assert.equal((await send({...payload,text:'truncated'})).status,422)
  assert.equal(adapter.calls.length,5)
  const abort = new AbortController()
  const started = new Promise(r => adapter.started=r)
  const aborted = new Promise(r => adapter.aborted=r)
  const pending = send({...payload,text:'abort'},abort.signal)
  await started
  abort.abort()
  await assert.rejects(pending)
  await aborted
  adapter.available = false
  assert.equal((await send(payload)).status,409)
  assert.equal(adapter.calls.length,6)
  // Force overlap, then finish the second paper first. No real DSH provider.
  adapter.available = true
  let release
  const both = new Promise(resolve => { release=resolve })
  const arrivals = []
  const finished = []
  adapter.stream = async function* (opts) {
    const name = opts.messages.at(-1).content[0].text
    arrivals.push(name)
    yield {type:'text-delta',index:0,text:name.slice(0,1)}
    if (arrivals.length === 2) release()
    await both
    if (name === 'A-1') await new Promise(resolve=>setTimeout(resolve,40))
    yield {type:'text-delta',index:0,text:name.slice(1)}
    finished.push(name)
    yield {type:'finish',reason:{kind:'stop'}}
  }
  const replies = await Promise.all(['A-1','B-2'].map(async text=>(await send({...payload,text})).json()))
  assert.deepEqual(replies.map(s=>s.text),['A-1','B-2'])
  assert.deepEqual(replies.map(s=>s.effort),['max','max'])
  assert.deepEqual(finished,['B-2','A-1'])
}

const providers = ['a','b','broken']
test('local HTTP contract with isolated fake adapter', { timeout: 7000 }, async t => {
  const adapter = fixture(class {})
  await run(t, {
    listProviders: () => providers.map(id=>({id,name:id})),
    listModels: p => adapter.listModels(p),
    resolveModelInfo: (...args) => adapter.resolveModel(...args),
    prepareCall: async (base,signal,configure) => ({
      config:{...base,...configure(base,await adapter.resolveModel(base.provider,base.model,signal))},
      stream: opts => adapter.stream(opts)
    })
  },adapter)
})

test('installed DSH Cordis runtime with isolated fake adapter', {
  timeout: 12000, skip: !process.env.DSH_RUNTIME
}, async t => {
  const runtime = createRequire(join(process.env.DSH_RUNTIME,'package.json'))
  const load = name => import(pathToFileURL(runtime.resolve('@deepseek-ai/'+name)).href)
  const {Context} = await load('cordis')
  const {default: LLM,LlmAdapter} = await load('dsh-llm')
  const ctx = new Context()
  ctx.plugin(LLM)
  await new Promise(ready => ctx.inject(['llm'], () => ready()))
  const adapter = fixture(LlmAdapter)
  ctx.llm.registerAdapter(providers,adapter)
  await run(t,ctx.llm,adapter)
})
