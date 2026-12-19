import { useMemo, useState } from 'react'

export type ScheduleBlock = {
  day: string
  start: string
  end: string
  start_min?: number
  end_min?: number
  title: string
  category?: string
  note?: string
  conflict?: boolean
}

export type ScheduleCardData = {
  title: string
  subtitle?: string
  days?: string[]
  blocks: ScheduleBlock[]
  conflicts?: string[]
  total_hours?: number
}

const DEFAULT_DAYS = ['周一', '周二', '周三', '周四', '周五', '周六', '周日']
const SHORT_DAY: Record<string, string> = {
  周一: '一', 周二: '二', 周三: '三', 周四: '四', 周五: '五', 周六: '六', 周日: '日',
}
const CAT_COLOR: Record<string, string> = {
  课程: '#007AFF',
  科研: '#8B5CF6',
  汇报: '#F97316',
  会议: '#EC4899',
  讨论: '#EC4899',
  学习: '#3B82F6',
  休息: '#10B981',
  出行: '#14B8A6',
}

function toMin(hhmm: string): number {
  const [h, m] = String(hhmm || '0:0').split(':').map(Number)
  return (h || 0) * 60 + (m || 0)
}

export function isScheduleData(data?: Record<string, unknown>): data is ScheduleCardData {
  if (!data) return false
  return (
    typeof data.title === 'string' &&
    data.title.length > 0 &&
    Array.isArray(data.blocks) &&
    data.blocks.length > 0
  )
}

export function ScheduleCard({
  data,
  quote,
}: {
  data: ScheduleCardData
  quote: (text: string) => void
}) {
  const days = data.days?.length ? data.days : DEFAULT_DAYS
  const [activeDay, setActiveDay] = useState<string>('全部')
  const [selected, setSelected] = useState<ScheduleBlock | null>(null)

  const conflicts = useMemo(() => data.conflicts || [], [data.conflicts])
  const totalHours = useMemo(() => {
    if (typeof data.total_hours === 'number') return data.total_hours
    const mins = data.blocks.reduce((sum, b) => sum + Math.max(0, toMin(b.end) - toMin(b.start)), 0)
    return Math.round((mins / 60) * 10) / 10
  }, [data.blocks, data.total_hours])

  const shown = useMemo(() => {
    const list = activeDay === '全部' ? data.blocks : data.blocks.filter((b) => b.day === activeDay)
    return [...list].sort(
      (a, b) => days.indexOf(a.day) - days.indexOf(b.day) || toMin(a.start) - toMin(b.start),
    )
  }, [activeDay, data.blocks, days])

  return (
    <section
      aria-label="周日程卡片"
      className="apple-card space-y-2.5 rounded-2xl p-3 text-xs"
    >
      <header className="flex items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="truncate text-[13.5px] font-semibold text-black">{data.title}</div>
          {data.subtitle && (
            <div className="mt-0.5 text-[11px] text-black/55">{data.subtitle}</div>
          )}
        </div>
        <span className="shrink-0 rounded-full bg-black/[0.06] px-2 py-0.5 text-[11px] tabular-nums text-black/65">
          {data.blocks.length} 项 · {totalHours}h
        </span>
      </header>

      {conflicts.length > 0 && (
        <div
          role="alert"
          className="rounded-xl border border-red-500/25 bg-red-500/10 px-2.5 py-1.5 text-[11.5px] text-red-700"
        >
          检测到时间冲突：{conflicts.join('；')}
        </div>
      )}

      <div className="flex items-center gap-1 overflow-x-auto pb-0.5" role="tablist">
        {['全部', ...days].map((d) => {
          const count = d === '全部' ? data.blocks.length : data.blocks.filter((b) => b.day === d).length
          const active = activeDay === d
          return (
            <button
              key={d}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setActiveDay(d)}
              className={`shrink-0 rounded-full px-2.5 py-1 text-[11.5px] font-medium transition-colors ${
                active
                  ? 'bg-black text-white'
                  : count > 0
                    ? 'bg-black/[0.06] text-black/75'
                    : 'bg-transparent text-black/30'
              }`}
            >
              {d === '全部' ? '全部' : `${SHORT_DAY[d] || d}${count > 0 ? '·' : ''}`}
            </button>
          )
        })}
      </div>

      <div className="space-y-1.5">
        {shown.length === 0 ? (
          <div className="py-4 text-center text-[11.5px] text-black/40">这一天暂无安排</div>
        ) : (
          shown.map((b, i) => {
            const color = b.conflict ? '#EF4444' : CAT_COLOR[b.category || ''] || '#007AFF'
            const isSel = selected === b
            return (
              <button
                key={`${b.day}-${b.start}-${b.title}-${i}`}
                type="button"
                onClick={() => setSelected(isSel ? null : b)}
                className={`flex w-full items-center gap-2.5 rounded-xl border px-2.5 py-2 text-left transition-colors ${
                  b.conflict
                    ? 'border-red-500/35 bg-red-500/[0.06]'
                    : isSel
                      ? 'border-blue-500/40 bg-blue-500/[0.06]'
                      : 'border-black/[0.06] bg-black/[0.025]'
                }`}
              >
                <span
                  aria-hidden
                  className="h-7 w-[3px] shrink-0 rounded-full"
                  style={{ backgroundColor: color }}
                />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-[12.5px] font-medium text-black">{b.title}</div>
                  <div className="mt-0.5 truncate text-[11px] tabular-nums text-black/55">
                    {[activeDay === '全部' ? b.day : null, `${b.start}–${b.end}`, b.note]
                      .filter(Boolean)
                      .join(' · ')}
                  </div>
                </div>
                <span
                  className="shrink-0 rounded-full px-2 py-0.5 text-[10.5px] font-medium"
                  style={{ color, backgroundColor: `${color}18` }}
                >
                  {b.conflict ? '冲突' : b.category || '日程'}
                </span>
              </button>
            )
          })
        )}
      </div>

      <div className="flex items-center justify-end gap-3 pt-0.5">
        {selected ? (
          <button
            type="button"
            className="text-[11.5px] font-medium text-blue-600"
            onClick={() =>
              quote(
                `把「${selected.title}」（${selected.day} ${selected.start}–${selected.end}）调整到`,
              )
            }
          >
            调整「{selected.title}」
          </button>
        ) : (
          <button
            type="button"
            className="text-[11.5px] font-medium text-blue-600"
            onClick={() => quote(`基于「${data.title}」，帮我`)}
          >
            引用并修改此日程表
          </button>
        )}
      </div>
    </section>
  )
}
