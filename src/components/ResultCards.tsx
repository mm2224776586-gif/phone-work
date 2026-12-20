import { useState } from 'react'
import { cloudClient, type CloudArtifact } from '../services/cloudClient'
import { unifiedBridge } from '../services/bridge'
import type { AttachmentItem } from '../types'
import TravelCard from './TravelCard'
import { CalendarCard, isCalendarData } from './CalendarCard'
import { ScheduleCard, isScheduleData } from './ScheduleCard'
import { ShoppingCard, isShoppingData } from './ShoppingCard'
import { SpendingCard, isSpendingData } from './SpendingCard'

type Table = {columns:string[], rows:string[][], units:string[], title?:string, standalone?:boolean}
type Card = {schema_version:number,kind:string,source_refs:string[],data:Record<string,unknown>}
function valid(item:unknown):item is Card {
  const card = item as Card
  return card?.schema_version===1 && Array.isArray(card.source_refs) && !!card.data && typeof card.data==='object'
}
const cell = (v:unknown)=>typeof v==='string' && v.length<=100
function table(data?:Card['data']):data is Table {
  if (!data) return false
  const {columns,rows,units} = data
  return Array.isArray(columns) && columns.length>=2 && columns.length<=8 && columns.every(cell)
    && Array.isArray(units) && units.length===columns.length && units.every(cell)
    && Array.isArray(rows) && rows.length>0 && rows.length<=50
    && rows.every(row=>Array.isArray(row) && row.length===columns.length && row.every(cell))
}

const UNIT_NUM = /^\s*([¥￥$€£])?\s*([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*([%人次件元份台公里千克小时分钟天米个万亿度℃]*|[a-zA-Z]{1,4})\s*$/
function cellMatchesValue(raw:string, value:number):boolean {
  const trimmed = raw.trim()
  if (!trimmed) return false
  if (Number(trimmed.replace(/%$/,'')) === value) return true
  const m = trimmed.match(UNIT_NUM)
  return !!m && Number(m[2].replaceAll(',','')) === value
}

function Comparison({data,chart,quote}:{data:Table,chart?:Card['data'],quote:(s:string)=>void}) {
  const [diff,filter] = useState(false)
  const [plot,toggle] = useState(false)
  const [selected,select] = useState<number[]>([0])
  const {rows,columns,units,title,standalone} = data
  const [line,setLine] = useState(false)
  const [metric,setMetric] = useState(0)
  const labels = chart?.labels
  const series = (Array.isArray(chart?.series) ? chart.series.slice(0,7) : [chart])
    .filter((s):s is {column:number,values:number[],unit?:string}=>{
      const {column,values} = s || {}
      return Number.isInteger(column) && column>0 && column<columns.length
        && Array.isArray(labels) && Array.isArray(values) && labels.length===rows.length && values.length===rows.length
        && rows.every((r,i)=>r[0]===labels[i] && Number.isFinite(values[i]) && Math.abs(values[i])<=Number.MAX_SAFE_INTEGER
          && cellMatchesValue(r[column], values[i]))
    })
  const current = series[metric] || series[0]
  const numeric = !!current
  const {column,values} = current || {column:1,values:[]}
  const currentUnit = (current as {unit?:string}|undefined)?.unit || units[column] || ''
  const sameCols = columns.slice(1).map((_,idx)=>rows.every(r=>r[idx+1]===rows[0][idx+1]))
  const canFilterDiff = sameCols.some(Boolean) && sameCols.some(v=>!v)
  const visible = columns.map((_,i)=>i).filter(i=>!diff || i===0 || rows.some(r=>r[i]!==rows[0][i]))
  const min = numeric ? Math.min(0,...values) : 0
  const range = numeric ? Math.max(0,...values)-min || 1 : 1
  const pick = (i:number) => {
    if (standalone) {
      select(prev => prev.includes(i) ? (prev.length > 1 ? prev.filter(x=>x!==i) : prev) : [...prev, i])
    } else {
      select([i])
    }
  }
  const pickedRows = selected.map(i=>rows[i]).filter(Boolean)
  const primaryRow = pickedRows[0] || rows[0]
  const quoteText = () => {
    if (standalone && pickedRows.length > 1) {
      const names = pickedRows.map(r=>`「${r[0]}」`).join('和')
      quote(`关于${title ? `「${title}」` : '以上对比'}，我想进一步了解${names}，`)
      return
    }
    quote(columns.map((col,i)=>col+' '+primaryRow[i]).join('，'))
  }
  return <div className="space-y-2 text-xs">
    {title && <div className="text-[13px] font-semibold text-black">{title}</div>}
    {numeric && <button type="button" className="mr-3 text-blue-600" onClick={()=>toggle(!plot)}>{plot?'查看表格':'查看图表'}</button>}
    {plot && numeric ? <div className="max-h-64 overflow-auto">
      <div className="flex flex-wrap items-center gap-2 py-2">
        {series.map((s,i)=><button type="button" key={i} aria-pressed={current===s} className="rounded-xl bg-black/5 px-2 py-1 aria-pressed:bg-blue-100"
          onClick={()=>setMetric(i)}>{columns[s.column]}{units[s.column] && !columns[s.column].includes(units[s.column]) ? ` (${units[s.column]})` : ''}</button>)}
        <button type="button" className="text-blue-600" onClick={()=>setLine(!line)}>{line?'柱状图':'折线图'}</button>
      </div>
      {line && <svg viewBox="0 0 260 110" className="w-full" aria-label={columns[column]}>
        <path d={'M10 '+(100+min/range*90)+'h240'} stroke="#ccc"/>
        <polyline fill="none" stroke="#2563eb" strokeWidth="2"
          points={values.map((v,i)=>[10+i*240/Math.max(1,values.length-1),100-(v-min)/range*90].join(',')).join(' ')}/>
        {values.map((v,i)=><circle key={i} onClick={()=>pick(i)} cx={10+i*240/Math.max(1,values.length-1)}
          cy={100-(v-min)/range*90} r={selected.includes(i)?5:3} fill="#2563eb"/>)}
      </svg>}
      {rows.map((r,i)=><button type="button" key={i} aria-pressed={selected.includes(i)} onClick={()=>pick(i)}
        className="grid w-full grid-cols-[1fr_2fr_1fr] items-center py-2 text-left aria-pressed:bg-blue-50">
        <span className="truncate pr-1">{r[0]}</span>{line ? <span/> : <svg viewBox="0 0 100 10" aria-hidden>
          <rect x={(Math.min(0,values[i])-min)/range*100} width={Math.abs(values[i])/range*100} height="10" rx="2" fill={values[i]<0?'#c2410c':'#2563eb'}/>
        </svg>}<span className="pl-1 text-right">{r[column]}{currentUnit && !r[column].includes(currentUnit) ? currentUnit : ''}</span></button>)}
    </div> : <>
      {canFilterDiff && <button type="button" aria-pressed={diff} onClick={()=>filter(!diff)}>{diff?'全部字段':'只看差异'}</button>}
      <div className="max-h-64 overflow-auto"><table className="whitespace-nowrap text-left">
        <thead><tr>{visible.map(i=><th className="p-2" key={i}>{columns[i]}</th>)}</tr></thead>
        <tbody>{rows.map((r,j)=><tr key={j} onClick={()=>pick(j)} className={selected.includes(j)?'bg-blue-50':''}>
          {visible.map(i=><td className="p-2" key={i}>{r[i]}</td>)}</tr>)}</tbody>
      </table></div>
    </>}
    <button type="button" className="text-blue-600" onClick={quoteText}>
      {standalone && pickedRows.length > 1
        ? `引用已选 ${pickedRows.length} 项到输入框`
        : `引用「${primaryRow[0]}」到输入框`}
    </button>
  </div>
}

function Versions({id,newer}:{id:string,newer:boolean}) {
  const [versions,set] = useState<CloudArtifact[]>()
  const [error,fail] = useState(false)
  const host = cloudClient.getServerUrl()
  const load = async ()=>{
    try {
      const {artifacts} = await cloudClient.versions(id)
      const source = artifacts.find(a=>a.id===id)
      if (!source || host!==cloudClient.getServerUrl()) throw Error()
      set(artifacts.filter(a=>a.id===id || (source.series_id && a.series_id===source.series_id)))
      fail(false)
    } catch { fail(true) }
  }
  return <div className="flex gap-2 overflow-auto whitespace-nowrap text-xs text-blue-600">
    <button onClick={load}>{error?'版本不可用，重试':newer?'已有新版':'查看版本'}</button>
    {versions?.map((a,i)=><button key={a.id} onClick={()=>{
      if(host!==cloudClient.getServerUrl()) return
      void unifiedBridge.downloadAndOpenFile(cloudClient.artifactDownloadUrl(a.id),a.name,a.mime_type,cloudClient.getToken()).catch(()=>fail(true))
    }}>v{a.version} {i===0?'最新':''}{a.id===id?' · 本条':''}</button>)}
  </div>
}

export default function ResultCards({cards,files=[],quote,library=[]}:{library?:import('../types').LibraryFile[],cards?:unknown[],files?:AttachmentItem[],quote:(text:string)=>void}) {
  const list = cards?.slice(0,20).filter(valid) || []
  const result = list.find(c=>c.kind==='result')
  const fileIds = new Set(files.map(f=>f.id))
  const standaloneComparisons = list.filter(c=>c.kind==='comparison' && c.source_refs.length===1 && !fileIds.has(c.source_refs[0]))
  const standaloneCalendars = list.filter(c=>c.kind==='calendar' && (!c.source_refs.length || !fileIds.has(c.source_refs[0])))
  const standaloneSchedules = list.filter(c=>c.kind==='schedule' && (!c.source_refs.length || !fileIds.has(c.source_refs[0])))
  const standaloneShoppings = list.filter(c=>c.kind==='shopping')
  const standaloneSpendings = list.filter(c=>c.kind==='spending')
  return <>
    {list.filter(c=>c.kind==='travel').map((c,i)=><TravelCard key={'travel-'+i} data={c.data} quote={quote}/>)}
    {standaloneShoppings.map((c,idx)=>isShoppingData(c.data) ? (
      <ShoppingCard key={`shp-${idx}`} data={c.data} quote={quote}/>
    ) : null)}
    {standaloneSpendings.map((c,idx)=>isSpendingData(c.data) ? (
      <div key={`fin-${idx}`} className="mt-2.5"><SpendingCard data={c.data} quote={quote}/></div>
    ) : null)}
    {standaloneSchedules.map((c,idx)=>isScheduleData(c.data) ? (
      <div key={`sch-${idx}`} className="mt-2.5"><ScheduleCard data={c.data} quote={quote}/></div>
    ) : null)}
    {standaloneComparisons.map(c=>{
      if (!table(c.data)) return null
      const refId = c.source_refs[0]
      const chart = list.find(item=>item.kind==='chart' && item.source_refs.length===1 && item.source_refs[0]===refId)?.data
      return <div key={refId} className="apple-card mt-2.5 rounded-2xl p-3">
        <Comparison data={c.data} chart={chart} quote={quote}/>
      </div>
    })}
    {standaloneCalendars.map((c,idx)=>isCalendarData(c.data) ? (
      <div key={`cal-${idx}`} className="mt-2.5"><CalendarCard data={c.data} quote={quote}/></div>
    ) : null)}
    {files.length > 0 && result?.data.count===files.length && files.every(f=>result.source_refs.includes(f.id)) &&
      <div className="mt-2 text-xs text-black/60">已交付 {files.length} 个文件</div>}
    {files.map(file=>{
      const data = (kind:string)=>list.find(c=>c.kind===kind && c.source_refs.length===1 && c.source_refs[0]===file.id)?.data
      const comparison = data('comparison')
      const calendar = data('calendar')
      const source = library.find(a=>a.id===file.id)
      const series = source?.seriesId || file.seriesId || file.id
      const version = source?.version || file.version || 1
      const newer = (file.latestVersion || 0)>version || library.some(a=>a.seriesId===series && (a.version || 1)>version)
      return <div key={file.id} className="mt-2 space-y-2">
        {isCalendarData(calendar) && <CalendarCard data={calendar} quote={quote}/>}
        {table(comparison) && <><strong className="text-xs">{file.name}</strong>
          <Comparison data={comparison} chart={data('chart')} quote={quote}/></>}
        {(newer || version>1) && <Versions id={file.id} newer={newer}/>}
      </div>
    })}
  </>
}
