import { useState } from 'react'

export type CalendarCardData = {
  summary: string
  location?: string
  description?: string
  uid?: string
  sequence?: number
  day: string
  end_day?: string
  start_min: number
  duration_min: number
  total_duration_min?: number
  all_day?: boolean
  multi_day?: boolean
  recurrence?: string
  rrule?: string
  timezone?: string
}

const pad = (n: number) => String(n).padStart(2, '0')
const clock = (m: number) => `${pad(Math.floor(m / 60))}:${pad(m % 60)}`

function escapeIcs(text: string): string {
  return text.replace(/\\/g, '\\\\').replace(/\r/g, '').replace(/\n/g, '\\n').replace(/,/g, '\\,').replace(/;/g, '\\;')
}

function toUtcStamp(date: Date): string {
  return (
    date.getUTCFullYear() +
    pad(date.getUTCMonth() + 1) +
    pad(date.getUTCDate()) +
    'T' +
    pad(date.getUTCHours()) +
    pad(date.getUTCMinutes()) +
    pad(date.getUTCSeconds()) +
    'Z'
  )
}

function prettyDay(day: string): string {
  const d = new Date(`${day}T12:00:00`)
  if (Number.isNaN(d.getTime())) return day
  return d.toLocaleDateString('zh-CN', { month: 'long', day: 'numeric', weekday: 'short' })
}

export function isCalendarData(data?: Record<string, unknown>): data is CalendarCardData {
  if (!data) return false
  return (
    typeof data.summary === 'string' &&
    data.summary.length > 0 &&
    typeof data.day === 'string' &&
    /^\d{4}-\d{2}-\d{2}$/.test(data.day) &&
    typeof data.start_min === 'number' &&
    data.start_min >= 0 &&
    data.start_min < 1440 &&
    typeof data.duration_min === 'number' &&
    data.duration_min >= 1 &&
    data.start_min + data.duration_min <= 1440
  )
}

export function CalendarCard({
  data,
  quote,
}: {
  data: CalendarCardData
  quote: (text: string) => void
}) {
  const [day, setDay] = useState(data.day)
  const [at, setAt] = useState(data.start_min)
  const [mins, setMins] = useState(data.duration_min)
  const [notice, setNotice] = useState('')

  const modified = day !== data.day || at !== data.start_min || mins !== data.duration_min
  const endMin = at + mins
  const fromStr = clock(at)
  const toStr = clock(endMin % 1440)
  const maxStart = Math.max(0, 1440 - mins)
  const monthNum = Number(day.slice(5, 7))
  const dayNum = Number(day.slice(8, 10))

  const reset = () => {
    setDay(data.day)
    setAt(data.start_min)
    setMins(data.duration_min)
    setNotice('')
  }

  const updateTime = (which: 'from' | 'to', value: string) => {
    const m = value.match(/^(\d{2}):(\d{2})$/)
    if (!m) return
    const next = Number(m[1]) * 60 + Number(m[2])
    if (which === 'from') {
      if (next + mins <= 1440) {
        setAt(next)
        setNotice('')
      } else {
        setNotice('请选同一天内的有效时段')
      }
    } else {
      const targetEnd = next === 0 ? 1440 : next
      if (targetEnd > at && targetEnd <= 1440) {
        setMins(targetEnd - at)
        setNotice('')
      } else {
        setNotice('结束时间需晚于开始时间')
      }
    }
  }

  const downloadIcs = () => {
    const startDate = new Date(`${day}T${fromStr}:00`)
    const endDate = new Date(startDate.getTime() + mins * 60000)
    if (Number.isNaN(startDate.getTime()) || Number.isNaN(endDate.getTime())) {
      setNotice('时间格式无效，请重新选择')
      return
    }
    const uid = data.uid && data.uid.trim() ? data.uid.trim() : `orca-${Date.now()}@phonework.local`
    const seq = (data.sequence || 0) + (modified ? 1 : 0)
    const lines = [
      'BEGIN:VCALENDAR',
      'VERSION:2.0',
      'PRODID:-//PhoneWork//Calendar//ZH',
      'BEGIN:VEVENT',
      `UID:${escapeIcs(uid)}`,
      `DTSTAMP:${toUtcStamp(new Date())}`,
      `DTSTART:${toUtcStamp(startDate)}`,
      `DTEND:${toUtcStamp(endDate)}`,
      `SEQUENCE:${seq}`,
      `SUMMARY:${escapeIcs(data.summary)}`,
      ...(data.location ? [`LOCATION:${escapeIcs(data.location)}`] : []),
      ...(data.description ? [`DESCRIPTION:${escapeIcs(data.description)}`] : []),
      'END:VEVENT',
      'END:VCALENDAR',
      '',
    ]
    const blob = new Blob([lines.join('\r\n')], { type: 'text/calendar;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `${data.summary.replace(/[\\/:*?"<>|]+/g, '_').slice(0, 40) || 'event'}.ics`
    a.click()
    window.setTimeout(() => URL.revokeObjectURL(url), 30000)
  }

  return (
    <section
      aria-label="日程卡片"
      className={`apple-card space-y-2.5 rounded-2xl p-3 text-xs transition-colors ${
        modified ? 'ring-1.5 ring-blue-500/40' : ''
      }`}
    >
      <header className="flex items-start gap-2.5">
        <div className="flex w-11 shrink-0 flex-col items-center overflow-hidden rounded-xl border border-black/10 bg-white text-center shadow-xs">
          <span className="w-full bg-red-500 py-0.5 text-[10px] font-semibold text-white">
            {monthNum} 月
          </span>
          <strong className="py-1 text-[16px] leading-none text-black">{dayNum}</strong>
        </div>
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13.5px] font-semibold text-black">{data.summary}</div>
          <div className="mt-0.5 text-[11px] text-black/55">
            {[
              prettyDay(day).slice(-2),
              data.recurrence || null,
              data.all_day ? '全天' : data.multi_day ? '跨天' : `${mins} 分钟`,
              data.location,
            ].filter(Boolean).join(' · ')}
          </div>
        </div>
        {modified && (
          <button
            type="button"
            onClick={reset}
            className="apple-press shrink-0 rounded-full bg-black/[0.06] px-2.5 py-1 text-[11px] font-medium text-black/75"
          >
            还原
          </button>
        )}
      </header>

      <div className="flex flex-wrap items-center gap-1.5">
        <input
          type="date"
          aria-label="日程日期"
          value={day}
          onChange={(e) => {
            if (e.target.value) setDay(e.target.value)
          }}
          className="rounded-lg bg-black/[0.05] px-2 py-1 text-[11.5px] text-black outline-none"
        />
        <input
          type="time"
          aria-label="开始时间"
          value={fromStr}
          onChange={(e) => updateTime('from', e.target.value)}
          className="rounded-lg bg-black/[0.05] px-2 py-1 text-[11.5px] text-black outline-none"
        />
        <span className="text-black/40">→</span>
        <input
          type="time"
          aria-label="结束时间"
          value={toStr}
          onChange={(e) => updateTime('to', e.target.value)}
          className="rounded-lg bg-black/[0.05] px-2 py-1 text-[11.5px] text-black outline-none"
        />
      </div>

      <div className="space-y-1">
        <input
          type="range"
          aria-label="拖动改期，保留时长"
          aria-valuetext={`${fromStr} – ${toStr}`}
          min={0}
          max={maxStart}
          step={15}
          value={at}
          onChange={(e) => {
            const snapped = Math.min(maxStart, Math.round(Number(e.target.value) / 15) * 15)
            setAt(snapped)
            setNotice('')
          }}
          className="w-full accent-[#007AFF]"
        />
        <div className="flex justify-between text-[10px] text-black/40">
          <span>0 时</span>
          <span>6</span>
          <span>12</span>
          <span>18</span>
          <span>24 时</span>
        </div>
      </div>

      {(modified || notice) && (
        <output aria-live="polite" className="block text-[11px] text-amber-700">
          {notice ||
            `未提交修改 · 原定 ${prettyDay(data.day)} ${clock(data.start_min)}–${clock(
              (data.start_min + data.duration_min) % 1440,
            )}`}
        </output>
      )}

      <footer className="flex items-center justify-end gap-2 pt-0.5">
        <button
          type="button"
          onClick={() =>
            quote(
              `把「${data.summary}」` +
                (modified
                  ? `改到 ${prettyDay(day)} ${fromStr}–${toStr}，其他安排不变。请再给我一份日历文件。`
                  : '改成'),
            )
          }
          className="apple-press rounded-full bg-black/[0.06] px-3 py-1.5 text-[11.5px] font-medium text-black/80"
        >
          继续修改
        </button>
        <button
          type="button"
          onClick={downloadIcs}
          className="apple-press rounded-full bg-[#007AFF] px-3 py-1.5 text-[11.5px] font-semibold text-white"
        >
          {modified ? '下载修改版' : '下载日历'}
        </button>
      </footer>
    </section>
  )
}
