export type ShoppingItem = {
  title: string
  price: number
  currency?: string
  merchant?: string
  url?: string
  image?: string
}

export type ShoppingCardData = {
  query?: string
  max_price?: number | null
  items: ShoppingItem[]
}

export function isShoppingData(data?: Record<string, unknown>): data is ShoppingCardData {
  if (!data) return false
  return Array.isArray(data.items) && data.items.length > 0
}

export function ShoppingCard({
  data,
  quote,
}: {
  data: ShoppingCardData
  quote: (text: string) => void
}) {
  return (
    <section aria-label="商品对比卡片" className="mt-2.5 space-y-2 text-xs">
      <div className="flex items-center justify-between px-0.5 text-[11.5px] text-black/55">
        <span>
          实查商品{data.query ? ` · ${data.query}` : ''}
          {data.max_price ? `（≤ ¥${data.max_price}）` : ''}
        </span>
        <span className="tabular-nums">{data.items.length} 款</span>
      </div>
      <div className="flex gap-2.5 overflow-x-auto pb-1">
        {data.items.map((item, idx) => (
          <div
            key={`${item.url || item.title}-${idx}`}
            className="apple-card flex w-[176px] shrink-0 flex-col overflow-hidden rounded-2xl"
          >
            <div className="relative h-[120px] w-full bg-black/[0.04]">
              {item.image ? (
                <img
                  src={item.image}
                  alt={item.title}
                  loading="lazy"
                  referrerPolicy="no-referrer"
                  className="h-full w-full object-contain p-2"
                />
              ) : (
                <div className="flex h-full items-center justify-center text-[11px] text-black/30">
                  暂无图片
                </div>
              )}
              {idx === 0 && (
                <span className="absolute left-2 top-2 rounded-full bg-black/80 px-2 py-0.5 text-[10px] font-medium text-white">
                  实价推荐
                </span>
              )}
            </div>
            <div className="flex flex-1 flex-col gap-1.5 p-2.5">
              <div className="line-clamp-2 text-[12px] font-medium leading-[1.35] text-black">
                {item.title}
              </div>
              <div className="mt-auto space-y-1">
                <div className="text-[14px] font-semibold tabular-nums text-black">
                  ¥{Number(item.price || 0).toFixed(2)}
                </div>
                <div className="truncate text-[10.5px] text-black/50">
                  {item.merchant || '苏宁易购'}
                </div>
                <div className="flex items-center justify-between gap-1 pt-0.5">
                  {item.url ? (
                    <a
                      href={item.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="rounded-full bg-black px-2.5 py-1 text-[10.5px] font-medium text-white"
                    >
                      查看详情
                    </a>
                  ) : <span />}
                  <button
                    type="button"
                    onClick={() => quote(`我想进一步了解「${item.title}」（¥${item.price}）`)}
                    className="text-[10.5px] font-medium text-blue-600"
                  >
                    追问
                  </button>
                </div>
              </div>
            </div>
          </div>
        ))}
      </div>
    </section>
  )
}
