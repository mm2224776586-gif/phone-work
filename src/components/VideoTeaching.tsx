import { useEffect, useRef, useState } from 'react'
import { Film } from 'lucide-react'
import { unifiedBridge, type PhoneLesson } from '../services/bridge'

function seek(video: HTMLVideoElement, seconds: number) {
  return new Promise<void>((resolve, reject) => {
    const finish = (ok: boolean) => {
      window.clearTimeout(timer)
      video.onseeked = null
      if (ok) resolve()
      else reject(new Error('视频解码失败，请改用较短的 MP4 录屏'))
    }
    const timer = window.setTimeout(() => finish(false), 6000)
    video.onseeked = () => finish(true)
    video.currentTime = seconds
  })
}

async function sample(video: HTMLVideoElement) {
  video.pause()
  const duration = video.duration
  if (!video.videoWidth || !Number.isFinite(duration) || duration <= 0 || duration > 60)
    throw new Error('请选取 60 秒内的可播放视频')
  const canvas = document.createElement('canvas')
  const ratio = Math.min(1, 800 / Math.max(video.videoWidth, video.videoHeight))
  canvas.width = Math.round(video.videoWidth * ratio)
  canvas.height = Math.round(video.videoHeight * ratio)
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('设备无法提取视频画面')
  const count = Math.min(24, Math.max(3, Math.ceil(duration * 3)))
  const frames: string[] = []
  for (let i = 0; i < count; i++) {
    await seek(video, (i + 0.5) * duration / count)
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height)
    frames.push(canvas.toDataURL('image/jpeg', 0.76))
  }
  return frames
}

type Props = {
  pkg: string
  visionModel: string
  onDraft: (lesson: PhoneLesson) => void
  setBusy: (op: string) => void
}

export function VideoTeaching({ pkg, visionModel, onDraft, setBusy }: Props) {
  const ref = useRef<HTMLVideoElement>(null)
  const [url, setUrl] = useState('')
  const [manual, setManual] = useState('')
  const [visual, setVisual] = useState(false)
  const [transcript, setTranscript] = useState('')
  const [model, setModel] = useState(visionModel)
  const [message, setMessage] = useState('')
  const [frames, setFrames] = useState<string[]>([])
  useEffect(() => () => { if (url) URL.revokeObjectURL(url) }, [url])

  async function makeDraft() {
    setBusy('manual')
    try {
      const labels = manual.split('\n').map(s => s.trim()).filter(Boolean)
      const result = await unifiedBridge.teaching({ op: 'manualVideo', pkg, labels })
      if (result.draft) onDraft(result.draft)
    } catch (e) {
      setMessage(e instanceof Error ? e.message : '请核对按钮名称')
    } finally { setBusy('') }
  }

  async function analyze() {
    if (!ref.current || !pkg) return
    setBusy('video')
    try {
      if (!frames.length) {
        setMessage('正在本机提取画面…')
        setFrames(await sample(ref.current))
        setMessage('')
      } else if (!visual && !transcript) {
        setMessage('正在本机识别画面文字…')
        setTranscript((await unifiedBridge.recognizeLesson(frames)).text)
        setMessage('')
      } else {
        setMessage('正在识别操作顺序…')
        onDraft((await unifiedBridge.videoLesson(pkg, visual ? frames : [], model.trim(), visual ? '' : transcript)).draft)
      }
    } catch (e) {
      setMessage(e instanceof Error ? e.message : '分析失败，请检查模型配置')
    } finally { setBusy('') }
  }

  return <div className="space-y-2">
    <label className={'inline-flex items-center gap-1.5 rounded-full bg-white px-4 py-2 font-semibold text-[#5856D6] ' + (!pkg ? 'opacity-40' : '')}>
      <Film size={15} />导入教学视频
      <input type="file" accept="video/*" className="sr-only" disabled={!pkg} onChange={e => {
        const file = e.target.files?.[0]
        if (!file) return
        setManual('')
        setTranscript('')
        setFrames([])
        setMessage('')
        setUrl(URL.createObjectURL(file))
        e.target.value = ''
      }} />
    </label>
    {url && <>
      <video ref={ref} src={url} muted playsInline controls preload="auto" className="max-h-52 w-full rounded-xl bg-black"
        onError={() => setMessage('无法打开视频，请使用 MP4 录屏')} />
      <p className="text-xs leading-relaxed text-black/65">建议开启系统录屏的触点显示，时长不超过 60 秒。默认只发送核对后的文字，不发送视频或音频。请排除个人资料、密码及凭证画面。</p>
      {!!frames.length && <>
        <div className="flex gap-2 overflow-x-auto">{frames.map((src, i) =>
          <img key={i} src={src} alt={'画面 ' + (i + 1)} className="h-32 shrink-0 rounded-lg" />)}</div>
        <label className="flex gap-2"><input type="checkbox" checked={visual} onChange={e => { setVisual(e.target.checked); setMessage('') }} />直接发送预览帧给视觉模型</label>
        {!visual && transcript && <label className="block">核对识别文字，删去隐私或修正错字
          <textarea className="block w-full rounded-lg bg-white p-2" rows={5} value={transcript} onChange={e => setTranscript(e.target.value)} />
        </label>}
        {visual && <label className="block">手机 L2 接口使用的视觉模型
          <input className="mt-1 block w-full rounded-lg bg-white p-2" value={model} onChange={e => setModel(e.target.value)} />
        </label>}
      </>}
      {!!frames.length && <details>
        <summary className="font-medium text-[#5856D6]">识别不全？手动填写点击步骤</summary>
        <p className="my-2 text-xs">每行一个按钮原文。请在权限或通知开关前结束，最后一步本人操作。此方式不发送数据。</p>
        <textarea className="block w-full rounded-lg p-2" aria-label="点击步骤" rows={4} placeholder={'应用\n应用管理\n爱奇艺\n通知管理'} value={manual} onChange={e => setManual(e.target.value)} />
        <button type="button" disabled={!manual.trim()} className="py-2 font-semibold disabled:opacity-40" onClick={() => void makeDraft()}>生成本机草稿</button>
      </details>}
      {message && <p role="status">{message}</p>}
      <div className="flex items-center gap-3">
        <button type="button" className="rounded-full bg-black px-3 py-2 text-white" disabled={!pkg || (!!frames.length && visual && !model.trim())}
          onClick={() => void analyze()}>{!frames.length ? '本机提取并预览' : visual ? '同意发送 ' + frames.length + ' 帧给 AI 学习' : transcript ? '发送文字给 AI 学习' : '本机识别文字'}</button>
        <button type="button" onClick={() => { setUrl(''); setFrames([]); setMessage('') }}>取消</button>
      </div>
    </>}
  </div>
}
