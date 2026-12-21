import { useEffect, useState } from 'react'
import type { QuickConversation } from '../types'
import { unifiedBridge } from './bridge'

export const isLocalChat = (id: string) => id.startsWith('local-')

// Keep device history separate from the server snapshot, including across pairing changes.
export function useLocalChats(openId?: string) {
  const [chats, setChats] = useState<QuickConversation[]>([])
  const [ready, setReady] = useState(false)
  const [saveError, setSaveError] = useState(false)

  useEffect(() => {
    if (!unifiedBridge.isNativeAndroid()) return
    let cancelled = false
    void unifiedBridge.localChats().then(raw => {
      if (cancelled) return
      const saved: QuickConversation[] = JSON.parse(raw || '[]')
      if (!Array.isArray(saved) || !saved.every(c => isLocalChat(c.id) && Array.isArray(c.messages))) {
        throw new Error('无效的本机对话')
      }
      setChats(current => {
        const seen = new Set(current.map(c => c.id))
        return [...current, ...saved.filter(c => !seen.has(c.id))]
      })
      setReady(true)
    }).catch(() => {
      // Never replace unreadable history with an empty list.
      if (!cancelled) setSaveError(true)
    })
    return () => { cancelled = true }
  }, [])

  useEffect(() => {
    if (!ready) return
    let live = true
    const receive = async () => {
      if (document.hidden) return
      try {
        const {items} = await unifiedBridge.focusInbox()
        if (!live || !items.length) return
        setChats(current => {
          let next = current
          for (const item of items) {
            const id = 'local-focus-' + item.pkg
            const old = next.find(chat => chat.id === id)
            if (old?.messages.some(m => m.id === item.id)) continue
            const timestamp = new Date(item.at).toLocaleString('zh-CN', {month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'})
            const message = {
              id: item.id, botId: 'bot-guide', role: 'bot' as const, timestamp, timeDivider: timestamp,
              content: item.text + '\n\n' + (item.report || '本机建议\n' + (item.advice || '请核对原消息。')),
            }
            next = [{
              id, title: item.label + ' · 主动关注', botId: 'bot-guide', pinned: true,
              focusUnread: true, dateLabel: item.text.replace(/\s+/g, ' ').slice(0, 80),
              messages: [...(old?.messages ?? []), message],
            }, ...next.filter(c => c.id !== id)]
          }
          return next
        })
      } catch { if (live) setSaveError(true) }
    }
    window.addEventListener('phonework-focus', receive)
    document.addEventListener('visibilitychange', receive)
    void receive()
    return () => {
      live = false
      window.removeEventListener('phonework-focus', receive)
      document.removeEventListener('visibilitychange', receive)
    }
  }, [ready])

  useEffect(() => {
    if (openId && chats.some(c => c.id === openId && c.focusUnread))
      setChats(prev => prev.map(c => c.id === openId ? {...c, focusUnread: false} : c))
  }, [openId, chats])

  useEffect(() => {
    if (!ready) return
    let cancelled = false
    void unifiedBridge.localChats(chats.length ? JSON.stringify(chats) : '').then(
      async () => {
        if (cancelled) return
        setSaveError(false)
        const ids = chats.filter(c => c.id.startsWith('local-focus-'))
          .flatMap(c => c.messages.slice(-50).map(m => m.id).filter(id => id.startsWith('notice-')))
        if (ids.length) await unifiedBridge.focusInbox(ids).catch(() => {})
      },
      () => { if (!cancelled) setSaveError(true) },
    )
    return () => { cancelled = true }
  }, [ready, chats])

  return { chats, setChats, saveError }
}
