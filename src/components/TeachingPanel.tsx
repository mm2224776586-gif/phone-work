import { useEffect, useRef, useState } from 'react'
import { VideoTeaching } from './VideoTeaching'
import { ChevronDown, Hand, Play, Sparkles, Trash2 } from 'lucide-react'
import { unifiedBridge, type PhoneLesson, type TeachingAction, type TeachingState } from '../services/bridge'

const button = 'apple-press rounded-full bg-black px-4 py-2 text-[13px] font-semibold text-white disabled:opacity-40'
const field = 'w-full min-w-0 rounded-xl border border-black/10 bg-white px-3 py-2.5 text-[14px] text-black'

function Steps({ lesson }: { lesson: PhoneLesson }) {
  return <ol className="max-h-52 space-y-2 overflow-y-auto rounded-2xl bg-white p-3">
    {lesson.steps.map((step, i) => (
      <li className="flex gap-2" key={i}>
        <span className="tabular-nums text-black/40">{i + 1}</span>
        <div className="min-w-0 break-words">
          <p>{step.scroll && '按需滚动 · '}{step.checked === undefined ? '点击' : step.checked ? '选中' : '取消选中'}「{step.label}」</p>
          {step.goal && <p className="mt-0.5 text-[12px] text-black/55">{step.goal}</p>}
        </div>
      </li>
    ))}
  </ol>
}

export function TeachingPanel({ visionModel }: { visionModel: string }) {
  const [edit, setEdit] = useState<string | null>(null)
  const [open, setOpen] = useState(false)
  const [apps, setApps] = useState<{pkg: string; name: string}[]>([])
  const [pkg, setPkg] = useState('')
  const [data, setData] = useState<TeachingState>({ skills: [], active: false, draft: null, notice: '' })
  const [name, setName] = useState('')
  const [alias, setAlias] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState('')
  const current = useRef('')
  const request = useRef(0)
  const { draft, skills, active, notice } = data

  function apply(next: TeachingState) {
    const id = next.draft?.id || ''
    if (current.current !== id) {
      setEdit(null)
      setName(next.draft?.name || '')
      setAlias(next.draft?.alias || '')
      current.current = id
    }
    setData(next)
  }

  useEffect(() => {
    if (!open) return
    let alive = true
    const refresh = () => {
      if (document.hidden) return
      const stamp = ++request.current
      void unifiedBridge.teaching({ op: 'state' }).then(next => {
        if (alive && stamp === request.current) apply(next)
      }).catch(() => { if (alive) setError('无法读取手机技能，请检查客户端版本') })
    }
    refresh()
    void unifiedBridge.teachingApps().then(result => { if (alive) setApps(result.apps) })
      .catch(() => { if (alive) setError('无法读取可用应用') })
    document.addEventListener('visibilitychange', refresh)
    const timer = active ? window.setInterval(refresh, 1500) : undefined
    return () => {
      alive = false
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [open, active])

  async function act(action: TeachingAction | { op: 'learn'; id: string }) {
    if (busy) return
    setError('')
    setBusy(action.op)
    request.current++
    try {
      if (action.op === 'learn') {
        const result = await unifiedBridge.learnLesson(action.id)
        setData(value => ({ ...value, draft: result.draft }))
        setName(result.draft.name)
        setAlias(result.draft.alias)
      } else {
        apply(await unifiedBridge.teaching(action))
        if (action.op === 'revise') setEdit(null)
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : '操作未完成，请重试')
    } finally {
      setBusy('')
    }
  }

  return <div className="space-y-3 border-b border-black/[0.08] pb-3.5 text-[13px] text-black">
    <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
      className="apple-press flex w-full items-center gap-3 text-left">
      <span className="flex h-10 w-10 items-center justify-center rounded-[14px] bg-[#5856D6]/10 text-[#5856D6]">
        <Hand size={19} />
      </span>
      <span className="flex-1">
        <span className="apple-headline block text-[15px] font-semibold">教我做</span>
        <span className="text-[12px] text-black/50">示范一次，把常用操作保存为本机技能</span>
      </span>
      <ChevronDown size={17} className={open ? 'rotate-180' : ''} />
    </button>
    {open && <>
      {error && <p role="alert" className="text-red-600">{error}</p>}
      {notice && !active && <p role="status" className="text-black/60">{notice}</p>}
      <fieldset disabled={!!busy} className="min-w-0 space-y-3 rounded-[18px] bg-black/[0.035] p-3">
        {active ? <div className="flex items-center justify-between">
          <p>请查看屏幕上方的操作条</p>
          <button type="button" className={button} onClick={() => void act({ op: 'stop' })}>停止</button>
        </div> : draft ? <>
          <p className="font-semibold">{draft.app} · 核对 {draft.steps.length} 步</p>
          <Steps lesson={draft} />
          {edit === null ? <button type="button" className="text-[#5856D6]" onClick={() => setEdit(draft.steps.map(s => s.label).join('\n'))}>修正或补录点击</button> : <>
            <p>每行填一个按钮原文，重复点击请写多行。修改后需重新整理步骤说明。</p>
            <textarea className={field} rows={5} value={edit} onChange={e => setEdit(e.target.value)} />
            <button type="button" className={button} onClick={() => void act({ op: 'revise', id: draft.id, labels: edit.split('\n').map(s => s.trim()).filter(Boolean) })}>应用修改</button>
            <button type="button" className="ml-3" onClick={() => setEdit(null)}>取消</button>
          </>}
          <p className="text-[12px] leading-relaxed text-black/60">仅点「AI 学习」时，上方按钮文字会发给手机 L2 模型。若有私人信息，请直接命名保存或放弃。</p>
          <button type="button" className="flex items-center gap-1 text-[14px] font-semibold text-[#5856D6]"
            disabled={edit !== null} onClick={() => void act({ op: 'learn', id: draft.id })}>
            <Sparkles size={16} />{busy === 'learn' ? '正在学习…' : 'AI 学习并整理步骤'}
          </button>
          <input className={field} aria-label="技能名称" maxLength={24} placeholder="技能名称，如查看课表" value={name} onChange={e => setName(e.target.value)} />
          <input className={field} aria-label="技能别名" maxLength={24} placeholder="别名（选填）" value={alias} onChange={e => setAlias(e.target.value)} />
          <div className="flex items-center justify-between">
            <button type="button" className="text-black/60" onClick={() => {
              if (window.confirm('放弃这次示范？')) void act({ op: 'discard', id: draft.id })
            }}>放弃示范</button>
            <button type="button" className={button} disabled={!name.trim() || edit !== null}
              onClick={() => void act({ op: 'save', id: draft.id, name, alias })}>保存到本机</button>
          </div>
        </> : <>
          <select aria-label="选择要示范的应用" className={field} value={pkg} onChange={e => setPkg(e.target.value)}>
            <option value="">选择要示范的应用</option>
            {apps.map(a => <option key={a.pkg} value={a.pkg}>{a.name}</option>)}
          </select>
          <p className="text-[12px] leading-relaxed text-black/60">应用打开后，到起始页点悬浮条「开始」。只记录按钮和滚动提示，不录屏、不保存输入。验证、提交或付款前点「完成」。轻点悬浮条文字可上下移动。</p>
          <button type="button" disabled={!pkg} className={button} onClick={() => void act({ op: 'record', pkg })}>开始示范</button>
          <VideoTeaching key={pkg + visionModel} pkg={pkg} visionModel={visionModel} setBusy={setBusy} onDraft={lesson => {
            apply({ ...data, notice: '请核对每一步和终点，遇到敏感操作或无法匹配的标签可能提前停止。', draft: lesson })
          }} />
        </>}
      </fieldset>
      {!!skills.length && <div className="space-y-2">
        <p className="font-semibold">本机技能 · {skills.length}</p>
        {skills.map(skill => <details key={skill.id} className="rounded-2xl bg-black/[0.035] p-3">
          <summary className="cursor-pointer break-words font-medium">{skill.name} · {skill.app} · {skill.steps.length} 步</summary>
          <div className="mt-3 space-y-2">
            <Steps lesson={skill} />
            <p className="text-black/60">聊天输入「执行技能，{skill.alias || skill.name}」或点运行，到起点点「开始」后自动执行，可随时停止。</p>
            <div className="flex items-center justify-between">
              <button type="button" aria-label={'删除' + skill.name} disabled={active || !!busy} className="p-2 text-red-600" onClick={() => {
                if (window.confirm('删除本机技能「' + skill.name + '」？')) void act({ op: 'delete', id: skill.id })
              }}><Trash2 size={16} /></button>
              <button type="button" disabled={active || !!busy} className={button + ' flex items-center gap-1'}
                onClick={() => void act({ op: 'run', id: skill.id })}><Play size={14} />运行</button>
            </div>
          </div>
        </details>)}
      </div>}
    </>}
  </div>
}
