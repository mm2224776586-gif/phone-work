import { useEffect, useState } from 'react'
import { Bell, Mail, Globe, X } from 'lucide-react'
import { unifiedBridge, type NoticeRules } from '../services/bridge'

type Source = 'email_watcher' | 'webpage_watcher'
export function Attention({connected, create}: {connected: boolean; create: (kind: Source) => void}) {
  const [data, setData] = useState<NoticeRules>()
  const [pkg, setPkg] = useState('')
  const [filter, setFilter] = useState('')
  const [message, setMessage] = useState('')
  const [sample, setSample] = useState('')
  const [testing, setTesting] = useState(false)
  const [busy, setBusy] = useState(false)
  const native = unifiedBridge.isNativeAndroid()
  useEffect(() => {
    if (!native) return
    let live = true
    const refresh = () => {
      if (!document.hidden) void unifiedBridge.importantMessages({op:'get'})
        .then(value => { if (live) setData(value) })
        .catch(() => { if (live) setMessage('读取失败，请重新打开主动关注') })
    }
    refresh()
    document.addEventListener('visibilitychange', refresh)
    return () => { live = false; document.removeEventListener('visibilitychange', refresh) }
  }, [native])
  async function change(request: Parameters<typeof unifiedBridge.importantMessages>[0]) {
    setBusy(true)
    try {
      setData(await unifiedBridge.importantMessages(request))
      if (request.op === 'focus') {
        setMessage(request.remove ? '已取消这条关注' : '已保存，收到匹配的新通知时汇报')
        setPkg('')
        setFilter('')
      }
    } catch { setMessage('操作失败，请检查手机权限后重试') }
    finally { setBusy(false) }
  }
  const label = (id:string) => data?.apps.find(a=>a.id===id)?.label || id
  const select = (id:string) => {
    setPkg(id)
    setFilter(data?.focus?.[id] || '')
    setMessage('')
  }
  const field = 'w-full rounded-xl bg-black/[.04] px-3 py-3 text-sm'
  return <>
    {native && <section className="apple-card space-y-3 p-4 text-sm">
      <h2 className="flex items-center gap-2 text-base font-semibold"><Bell size={18}/>手机通知 · 置顶对话</h2>
      <p className="text-xs leading-5 text-black/55">选择邮箱或其他应用。通知标题或正文包含指定文字时提醒你，留空则关注该应用全部新通知。开启关注即自动把匹配通知的标题和正文发送到手机 L2 模型分析，可能产生费用。结果置顶到本机对话，不会自动回复。</p>
      <button disabled={testing} className="rounded-full bg-black/5 px-3 py-2 text-xs" onClick={async () => {
        setTesting(true)
        const result = await unifiedBridge.testFocusAI().catch(() => null)
        setSample(result?.report || '模型未返回结果，请检查手机 L2 地址、模型和密钥。')
        setTesting(false)
      }}>{testing ? '模型分析中…' : '测试 AI · 使用示例通知'}</button>
      {sample && <div className="whitespace-pre-wrap rounded-xl bg-black/[.03] p-3 text-xs leading-5">{sample}</div>}
      {data && <>
        <div className="flex gap-2 text-xs">
          <button className="rounded-full bg-black/5 px-3 py-2" onClick={()=>void change({op:'open_access'})}>{data.access?'✓ 通知读取':'授权读取 → Phone Bot 主动关注'}</button>
        </div>
        <select aria-label="关注应用" className={field} value={pkg} onChange={e=>select(e.target.value)}>
          <option value="">选择应用，例如 QQ 邮箱</option>
          {data.apps.map(a=><option value={a.id} key={a.id}>{a.label}</option>)}
        </select>
        {pkg && <>
          <input className={field} maxLength={100} placeholder="发件人或关键词，例如 答辩（可选）" value={filter} onChange={e=>setFilter(e.target.value)}/>
          <button disabled={busy} className="w-full rounded-full bg-black py-3 font-semibold text-white" onClick={()=>void change({op:'focus',pkg,filter})}>
            {data.focus?.[pkg] !== undefined ? '更新关注' : '开始关注'}
          </button>
        </>}
        {Object.entries(data.focus || {}).map(([id,q])=><div key={id} className="flex items-center border-t border-black/5 pt-2">
          <button className="flex-1 break-all text-left" onClick={()=>select(id)}>{label(id)} · {q || '全部新通知'}</button>
          <button className="rounded-full bg-black/5 px-3 py-2 text-xs" onClick={async () => {
            const result = await unifiedBridge.previewLatest(id).catch(() => null)
            setMessage(result?.found ? '已放在首页置顶对话中' : '通知栏里暂无匹配的消息，请确认应用允许显示通知内容。')
          }}>查看最新</button>
          <button disabled={busy} aria-label={'取消关注'+label(id)} className="p-2" onClick={()=>void change({op:'focus',pkg:id,remove:true})}><X size={17}/></button>
        </div>)}
        {!data.access && <p className="text-xs text-amber-700">开启通知读取后，匹配的消息会出现在首页对话中。</p>}
        {!!data.reports?.length && <details className="text-xs text-black/60">
          <summary>最近匹配 · {data.reports.length} 条（仅保留来源和时间）</summary>
          {data.reports.map((r,i)=><div className="mt-2 flex justify-between" key={i}>{label(r.pkg)}<time>{new Date(r.at).toLocaleString()}</time></div>)}
        </details>}
      </>}
      {message && <p role="status" className="text-xs">{message}</p>}
    </section>}
    <section className="apple-card space-y-3 p-4">
      <h2 className="font-semibold">云端关注 · AI 汇报</h2>
      <p className="text-xs leading-5 text-black/55">{connected?'邮件可每 30 秒检查，网页最短每 5 分钟。新邮件或网页内容变化时，由伙伴整理后发到对话。邮箱需先在设置中配置 IMAP。':'连接云端工作站后可添加邮件和网页关注。'}</p>
      <div className="flex gap-2 text-sm">
        {([['email_watcher','新邮件',Mail],['webpage_watcher','网页变化',Globe]] as const).map(([kind,title,Icon])=>
          <button key={kind} disabled={!connected} onClick={()=>create(kind)} className="flex flex-1 items-center justify-center gap-2 rounded-full bg-black py-3 text-white disabled:opacity-40"><Icon size={16}/>{title}</button>)}
      </div>
    </section>
  </>
}
