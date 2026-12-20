export type SpendingItem = {
  category: string
  label: string
  amount: number
  share: number
}

export type SpendingCardData = {
  title: string
  currency: string
  from?: string
  to?: string
  total_amount: number
  pending_amount?: number
  items: SpendingItem[]
}

const SLICE_COLORS = ['#007AFF', '#34C759', '#FF9500', '#AF52DE', '#FF3B30', '#14B8A6', '#64748B']

export function isSpendingData(data?: Record<string, unknown>): data is SpendingCardData {
  if (!data) return false
  return typeof data.total_amount === 'number' && Array.isArray(data.items) && data.items.length > 0
}

export function SpendingCard({
  data,
  quote,
}: {
  data: SpendingCardData
  quote: (text: string) => void
}) {
  const symbol = data.currency === 'USD' ? '$' : data.currency === 'EUR' ? '€' : '¥'
  const r = 36
  const circ = 2 * Math.PI * r
  const offsets = [0]
  for (const item of data.items) {
    offsets.push(offsets[offsets.length - 1] + Math.max(0, Math.min(1, item.share)) * circ)
  }

  return (
    <section aria-label="消费预算卡片" className="apple-card space-y-3 rounded-2xl p-3.5 text-xs">
      <header className="flex items-start justify-between gap-2">
        <div>
          <div className="text-[13.5px] font-semibold text-black">{data.title || '消费与预算拆分'}</div>
          {(data.from || data.to) && (
            <div className="mt-0.5 text-[11px] tabular-nums text-black/50">
              {data.from} – {data.to}
            </div>
          )}
        </div>
        <div className="text-right">
          <div className="text-[16px] font-semibold tabular-nums text-black">
            {symbol}{Number(data.total_amount || 0).toFixed(2)}
          </div>
          {!!data.pending_amount && data.pending_amount > 0 && (
            <div className="text-[10.5px] text-black/45">
              待确认 {symbol}{data.pending_amount.toFixed(2)}
            </div>
          )}
        </div>
      </header>

      <div className="flex items-center gap-4">
        <svg viewBox="0 0 96 96" className="h-24 w-24 shrink-0" aria-hidden>
          <circle cx="48" cy="48" r={r} fill="none" stroke="rgba(0,0,0,0.06)" strokeWidth="10" />
          {data.items.map((item, idx) => {
            const len = Math.max(0, Math.min(1, item.share)) * circ
            return (
              <circle
                key={`${item.category}-${idx}`}
                cx="48"
                cy="48"
                r={r}
                fill="none"
                stroke={SLICE_COLORS[idx % SLICE_COLORS.length]}
                strokeWidth="10"
                strokeDasharray={`${len} ${circ - len}`}
                strokeDashoffset={-offsets[idx]}
                transform="rotate(-90 48 48)"
              />
            )
          })}
        </svg>

        <div className="min-w-0 flex-1 space-y-1.5">
          {data.items.map((item, idx) => (
            <div key={`${item.category}-${idx}`} className="flex items-center justify-between gap-2">
              <div className="flex min-w-0 items-center gap-2">
                <span
                  aria-hidden
                  className="h-2.5 w-2.5 shrink-0 rounded-full"
                  style={{ backgroundColor: SLICE_COLORS[idx % SLICE_COLORS.length] }}
                />
                <span className="truncate text-[12px] text-black/80">{item.label}</span>
              </div>
              <div className="shrink-0 tabular-nums text-[12px]">
                <span className="font-medium text-black">
                  {symbol}{Number(item.amount || 0).toFixed(0)}
                </span>
                <span className="ml-1.5 text-[10.5px] text-black/45">
                  {Math.round((item.share || 0) * 100)}%
                </span>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="flex justify-end">
        <button
          type="button"
          className="text-[11.5px] font-medium text-blue-600"
          onClick={() => quote(`帮我调整「${data.title}」预算：`)}
        >
          调整预算拆分
        </button>
      </div>
    </section>
  )
}
