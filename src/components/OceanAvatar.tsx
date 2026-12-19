import { useEffect, useRef, useState } from 'react'
import type { Look } from '../types'
import { cloudClient } from '../services/cloudClient'

export type MotionState = 'sleep'|'idle'|'listening'|'thinking'|'working'|'waiting'|'blocked'|'done'
type Asset = {id:string, name:string}
type Spec = {all:Asset[], defaultLook:(id:string)=>Partial<Look>}
type Draw = (now:number, state:string, target:{x:number,y:number}|null, quiet:boolean)=>void
declare global {
  interface Window {
    OpenBot?:{parseHex:(hex:string)=>unknown; autoEyeColor:(rgb:unknown)=>unknown; toHex:(rgb:unknown)=>string}
    ZivoraSpec:Spec
    ZivoraMotion:{player:(canvas:HTMLCanvasElement, asset:Asset, color:string, style:object)=>Draw}
  }
}

export const MOTION_POSES: readonly {id:MotionState; label:string}[] = [
  {id:'idle', label:'待命'},
  {id:'listening', label:'聆听'},
  {id:'thinking', label:'思考'},
  {id:'working', label:'工作'},
  {id:'waiting', label:'等待'},
  {id:'blocked', label:'受阻'},
  {id:'done', label:'完成'},
  {id:'sleep', label:'休息'},
]

function computeAutoEye(bodyColor:string, fallback:string):string {
  try {
    if (window.OpenBot) return window.OpenBot.toHex(window.OpenBot.autoEyeColor(window.OpenBot.parseHex(bodyColor)))
  } catch {}
  return fallback
}

// Private Zivora d7344c7, open-bot-avatar license alongside the original assets.
// Pin the served player after the server's DPR cap. Never execute arbitrary station JS.
const pins = {
  'open-bot':'jH0WbGnurcq169inxoOvQAuZeDLocwFxh19lbNKPfNPhTCRCm/tjcJhpMFSywcxB',
  spec:'E9YvubnmKnQejO89bOwRkZHlOzZdPv4UbzWyMq6zTQddvhYJ6fVE6FHZYQFbJGPO',
  player:'YoDg9RQtKDzjH8cFwyQ0mpG7Nyr+zEQv/EtVWBgECHtY9QCADiMnhWC+hdwtYzXU',
}
const loaded = new Set<string>()
async function assets(origin:string) {
  const cache = await window.caches?.open('pw-motion-v1').catch(()=>undefined)
  for (const [name, hash] of Object.entries(pins)) {
    if (loaded.has(name)) continue
    const key = new URL('/motion/'+name+'.js?v='+encodeURIComponent(hash),location.href).href
    const valid = async (bytes:ArrayBuffer) => {
      const digest=await crypto.subtle.digest('SHA-384',bytes)
      return btoa(String.fromCharCode(...new Uint8Array(digest)))===hash
    }
    let bytes = await (await cache?.match(key))?.arrayBuffer()
    if (!bytes || !await valid(bytes)) {
      const localRes = await fetch('/motion/' + name + '.js', {
        credentials: 'omit',
        integrity: 'sha384-' + hash,
        signal: AbortSignal.timeout(8000),
      }).catch(() => null)
      if (localRes?.ok) {
        bytes = await localRes.arrayBuffer()
      } else {
        if (!origin || !origin.startsWith('https://')) throw Error('no motion source')
        const response = await fetch(origin+'/api/motion/'+name+'.js',{
          credentials:'omit',redirect:'error',integrity:'sha384-'+hash,signal:AbortSignal.timeout(12000),
        })
        if (!response.ok) throw Error('motion unavailable')
        bytes = await response.arrayBuffer()
      }
      if (!await valid(bytes)) throw Error('motion integrity')
      await cache?.put(key,new Response(bytes)).catch(()=>{})
    }
    const url=URL.createObjectURL(new Blob([bytes],{type:'text/javascript'}))
    try {
      await new Promise<void>((resolve,reject)=>{
        const script=document.createElement('script')
        script.onload=()=>{script.remove();loaded.add(name);resolve()}
        script.onerror=()=>{script.remove();reject(Error('motion script'))}
        script.src=url
        document.head.append(script)
      })
    } finally { URL.revokeObjectURL(url) }
  }
  return window.ZivoraSpec
}
let loading:Promise<Spec>|undefined
function useSpec() {
  const [spec, set] = useState<Spec>()
  const origin = cloudClient.getServerUrl()
  const enabled = localStorage.getItem('pw.motion') !== 'off'
  useEffect(() => {
    if (!enabled) return
    let active = true
    const load=()=>{
      loading ??= assets(origin)
      loading.then(value => { if (active) set(value) }).catch(() => { loading = undefined })
    }
    load()
    window.addEventListener('online',load)
    return () => { active = false; window.removeEventListener('online',load) }
  }, [enabled,origin])
  return enabled ? spec : undefined
}

type ActiveEntry = { draw: (time: number) => void; activeMotion: boolean }
const active = new Set<ActiveEntry>()
let timer = 0
let raf = 0
function scheduleNext() {
  if (timer || raf || document.hidden || !active.size) return
  let anyFast = false
  for (const item of active) {
    if (item.activeMotion) { anyFast = true; break }
  }
  const intervalMs = anyFast ? 80 : 180
  timer = window.setTimeout(() => {
    timer = 0
    if (document.hidden || !active.size) return
    raf = requestAnimationFrame((time) => {
      raf = 0
      if (document.hidden || !active.size) return
      Array.from(active).slice(0, 3).forEach((item) => item.draw(time))
      scheduleNext()
    })
  }, intervalMs)
}
function stopSchedulerIfEmpty() {
  if (!active.size) {
    if (timer) { window.clearTimeout(timer); timer = 0 }
    if (raf) { cancelAnimationFrame(raf); raf = 0 }
  }
}
function start() {
  if (document.hidden) {
    if (timer) { window.clearTimeout(timer); timer = 0 }
    if (raf) { cancelAnimationFrame(raf); raf = 0 }
    return
  }
  scheduleNext()
}
document.addEventListener('visibilitychange', start)

export function OceanAvatar({look,state,quiet}:{look:Look,state:MotionState,quiet:boolean}) {
  const spec = useSpec()
  const ref = useRef<HTMLCanvasElement>(null)
  const { avatar_id, body_color, eye_color, auto_eyes, energy, expression, follow: followEye } = look
  useEffect(() => {
    const canvas = ref.current
    const svg = canvas?.nextElementSibling as SVGElement|null
    const asset = spec?.all.find(a => a.id === avatar_id)
    if (!canvas || !svg || !asset || !window.ZivoraMotion) return
    let render:Draw
    try {
      render = window.ZivoraMotion.player(canvas,asset,body_color,{
        avatar_id, body_color, energy, follow: followEye,
        eye_color:auto_eyes ? undefined : eye_color,
        expression:expression === 'happy' ? 'smile' : expression === 'calm' ? 'wink' : 'plain',
        speed:expression === 'calm' ? .65 : 1,
      })
    } catch { return }
    const reduced = matchMedia('(prefers-reduced-motion: reduce)')
    let target:{x:number,y:number}|null = null
    const follow = (e:PointerEvent) => {
      const rect = canvas.getBoundingClientRect()
      if (!rect.width || !rect.height) return
      const dx = e.clientX - rect.left - rect.width / 2
      const dy = e.clientY - rect.top - rect.height / 2
      target = Math.hypot(dx, dy) < 260 ? {x:Math.tanh(dx / 80), y:Math.tanh(dy / 80)} : null
    }
    const clearTarget = () => { target = null }
    const activeMotion = ['working', 'thinking', 'listening'].includes(state)
    const entry: ActiveEntry = {
      activeMotion,
      draw: (time:number) => {
        const still = reduced.matches || quiet || !energy || ['sleep','blocked'].includes(state)
        try {
          render(time,state,target,still)
          svg.style.visibility = 'hidden'
          canvas.style.opacity = '1'
          if (still) {
            active.delete(entry)
            stopSchedulerIfEmpty()
          }
        } catch { reset() }
      },
    }
    const reset = () => {
      active.delete(entry)
      stopSchedulerIfEmpty()
      svg.style.visibility = ''
      canvas.style.opacity = '0'
    }
    const observer = new IntersectionObserver(([io]) => {
      active.delete(entry)
      if (!io.isIntersecting) {
        stopSchedulerIfEmpty()
        return
      }
      active.add(entry)
      entry.draw(performance.now())
      start()
    })
    observer.observe(canvas)
    if (followEye && !quiet) {
      document.addEventListener('pointermove',follow,{passive:true})
      document.addEventListener('pointerleave',clearTarget)
    }
    return () => {
      observer.disconnect()
      document.removeEventListener('pointermove',follow)
      document.removeEventListener('pointerleave',clearTarget)
      reset()
    }
  },[spec,avatar_id,body_color,eye_color,auto_eyes,energy,expression,followEye,quiet,state])
  return <canvas ref={ref} aria-hidden className="absolute inset-0 h-full w-full pointer-events-none opacity-0" />
}

export function LookPicker({look,change,pose='idle',onPoseChange}:{
  look:Look|null
  change:(l:Look|null)=>void
  pose?:MotionState
  onPoseChange?:(p:MotionState)=>void
}) {
  const spec = useSpec()
  const [more,expand]=useState(false)
  const [hovered,setHovered]=useState<string|null>(null)
  const savedLooks=useRef(new Map<string,Pick<Look,'body_color'|'eye_color'|'auto_eyes'>>())
  if (!spec) return null
  const preset = (id:string):Look => ({
    ...spec.defaultLook(id),version:1,energy:.8,expression:'plain',follow:false,
    family:['bunny','cat','cloud','ghost','rocket'].includes(id)?'openbot':'ocean',
  } as Look)
  const switchCreature = (id:string) => {
    if (look) {
      savedLooks.current.set(look.avatar_id, {
        body_color: look.body_color, eye_color: look.eye_color, auto_eyes: look.auto_eyes,
      })
    }
    const base = preset(id)
    const remembered = savedLooks.current.get(id)
    change({
      ...base,
      ...(remembered || {}),
      energy: look?.energy ?? base.energy,
      expression: look?.expression ?? base.expression,
      follow: look?.follow ?? base.follow,
    })
  }
  const applyColor = (key:'eye_color'|'body_color', value:string) => {
    if (!look) return
    if (key === 'body_color') {
      const nextEye = look.auto_eyes ? computeAutoEye(value, look.eye_color) : look.eye_color
      change({...look, body_color:value, eye_color:nextEye})
    } else {
      change({...look, eye_color:value, auto_eyes:false})
    }
  }
  const chip='apple-press rounded-xl py-2 text-xs font-semibold aria-pressed:bg-white aria-pressed:shadow-sm'
  const swatches=['#55adfd','#72d5ca','#79c986','#f4c454','#ff925d','#eb707f','#ab86e8','#233c71','#212121','#ffffff']
  const palette=(key:'eye_color'|'body_color')=>look && <div className="flex flex-wrap items-center gap-2 py-1">
    {swatches.map(c=><button key={c} type="button" className="apple-press h-6 w-6 rounded-full border border-black/10 aria-pressed:ring-2 aria-pressed:ring-blue-500 aria-pressed:ring-offset-2"
      style={{backgroundColor:c}} aria-label={c} aria-pressed={look[key].toLowerCase()===c}
      onClick={()=>applyColor(key,c)}/>)}
    <label className="relative h-6 w-6 overflow-hidden rounded-full" style={{background:'conic-gradient(red,gold,lime,cyan,blue,magenta,red)'}}>
      <input className="absolute inset-0 h-full w-full opacity-0" aria-label="自定义颜色" type="color" value={look[key]} onChange={e=>applyColor(key,e.target.value)}/>
    </label>
  </div>
  return <div className="mb-3 space-y-3 text-xs">
    <div className="grid grid-cols-2 rounded-2xl bg-black/[.06] p-1">
      <button type="button" aria-pressed={!look} className={chip} onClick={()=>change(null)}>经典</button>
      <button type="button" aria-pressed={!!look} className={chip} onClick={()=>!look && change(preset('mini'))}>动态</button>
    </div>
    {look && <>
      <div className="grid grid-cols-6 gap-1 rounded-2xl bg-black/[.025] p-1">
        {spec.all.map(a=>{
          const remembered = savedLooks.current.get(a.id)
          const tileLook = look.avatar_id===a.id ? look : {...preset(a.id), ...(remembered || {})}
          return <button type="button" key={a.id} aria-label={a.name||a.id} data-motion-id={a.id}
            aria-pressed={look.avatar_id===a.id} className="apple-press relative aspect-square rounded-xl aria-pressed:bg-white aria-pressed:shadow-sm aria-pressed:ring-2 aria-pressed:ring-blue-400"
            onPointerEnter={()=>setHovered(a.id)}
            onPointerLeave={()=>setHovered(cur=>cur===a.id?null:cur)}
            onClick={()=>switchCreature(a.id)}>
            <OceanAvatar look={tileLook} state="idle" quiet={hovered!==a.id}/>
            <span className="text-[10px]">{a.name||a.id}</span>
          </button>
        })}
      </div>
      <p className="font-medium">{look.family==='ocean'?'海洋':'OpenBot'} · {spec.all.find(a=>a.id===look.avatar_id)?.name} · 身体色</p>
      {palette('body_color')}
      {onPoseChange && <div className="space-y-1.5">
        <div className="text-[11px] font-medium text-black/48">动作状态试演</div>
        <div className="grid grid-cols-4 gap-1 rounded-2xl bg-black/[.035] p-1">
          {MOTION_POSES.map(p=><button type="button" key={p.id} aria-pressed={pose===p.id}
            className="apple-press rounded-xl py-1.5 text-[11px] font-medium text-black/70 aria-pressed:bg-white aria-pressed:font-semibold aria-pressed:text-black aria-pressed:shadow-sm"
            onClick={()=>onPoseChange(p.id)}>{p.label}</button>)}
        </div>
      </div>}
      <button type="button" aria-expanded={more} onClick={()=>expand(!more)} className="flex w-full justify-between rounded-xl bg-black/[.035] p-3">表情与动作<span>{more?'收起':'展开'}</span></button>
      {more && <div className="space-y-3 rounded-2xl bg-black/[.025] p-3">
        {(['auto_eyes','follow'] as const).map(k=><button type="button" key={k} role="switch" aria-checked={look[k]}
          className="flex w-full items-center justify-between" onClick={()=>{
            const nextVal = !look[k]
            if (k === 'auto_eyes' && nextVal) {
              change({...look, auto_eyes:true, eye_color:computeAutoEye(look.body_color, look.eye_color)})
            } else {
              change({...look, [k]:nextVal})
            }
          }}>
          {k==='follow'?'视线跟随':'自动眼色'}
          <span className={'flex h-6 w-10 rounded-full p-0.5 '+(look[k]?'justify-end bg-green-500':'bg-black/15')}><span className="h-5 w-5 rounded-full bg-white shadow"/></span>
        </button>)}
        {!look.auto_eyes && palette('eye_color')}
        <div className="grid grid-cols-3 rounded-xl bg-black/5 p-1">{(['plain','happy','calm'] as const).map((e,i)=>
          <button type="button" className={chip} key={e} aria-pressed={look.expression===e} onClick={()=>change({...look,expression:e})}>{['自然','开心','眨眼'][i]}</button>)}</div>
        <label className="flex items-center gap-3">动作强度<input className="min-w-0 flex-1 accent-blue-500" type="range" min="0" max="1" step=".1" value={look.energy} onChange={e=>change({...look,energy:+e.target.value})}/></label>
        <button type="button" className="text-blue-600" onClick={()=>{
          savedLooks.current.delete(look.avatar_id)
          change(preset(look.avatar_id))
        }}>恢复默认</button>
      </div>}
    </>}
  </div>
}
