const {chromium}=require('playwright')
const assert=require('node:assert/strict')
const fs=require('node:fs')
;(async()=>{
  const browser=await chromium.launch({channel:'chrome'})
  try {
    const origin='https://test.invalid'
    const template=fs.readFileSync(__dirname+'/window.js','utf8').replace('__STATION__',origin)
    const failure='<strong>Phone Bot 连接时遇到问题</strong><button>重试</button>'
    await Promise.all(['recover','draft','pair','mounted','bounded'].map(async mode=>{
      const page=await browser.newPage()
      let boots=0,reads=0
      const errors=[]
      page.on('pageerror',e=>errors.push(e.message))
      const seed=mode==='bounded'?"sessionStorage.setItem('pw.bootRetry','3');":""
      await page.addInitScript({content:seed+template})
      await page.route('**/*',route=>{
        const req=route.request()
        assert.equal(req.method(),'GET')
        if(req.url()===origin+'/grok/'){
          boots++
          const body=mode==='recover'&&boots>1?'<textarea>restored</textarea>':
            failure+({draft:'<input>',pair:'<dialog open></dialog>',mounted:'<textarea></textarea>'}[mode]||'')
          return route.fulfill({contentType:'text/html;charset=utf-8',body})
        }
        assert.equal(req.url(),origin+'/zivora-api/me')
        if(++reads===1) return route.abort()
        return route.fulfill({json:{session_id:'fixture'}})
      })
      await page.goto(origin+'/grok/')
      if(mode==='draft')await page.fill('input','keep')
      if(mode==='recover')await page.locator('textarea').waitFor({timeout:12000})
      else await page.waitForTimeout(8500)
      assert.equal(boots,mode==='recover'?2:1)
      assert.equal(reads,mode==='recover'?2:0)
      assert.deepEqual(errors,[])
      console.log('PASS',mode)
    }))
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
