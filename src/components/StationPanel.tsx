import { useState } from 'react'
import { BookOpen, Users } from 'lucide-react'
import { cloudClient, type StationPage, type StationTemplate } from '../services/cloudClient'

const action = 'rounded-full bg-black/5 px-3 py-1.5 font-medium text-black/80 disabled:opacity-40'

export function StationPanel({ onPartnerAdded }: { onPartnerAdded: () => void }) {
  const [tab, setTab] = useState('')
  const [pages, setPages] = useState<StationPage[]>([])
  const [page, setPage] = useState<StationPage>()
  const [templates, setTemplates] = useState<StationTemplate[]>([])
  const [busy, setBusy] = useState(false)
  const [info, setInfo] = useState('')

  async function run(fn: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setInfo('')
    try { await fn() }
    catch { setInfo('操作未确认，请重新打开核对后再试。') }
    finally { setBusy(false) }
  }

  async function list() {
    setPage(undefined)
    setPages((await cloudClient.pages()).pages)
  }

  function open(next: string) {
    setInfo('')
    setTab(tab === next ? '' : next)
    if (tab !== next) void run(async () => {
      if (next === 'pages') await list()
      else setTemplates((await cloudClient.templates()).templates)
    })
  }

  async function detail(id: string) {
    setPage((await cloudClient.page(id)).page)
  }

  function change(section_id: string, kind: 'toggle_item' | 'append_item' | 'comment', item_id = '') {
    if (!page) return
    const text = kind === 'toggle_item' ? '' : window.prompt(kind === 'comment' ? '输入批注' : '输入任务')?.trim()
    if (!text && kind !== 'toggle_item') return
    void run(async () => {
      await cloudClient.updatePage(kind === 'comment' ? 'comment' : 'action', page.id,
        { section_id, item_id, action: kind, text: text || '', body: text || '' })
      await detail(page.id)
    })
  }

  return <fieldset disabled={busy} className="min-w-0 space-y-3 border-t border-black/10 pt-3 text-[13px] text-black">
    <div className="flex gap-2">
      <button type="button" aria-expanded={tab === 'pages'} className={action + ' flex items-center gap-1.5'} onClick={() => open('pages')}>
        <BookOpen size={15} />Pages 页面</button>
      <button type="button" aria-expanded={tab === 'templates'} className={action + ' flex items-center gap-1.5'} onClick={() => open('templates')}>
        <Users size={15} />伙伴模板</button>
    </div>
    {(busy || info) && <p role="status">{busy ? '正在同步…' : info}</p>}
    {tab === 'templates' && <div className="max-h-96 space-y-2 overflow-auto">
      {templates.map(t => <div key={t.slug} className="rounded-xl bg-black/[0.03] p-3">
        <div className="flex items-center justify-between gap-2"><strong>{t.name}</strong>
          <button type="button" className={action} onClick={() => {
            if (window.confirm('在当前工作站新建伙伴「' + t.name + '」并导入配套技能？')) void run(async () => {
              const { bot } = await cloudClient.importTemplate(t.slug)
              setInfo('已创建「' + bot.name + '」，请返回首页查看')
              onPartnerAdded()
            })
          }}>导入</button></div>
        <p className="mt-1 text-black/60">{t.summary}</p>
      </div>)}
    </div>}
    {tab === 'pages' && (!page ? <div className="space-y-2">
      <button type="button" className={action} onClick={() => {
        const title = window.prompt('新页面标题')?.trim()
        if (title) void run(async () => {
          const result = await cloudClient.updatePage('new', crypto.randomUUID(), { title })
          if (result.page) await detail(result.page.id)
        })
      }}>＋ 新建清单</button>
      {pages.map(p => <button type="button" key={p.id} className="block w-full rounded-xl bg-black/[0.03] p-3 text-left"
        onClick={() => void run(() => detail(p.id))}>{p.title} · v{p.version}</button>)}
    </div> : <div className="space-y-2 break-words">
      <button type="button" className={action} onClick={() => void run(list)}>返回列表</button>
      <h3 className="font-semibold">{page.title} · v{page.version}</h3>
      <p>{page.summary}</p>
      {page.sections.map(s => <div className="space-y-2 rounded-xl bg-black/[0.03] p-3" key={s.id}>
        <strong>{s.heading}</strong>
        <p className="whitespace-pre-wrap">{s.body}</p>
        {s.items.map(i => <label className="flex items-center gap-2" key={i.id}>
          <input type="checkbox" checked={i.done} onChange={() => change(s.id, 'toggle_item', i.id)} />
          <span className={i.done ? 'line-through opacity-50' : ''}>{i.text}</span>
        </label>)}
        {page.comments?.filter(c => c.section_id === s.id).map(c => <p key={c.id}>批注 · {c.body}</p>)}
        <div className="flex gap-2"><button type="button" className={action} onClick={() => change(s.id, 'append_item')}>添加任务</button>
          <button type="button" className={action} onClick={() => change(s.id, 'comment')}>添加批注</button></div>
      </div>)}
      <details><summary>版本记录</summary>{page.revisions?.map(r => <p key={r.id}>v{r.version} · {r.note}</p>)}</details>
    </div>)}
  </fieldset>
}
