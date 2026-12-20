// Synthetic component checks. Pass the private build's motion directory.
const {chromium}=require('playwright')
const fs=require('node:fs')
const path=require('node:path')
const assert=require('node:assert/strict')
async function run(){
  const vite=await import('vite')
  const {output}=await vite.build({logLevel:'error',plugins:[{name:'smoke',resolveId:id=>id==='smoke.js'?id:null,
    load:id=>id==='smoke.js'?`
    import '/src/index.css'
    import {createRoot} from 'react-dom/client'
    import {createElement as h} from 'react'
    import {BotAvatar} from '/src/components/BotAvatar.tsx'
    import {LookPicker} from '/src/components/OceanAvatar.tsx'
    import Cards from '/src/components/ResultCards.tsx'
    import {FrameCrop} from '/src/components/FrameCrop.tsx'
    window.fixture={createRoot,h,BotAvatar,LookPicker,Cards,FrameCrop}
    `:null}],build:{write:false,rollupOptions:{input:'smoke.js'}}})
  const browser=await chromium.launch({channel:'chrome'})
  try{
    const page=await browser.newPage({viewport:{width:390,height:820}})
    page.setDefaultTimeout(5500)
    page.on('pageerror',e=>console.log(e.message))
    page.on('console',m=>{if(m.type()==='error')console.log(m.text().slice(0,200))})
    let uploads=0
    await page.route('**/*',r=>{
      const u=new URL(r.request().url())
      if(r.request().method()==='POST')uploads++
      if(u.pathname==='/')return r.fulfill({contentType:'text/html',body:'<div id="root"></div>'})
      if(u.pathname.startsWith('/motion/') && process.env.PW_OFFLINE_MOTION){
        return r.fulfill({contentType:'application/javascript',
          body:fs.readFileSync(path.join(process.argv[2],path.basename(u.pathname)))})
      }
      if(u.origin==='http://127.0.0.1:18955')return r.continue()
      if(u.pathname.startsWith('/api/motion/') && process.env.PW_OFFLINE_MOTION)return r.abort()
      if(u.pathname.startsWith('/api/motion/'))return r.fulfill({contentType:'application/javascript',
        headers:{'Access-Control-Allow-Origin':'*'},body:fs.readFileSync(path.join(process.argv[2],path.basename(u.pathname)),'utf8')
          .replace('canvas.clientWidth * devicePixelRatio','canvas.clientWidth * Math.min(2,devicePixelRatio)')})
      if(u.pathname.endsWith('/versions'))return r.fulfill({headers:{'Access-Control-Allow-Origin':'*'},
        json:{artifacts:[{id:'b',series_id:'a',version:2},{id:'a',series_id:'a',version:1}]}})
      return r.abort()
    })
    await page.goto('http://127.0.0.1:18955/')
    await page.evaluate(async()=>{
      localStorage.setItem('grokbot_cloud_url_v1','https://fixture.example')
    })
    await page.addStyleTag({content:output.find(i=>i.fileName.endsWith('.css')).source})
    await page.addScriptTag({content:output.find(i=>i.isEntry).code,type:'module'})
    await page.waitForFunction(()=>!!window.fixture)
    await page.evaluate(()=>{
      const {createRoot,h,BotAvatar,LookPicker,Cards,FrameCrop}=window.fixture
      const root=createRoot(document.querySelector('#root'))
      root.render(h(LookPicker,{look:{avatar_id:'mini',body_color:'#000000',eye_color:'#ffffff'},change:()=>{}}))
      window.list=()=>root.render(h('div',{},Array.from({length:30},(_,i)=>{
        const a=ZivoraSpec.all[i%21]
        return h('div',{key:i,style:{height:'96px'}},h(BotAvatar,{shape:'circle',color:'#123456',
          appearance:{...ZivoraSpec.defaultLook(a.id),energy:.8},motion:'working'}))
      })))
      window.show=(state)=>root.render(h('div',{key:state},ZivoraSpec.all.map(a=>h(BotAvatar,{key:a.id,shape:'circle',
        color:'#123456',appearance:{...ZivoraSpec.defaultLook(a.id),energy:.8},motion:state}))))
      const card=(kind,data)=>({kind,data,source_refs:['a'],schema_version:1})
      window.cards=()=>root.render(h(Cards,{files:[{id:'a',name:'test.csv'}],library:[{id:'b',seriesId:'a',version:2}],quote:t=>window.quote=t,cards:[
        card('comparison',{columns:['城市','金额','年份'],rows:[['甲','-2','2026'],['乙','4','2026']],units:['','','']}),
        card('chart',{column:1,values:[-2,4],labels:['甲','乙']})]}))
      const frame=document.createElement('canvas')
      frame.width=780
      frame.height=400
      window.crop=()=>root.render(h(FrameCrop,{frame,cancel:()=>root.render(null),attach:async file=>{
        const bmp=await createImageBitmap(file)
        window.size=[bmp.width,bmp.height]
      }}))
    })
    await page.waitForFunction(()=>document.querySelectorAll('[data-motion-id]').length===21)
    for(const state of ['sleep','idle','listening','thinking','working','waiting','blocked','done']){
      await page.evaluate(s=>window.show(s),state)
      await page.waitForFunction(()=>[...document.querySelectorAll('canvas')].filter(c=>c.style.opacity==='1').length===21)
    }
    if(process.env.PW_SOAK){
      await page.evaluate(()=>{
        const player=ZivoraMotion.player
        window.framesDrawn=new Map()
        ZivoraMotion.player=(el,...args)=>{
          const draw=player(el,...args)
          return (t,...args)=>{
            if(window.capture) framesDrawn.set(t,(framesDrawn.get(t)||0)+1)
            return draw(t,...args)
          }
        }
        window.list()
      })
      await page.waitForFunction(()=>document.querySelectorAll('canvas').length===30)
      const end=Date.now()+300000
      let samples=0,peak=0
      while(Date.now()<end){
        await page.evaluate(i=>{window.capture=false;scrollTo(0,(i*157)%2150)},samples)
        await page.waitForTimeout(300)
        await page.evaluate(()=>{framesDrawn.clear();window.capture=true})
        await page.waitForTimeout(700)
        const [count,n]=await page.evaluate(()=>[document.querySelectorAll('canvas').length,Math.max(0,...framesDrawn.values())])
        assert.equal(count,30)
        assert.ok(n<=3)
        peak=Math.max(n,peak)
        samples++
      }
      assert.ok(peak>0)
      await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'))})
      await page.waitForTimeout(200)
      await page.evaluate(()=>framesDrawn.clear())
      await page.waitForTimeout(700)
      assert.equal(await page.evaluate(()=>framesDrawn.size),0)
      await page.evaluate(()=>{delete document.hidden;document.dispatchEvent(new Event('visibilitychange'));scrollTo(0,0)})
      console.log('PASS list soak',samples,peak)
    }
    const click=t=>page.getByText(t,{exact:true}).first().click()
    await page.evaluate(()=>window.cards())
    await page.waitForFunction(()=>!document.querySelector('canvas'))
    await click('只看差异')
    assert.equal(await page.getByText('年份').count(),0)
    await click('查看图表')
    await click('乙')
    await click('引用「乙」到输入框')
    assert.match(await page.evaluate(()=>window.quote),/金额 4/)
    await click('折线图')
    await page.locator('polyline').waitFor()
    await click('已有新版')
    await page.getByText(/v2.*最新/).waitFor()
    await page.evaluate(()=>window.crop())
    await click('取消')
    await page.evaluate(()=>window.crop())
    const box=await page.locator('canvas').boundingBox()
    await page.mouse.move(box.x+180,box.y+130)
    await page.mouse.down()
    await page.mouse.move(box.x+80,box.y+30)
    await page.mouse.up()
    await click('加入附件')
    await page.waitForFunction(()=>!!window.size)
    assert.deepEqual(await page.evaluate(()=>window.size),[200,200])
    assert.equal(uploads,0)
    await page.route('**/api/motion/**', r=>r.abort())
    await page.evaluate(()=>localStorage.removeItem('grokbot_cloud_url_v1'))
    await page.reload()
    await page.addScriptTag({content:output.find(i=>i.isEntry).code,type:'module'})
    await page.waitForFunction(()=>!!window.fixture)
    await page.evaluate(()=>{
      const {createRoot,h,BotAvatar,LookPicker,Cards,FrameCrop}=window.fixture
      const root=createRoot(document.querySelector('#root'))
      root.render(h(LookPicker,{look:{avatar_id:'mini',body_color:'#000000',eye_color:'#ffffff'},change:()=>{}}))
    })
    await page.waitForFunction(()=>document.querySelectorAll('[data-motion-id]').length===21)
    console.log('PASS 21 x 8, comparison, quote, versions, frozen reverse crop and zero uploads')
  } finally {await browser.close()}
}
run().catch(e=>{console.error(e);process.exit(1)})
