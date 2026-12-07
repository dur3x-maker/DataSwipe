import { useState } from 'react'
import { FileVideo2, Upload } from 'lucide-react'
import { api, getRole } from './api'
import type { Dataset } from './types'

export function TransitionUpload({data, reload, onReady}:{
  data:Dataset; reload:()=>Promise<unknown>; onReady:()=>void
}) {
  const demo = getRole() === 'demo'
  const [videos, setVideos] = useState<File[]>([])
  const [manifest, setManifest] = useState<File>()
  const [source, setSource] = useState<'automatic'|'manifest'>('automatic')
  const [upload, setUpload] = useState<number|null>(null)
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const processing = data.status === 'queued' || data.status === 'processing'

  async function prepare() {
    setError('')
    setSubmitting(true)
    try {
      if (videos.length) {
        setUpload(0)
        await api.upload(data.id, videos, setUpload)
        setVideos([])
        setUpload(null)
      }
      await api.processTransitions(data.id, source === 'manifest' ? manifest : undefined)
    } catch (reason) {
      setError((reason as Error).message)
    } finally {
      setUpload(null)
      await reload()
      setSubmitting(false)
    }
  }

  return <section className="upload-page">
    <p className="eyebrow">ITEM TRANSITION</p>
    <h1>{data.name}</h1>
    {data.status === 'ready' ? <>
      <p>{data.stats.total.toLocaleString()} candidates ready to label.</p>
      <button className="primary wide" onClick={onReady}>Continue labeling</button>
    </> : processing ? <>
      <h2>{data.status === 'queued' ? 'Waiting to process' : 'Preparing candidates'}</h2>
      <progress aria-label="Preparation progress" max={1} value={data.progress}/>
      <p>You can leave this page. Processing continues on the server.</p>
    </> : <>
      {!demo && <div className="segmented transition-import" aria-label="Candidate source">
        <button className={source === 'automatic' ? 'active' : ''} disabled={submitting} onClick={()=>setSource('automatic')}>Automatic</button>
        <button className={source === 'manifest' ? 'active' : ''} disabled={submitting} onClick={()=>setSource('manifest')}>Import manifest</button>
      </div>}
      {(!demo || !data.videos.length) && <label className="dropzone">
        <input type="file" accept="video/*,.mkv,.avi" multiple={!demo} disabled={submitting}
          onChange={event=>{setVideos(Array.from(event.target.files || []));setError('')}}/>
        <Upload/>
        <strong>{videos.length ? videos.map(file=>file.name).join(' · ') : demo ? 'Choose a video' : 'Choose videos'}</strong>
        <span>{demo ? 'One video · max 250 MB' : 'MP4, MOV, M4V, WebM, AVI or MKV'}</span>
      </label>}
      {data.videos.length > 0 && <div className="file-list">{data.videos.map(video=>
        <div key={video.id}><FileVideo2/><span><strong>{video.original_name}</strong></span></div>
      )}</div>}
      {source === 'manifest' ? <label className="dropzone">
        <input type="file" disabled={submitting} onChange={event=>{setManifest(event.target.files?.[0]);setError('')}}/>
        <Upload/><strong>{manifest?.name || 'Choose a JSON or CSV manifest'}</strong>
        <span>video_id must match the uploaded filename.</span>
      </label> : <p className="hint">One candidate every {data.interval_sec}s.</p>}
      {upload !== null && <div className="upload-progress">
        <i style={{width: upload * 100 + '%'}}/><span>Uploading {Math.round(upload * 100)}%</span>
      </div>}
      {(error || data.error) && <p className="error" role="alert">{error || data.error}</p>}
      <button className="primary wide" disabled={submitting || !(videos.length || data.videos.length) || (source === 'manifest' && !manifest)}
        onClick={()=>void prepare()}>{submitting ? 'Submitting…' : 'Prepare candidates'}</button>
    </>}
  </section>
}
