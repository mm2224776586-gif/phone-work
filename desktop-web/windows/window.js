(() => {
  if (location.origin !== '__STATION__' ||
      !location.pathname.startsWith('/grok/') || window !== top) return
  // Only recover a failed first screen. Never reload a mounted chat or replay a write.
  const bootRetry = 'pw.bootRetry'
  const previous = Number(sessionStorage.getItem(bootRetry)) || 0
  let stopped = false
  function stopRecovery() {
    stopped = true
    sessionStorage.removeItem(bootRetry)
  }
  document.addEventListener('input', stopRecovery, {once:true, capture:true})
  document.addEventListener('DOMContentLoaded', () => {
    const mounted = () => document.querySelector('[aria-label="查看对话详情"],dialog[open],textarea,[contenteditable="true"]')
    const failed = () => !mounted() && (document.getElementById('z-connection') ||
      (document.body.innerText.includes('Phone Bot 连接时遇到问题') &&
        [...document.querySelectorAll('button')].some(b=>b.innerText.trim()==='重试')))
    let delay = 2000
    async function recover() {
      if (stopped || mounted()) return stopRecovery()
      if (previous >= 3) return
      if (failed()) {
        try {
          const response = await fetch('/zivora-api/me', {
            cache:'no-store',redirect:'error',signal:AbortSignal.timeout(6000)
          })
          if (response.status===401 || (response.ok && (await response.json()).session_id)) {
            if (!stopped && failed()) {
              sessionStorage.setItem(bootRetry,String(previous+1))
              location.reload()
            }
            return
          }
        } catch { /* A network change can interrupt the read-only probe. */ }
        delay = Math.min(30000,delay*2)
      }
      if (!stopped && (performance.now()<90000 || failed())) setTimeout(recover,delay)
    }
    setTimeout(recover,2000*(previous+1))
  }, {once:true})
  window.chrome?.webview?.addEventListener('message', ({data}) => {
    if (data === 'link-closed') document.documentElement.classList.remove('pw-link')
    if (data === 'link-open') {
      document.querySelector('.sand-file-viewer__header [aria-label="关闭预览"]')?.click()
      document.documentElement.classList.add('pw-link')
    }
  })
  document.addEventListener('click', e => {
    if (!e.isTrusted) return
    const a = e.target.closest?.('a[href]')
    if (!a || a.hasAttribute('download') || !/^https?:$/.test(a.protocol) ||
        a.origin === location.origin || !window.chrome?.webview) return
    e.preventDefault()
    e.stopImmediatePropagation()
    window.chrome.webview.postMessage('link:'+a.href)
  }, true)
  document.addEventListener('DOMContentLoaded', () => {
    new MutationObserver(() => {
      if (document.documentElement.classList.contains('pw-link') && document.querySelector('.sand-file-viewer__panel')) {
        document.documentElement.classList.remove('pw-link')
        window.chrome?.webview?.postMessage('close-link')
      }
    }).observe(document.body,{childList:true,subtree:true})
  },{once:true})
  // Keep the pinned renderer and its file permissions; dock only its preview portal.
  document.addEventListener('DOMContentLoaded', () => {
    const css = document.createElement('style')
    css.textContent = `
      @media (min-width: 840px) {
        :is(html.pw-link #root,#root:has(.sand-file-viewer__panel)) {
          --pw-preview: min(46vw, calc(100vw - 460px));
          width: calc(100% - var(--pw-preview)) !important;
        }
        :is(html.pw-link #root,#root:has(.sand-file-viewer__panel)) > :has(> [data-shell-region="main"]) {grid-template-columns:280px minmax(0,1fr) 0!important}
        :is(html.pw-link #root,#root:has(.sand-file-viewer__panel)) #sand-conversation-details { display:none!important }
        #root [role="dialog"]:has(> .sand-file-viewer__panel) {
          position:fixed!important; inset:0 0 0 auto!important;
          width:var(--pw-preview)!important; height:100dvh!important;
          padding:0!important; background:transparent!important; backdrop-filter:none!important;
          border-left:1px solid #8884; box-sizing:border-box;
        }
        #root .sand-file-viewer__panel {
          width:100%!important; height:100%!important; max-width:none!important; max-height:none!important;
          min-width:0!important; border-radius:0!important; box-shadow:none!important;
        }
        #root .sand-file-viewer__header { -webkit-app-region:drag; padding-right:156px!important; min-height:52px!important }
        #root .sand-file-viewer__header :is(button,select,input) { -webkit-app-region:no-drag }
      }
      @media (min-width:840px) and (max-width:1399px) {
        :is(html.pw-link #root,#root:has(.sand-file-viewer__panel)) > :has(> [data-shell-region="main"]) { grid-template-columns:0 minmax(0,1fr) 0!important }
        :is(html.pw-link #root,#root:has(.sand-file-viewer__panel)) [data-shell-region="main"] {grid-column:2!important}
        :is(html.pw-link #root,#root:has(.sand-file-viewer__panel)) [data-shell-region="sidebar"] {display:none!important}
      }`
    document.head.append(css)
  }, {once:true})
  const actions = new Map([
    ['最小化窗口','min'], ['最大化窗口','zoom'], ['还原窗口','zoom'], ['关闭窗口','close']
  ])
  document.addEventListener('click', e => {
    const button = e.target.closest('button')
    const action = actions.get(button?.getAttribute('aria-label') || button?.title)
    if (!e.isTrusted) return
    const tab = e.target.closest('[role="tab"]')
    if (tab && ['详情','资料库','电脑'].includes(tab.textContent.trim()))
      localStorage.setItem('pw.desktop.tab', tab.textContent.trim())
    if (button?.getAttribute('aria-label') === '查看对话详情')
      localStorage.setItem('pw.desktop.panel','open')
    if (button?.getAttribute('aria-label') === '关闭' && button.closest('[aria-label="对话详情"]'))
      localStorage.setItem('pw.desktop.panel','closed')
    if (!action) return
    e.preventDefault()
    e.stopImmediatePropagation()
    window.chrome.webview.postMessage(action)
  }, true)
  // Use the original chat header and panel, without replacing or cloning their DOM.
  document.addEventListener('DOMContentLoaded', () => {
    if (innerWidth < 1120 || localStorage.getItem('pw.desktop.panel') === 'closed') return
    let opened = false
    const observer = new MutationObserver(() => {
      const header = document.querySelector('[aria-label="查看对话详情"]')
      if (!header || !document.querySelector('[data-shell-region="main"]')) return
      const tabs = [...document.querySelectorAll('[role="tab"]')]
      const library = tabs.find(t => t.textContent.trim() === '资料库')
      if (library) {
        observer.disconnect()
        // Do not initiate a screen connection automatically.
        if (localStorage.getItem('pw.desktop.tab') !== '详情' && library.getAttribute('aria-selected') !== 'true')
          library.click()
      } else if (!opened) {
        opened = true
        if (header.getAttribute('aria-expanded') !== 'true') header.click()
      }
    })
    observer.observe(document.body,{childList:true,subtree:true})
    setTimeout(()=>observer.disconnect(),30000)
  })
})()
