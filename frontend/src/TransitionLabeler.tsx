import { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowLeft, Check, Clock3, Download, Play, RotateCcw, X } from 'lucide-react'
import { api, download, getRole, transitionImage, transitionPlayback } from './api'
import { Countdown } from './PreferenceLabeler'
import { SwipeChoiceCard, type DecisionRequest } from './SwipeChoiceCard'
import type { Dataset, TransitionCard, TransitionLabel } from './types'

type Pending = {cardId:string; label:TransitionLabel; refined_ms:number|null; actionId:string}
type BoundaryStatus = 'draft' | 'pending' | 'saved'
const labelName:Record<TransitionLabel,string> = {
  NEW_ITEM:'New item', SAME_ITEM:'Same item', NO_PRODUCT:'No product',
  UNCERTAIN:'Uncertain', SKIP:'Skipped', UNLABELED:'Unlabeled',
}

function time(ms:number) {
  const seconds = Math.floor(ms / 1000)
  return [Math.floor(seconds / 60), seconds % 60].map(n=>String(n).padStart(2, '0')).join(':') +
    '.' + String(ms % 1000).padStart(3, '0')
}

function ContextFrames({item,datasetId,side}:{item:TransitionCard;datasetId:string;side:'before'|'after'}) {
  return <section aria-label={side}>
    <h3>{side}</h3>
    <div className="context-frames">{item[side].map(frame=><figure key={frame.path}>
      <img draggable={false} src={transitionImage(datasetId,frame.path)} alt={'Frame at ' + time(frame.timestamp_ms)}/>
      <figcaption>{time(frame.timestamp_ms)}</figcaption>
    </figure>)}</div>
    {item[side].length === 0 && <p className="hint">No frames on this side</p>}
  </section>
}

function ContextCard({item,datasetId,refined,boundaryStatus}:{
  item:TransitionCard;datasetId:string;refined:number|null;boundaryStatus:BoundaryStatus
}) {
  return <div className="transition-content">
    <div className="transition-meta">
      {refined !== null && <span className="transition-boundary">
        <Check aria-hidden="true" size={14}/>Boundary {time(refined)} · {boundaryStatus==='saved'?'Saved':'On this device'}
      </span>}
      <span className="transition-label">{labelName[item.label]}</span>
    </div>
    <ContextFrames item={item} datasetId={datasetId} side="before"/>
    <div className="transition-divider">
      <strong>{time(item.candidate_ms)}</strong>
      <span>Did the item change?</span>
    </div>
    <ContextFrames item={item} datasetId={datasetId} side="after"/>
    {item.transcript && <p className="transition-transcript">{item.transcript}</p>}
  </div>
}

function ClipPlayer({item,datasetId,refined,boundaryStatus,onChange,onClose}:{
  item:TransitionCard;datasetId:string;refined:number|null;boundaryStatus:BoundaryStatus
  onChange:(ms:number|null)=>void;onClose:()=>void
}) {
  const video = useRef<HTMLVideoElement>(null)
  const [position,setPosition] = useState(item.clip_start_ms)
  const [ready,setReady] = useState(false)
  const [playing,setPlaying] = useState(false)
  const [error,setError] = useState('')
  const end = item.clip_end_ms - 1
  const seek = (ms:number) => {
    if (video.current) video.current.currentTime = ms / 1000
    setPosition(ms)
  }
  useEffect(()=>{
    if (!playing) return
    let frame = 0
    const update = () => {
      const element = video.current
      if (!element) return
      const ms = Math.round(element.currentTime * 1000)
      if (ms >= end) {
        element.pause()
        seek(end)
      } else {
        setPosition(ms)
        frame = requestAnimationFrame(update)
      }
    }
    frame = requestAnimationFrame(update)
    return ()=>cancelAnimationFrame(frame)
  },[playing,end])

  async function togglePlay() {
    const element = video.current
    if (!element) return
    if (!element.paused) {element.pause();return}
    if (position >= end) seek(item.clip_start_ms)
    try {await element.play()} catch {setError('Could not play this clip.')}
  }

  return <div className="completion-backdrop" onClick={onClose}>
    <section className="completion-modal transition-player" role="dialog" aria-modal="true" aria-labelledby="clip-name"
      onClick={event=>event.stopPropagation()}>
      <button className="completion-close" onClick={onClose} aria-label="Close clip"><X/></button>
      <h2 id="clip-name">Review transition</h2>
      <video ref={video} playsInline preload="metadata" src={transitionPlayback(datasetId,item.video_id)}
        onLoadedMetadata={()=>{seek(item.clip_start_ms);setReady(true)}}
        onPlay={()=>setPlaying(true)} onPause={()=>setPlaying(false)}
        onError={()=>setError('Video unavailable. Check your connection and try again.')}/>
      <div className="clip-controls">
        <button className="secondary" disabled={!ready||!!error} onClick={()=>void togglePlay()}>{playing?'Pause':'Play'}</button>
        <input aria-label="Clip timeline" type="range" min={item.clip_start_ms} max={end} step={1} value={position}
          disabled={!ready||!!error} onChange={event=>{video.current?.pause();seek(Number(event.target.value))}}/>
        <output>{time(position)}</output>
      </div>
      <div className="clip-boundary">
        <span>Candidate {time(item.candidate_ms)}</span>
        <div role="status">
          {refined !== null && <>
            <strong className="transition-boundary"><Check aria-hidden="true" size={16}/>Boundary set · {time(refined)}</strong>
            <span>{boundaryStatus==='saved'?'Saved to server':boundaryStatus==='pending'
              ? 'On this device · awaiting sync' : 'On this device · saves with New item'}</span>
          </>}
        </div>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      <div className="clip-controls">
        <button className="primary" disabled={!ready||!!error} onClick={()=>{
          video.current?.pause()
          onChange(Math.min(end, Math.max(item.clip_start_ms, Math.round((video.current?.currentTime ?? position / 1000) * 1000))))
        }}>Set boundary</button>
        <button className="secondary" disabled={refined === null} onClick={()=>onChange(null)}>Reset</button>
      </div>
    </section>
  </div>
}

function CandidateStrip({items,index,onPick}:{items:TransitionCard[];index:number;onPick:(index:number)=>void}) {
  const ref = useRef<HTMLDivElement>(null)
  const [start,setStart] = useState(0)
  const stride = 88
  useEffect(()=>{
    const el = ref.current
    if (!el) return
    const left = Math.max(0,index*stride - el.clientWidth/2 + stride/2)
    if (Math.abs(el.scrollLeft - left) > stride) el.scrollLeft = left
  },[index])
  return <div className="pair-strip" ref={ref} aria-label="Candidate history"
    onScroll={event=>setStart(Math.max(0,Math.floor(event.currentTarget.scrollLeft/stride)-3))}>
    <div className="pair-spacer" style={{width:items.length*stride}}>
      {items.slice(start,start+18).map((item,offset)=><button key={item.id} style={{left:(start+offset)*stride}}
        className={'pair-chip transition-chip ' + (start+offset===index?'current':'')}
        aria-current={start+offset===index} onClick={()=>onPick(start+offset)}>
        <span>{time(item.candidate_ms)}</span><b>{labelName[item.label]}</b>
      </button>)}
    </div>
  </div>
}

export function TransitionLabeler({datasetId,onBack}:{datasetId:string;onBack:()=>void}) {
  const [dataset,setDataset] = useState<Dataset>()
  const [items,setItems] = useState<TransitionCard[]>([])
  const [index,setIndex] = useState(0)
  const [queue,setQueue] = useState<Pending[]>([])
  const [complete,setComplete] = useState(false)
  const completionShown = useRef(false)
  const [notice,setNotice] = useState('')
  const [request,setRequest] = useState<DecisionRequest>(null)
  const [swiping,setSwiping] = useState(false)
  const [busy,setBusy] = useState(false)
  const [player,setPlayer] = useState(false)
  const [draft,setDraft] = useState<number|null>(null)
  const [deck,setDeck] = useState(0)
  const sending = useRef<Promise<boolean>|null>(null)
  const key = 'dataswipe.pending-transitions.' + datasetId
  const loadQueue = useCallback(():Pending[]=>{
    try {return JSON.parse(localStorage.getItem(key) || '[]')} catch {return []}
  },[key])
  const current = items[index]
  const pending = queue.length > 0
  const refined = draft ?? current?.refined_ms ?? null
  const storedBoundaryStatus = (cardId:string):BoundaryStatus =>
    queue.some(entry=>entry.cardId===cardId) ? 'pending' : 'saved'
  const boundaryStatus = draft !== null ? 'draft' : current ? storedBoundaryStatus(current.id) : 'saved'
  const reviewed = items.filter(item=>item.label !== 'UNLABELED').length
  const finished = items.length > 0 && reviewed === items.length
  const progress = items.length ? reviewed / items.length * 100 : 0
  const percent = finished ? 100 : Math.min(99,Math.round(progress))
  const finishesWithCurrent = current?.label==='UNLABELED' && reviewed===items.length-1
  const firstRemaining = items.findIndex((item,position)=>position!==index && item.label==='UNLABELED')
  const advanceTo = finishesWithCurrent ? index : items[index+1] ? index+1 : firstRemaining
  const next = advanceTo === index ? undefined : items[advanceTo]

  const flush = useCallback(()=>{
    if (sending.current) return sending.current
    const sync = async()=>{
      for (let entry = loadQueue()[0]; entry; entry = loadQueue()[0]) {
        if (!navigator.onLine) {setNotice('Saved on this device · waiting for connection');return false}
        try {
          await api.transitionDecision(datasetId,entry.cardId,entry.label,entry.refined_ms,entry.actionId)
          const remaining = loadQueue().filter(item=>item.actionId !== entry?.actionId)
          localStorage.setItem(key,JSON.stringify(remaining))
          setQueue(remaining)
          if (getRole() === 'owner') setDataset(data=>data && {...data,delete_after:null})
        } catch (reason) {
          setNotice('Decision pending · ' + (reason as Error).message)
          return false
        }
      }
      setNotice(message=>message.startsWith('Decision pending') || message.startsWith('Saved on this device') ? '' : message)
      return true
    }
    sending.current = sync().finally(()=>{sending.current = null})
    return sending.current
  },[datasetId,key,loadQueue])

  useEffect(()=>{
    let active = true
    Promise.all([api.dataset(datasetId),api.transitions(datasetId)]).then(([data,cards])=>{
      if (!active) return
      completionShown.current = cards.length > 0 && cards.every(card=>card.label!=='UNLABELED')
      const queue = loadQueue()
      const decisions = new Map(queue.map(entry=>[entry.cardId,entry]))
      const merged = cards.map(card=>{
        const entry = decisions.get(card.id)
        return entry ? {...card,label:entry.label,refined_ms:entry.refined_ms} : card
      })
      const first = merged.findIndex(card=>card.label === 'UNLABELED')
      setDataset(data)
      setItems(merged)
      setIndex(first < 0 ? Math.max(0,merged.length-1) : first)
      setQueue(queue)
      void flush()
    }).catch(reason=>{if(active)setNotice(reason.message)})
    const onOnline = ()=>{
      const currentSend = sending.current
      if (currentSend) void currentSend.then(saved=>{if(!saved)void flush()})
      else void flush()
    }
    window.addEventListener('online',onOnline)
    return ()=>{active=false;window.removeEventListener('online',onOnline)}
  },[datasetId,flush,loadQueue])

  useEffect(()=>{
    if (!next) return
    for (const frame of [...next.before,...next.after]) {
      const image = new Image()
      image.src = transitionImage(datasetId,frame.path)
    }
  },[datasetId,next])

  useEffect(()=>{
    if (finished && !pending && !completionShown.current) {
      completionShown.current = true
      setComplete(true)
    }
  },[finished,pending])

  const resetCard = (position:number) => {
    setIndex(position)
    setDraft(null)
    setDeck(value=>value+1)
    setRequest(null)
  }

  function decide(label:TransitionLabel, refined_ms = label === 'NEW_ITEM' ? (draft ?? current?.refined_ms ?? null) : null, advance=true) {
    setSwiping(false)
    if (!current) return
    try {
      const actionId = crypto.randomUUID?.() || Date.now() + '-' + Math.random()
      const entry = {cardId:current.id,label,refined_ms,actionId}
      const updated = [...loadQueue(),entry]
      localStorage.setItem(key,JSON.stringify(updated))
      setQueue(updated)
    } catch {
      setNotice('Could not save this decision on the device')
      resetCard(index)
      return
    }
    setItems(previous=>previous.map(card=>card.id===current.id ? {...card,label,refined_ms} : card))
    if (advance) resetCard(advanceTo < 0 ? index : advanceTo)
    void flush()
  }

  const undo = async() => {
    setBusy(true)
    try {
      if (!(await flush())) return
      const result = await api.undo(datasetId)
      if (!('card_id' in result)) return
      setItems(previous=>previous.map(card=>card.id===result.card_id ?
        {...card,label:result.label,refined_ms:result.refined_ms} : card))
      const position = items.findIndex(card=>card.id===result.card_id)
      if (position >= 0) resetCard(position)
    } catch (reason) {setNotice((reason as Error).message)}
    finally {setBusy(false)}
  }

  async function exportZip() {
    setBusy(true)
    setNotice('')
    try {
      if (!(await flush())) return
      await download('/api/datasets/' + datasetId + '/export.zip',(dataset?.name || 'dataset') + '.zip')
      setDataset(await api.dataset(datasetId))
    } catch (reason) {setNotice((reason as Error).message)}
    finally {setBusy(false)}
  }

  const swipe = (choice:'A'|'B')=>setRequest({choice,nonce:Date.now()+Math.random()})
  const locked = busy || swiping
  useEffect(()=>{
    const keydown = (event:KeyboardEvent)=>{
      if (complete) {
        if (event.key === 'Escape' && !busy) setComplete(false)
        return
      }
      if (player) {
        if (event.key === 'Escape') setPlayer(false)
        return
      }
      if (!current || locked || (event.target as HTMLElement).closest('input,textarea,select,[contenteditable=true]')) return
      const key = event.key.toLowerCase()
      if ((event.metaKey || event.ctrlKey) && key === 'z') { event.preventDefault(); void undo(); return }
      if (event.metaKey || event.ctrlKey || event.altKey || event.repeat) return
      if (key === 'arrowleft' || key === 'arrowright') {event.preventDefault();swipe(key === 'arrowright' ? 'B' : 'A')}
      if (key === '1') decide('NO_PRODUCT')
      if (key === '2') decide('UNCERTAIN')
      if (key === 's') decide('SKIP')
      if (key === 'j' || key === 'k') resetCard(Math.max(0,Math.min(items.length-1,index+(key==='j'?1:-1))))
    }
    window.addEventListener('keydown',keydown)
    return ()=>window.removeEventListener('keydown',keydown)
  })

  return <main className="label-shell transition-shell">
    <header className="label-head">
      <button className="icon-btn" onClick={onBack} aria-label="Back"><ArrowLeft/></button>
      <div className="label-title"><strong>{dataset?.name || 'Item Transition'}</strong><span>{pending?'Saving…':'Item Transition'}</span></div>
      <button className="icon-btn" disabled={locked||!current} onClick={()=>void exportZip()} aria-label="Download ZIP"><Download/></button>
    </header>
    {dataset?.delete_after && <div className="retention"><Clock3/><span>Auto-delete in <Countdown deadline={dataset.delete_after}/></span>
      {getRole()==='owner'&&<button onClick={()=>void api.keep(datasetId).then(()=>setDataset(data=>data&&({...data,delete_after:null}))).catch(reason=>setNotice(reason.message))}>Keep working</button>}
    </div>}
    {current ? <>
      <section className="label-progress">
        <div><strong>{reviewed.toLocaleString()}</strong><span> of {items.length.toLocaleString()} reviewed</span></div>
        <span>{percent}%</span><i><b style={{width:progress+'%'}}/></i>
      </section>
      <div className="transition-stage" style={{pointerEvents:busy || complete ? "none" : undefined}}>
        <SwipeChoiceCard key={current.id+':'+deck} content={<ContextCard item={current} datasetId={datasetId} refined={refined} boundaryStatus={boundaryStatus}/>}
          next={next&&<ContextCard item={next} datasetId={datasetId} refined={next.refined_ms}
            boundaryStatus={storedBoundaryStatus(next.id)}/>} request={request}
          onRequestHandled={()=>{setRequest(null);setSwiping(true)}} onDecision={choice=>decide(choice==='B'?'NEW_ITEM':'SAME_ITEM')}/>
      </div>
      <div className="transition-clip-row">
        <button className="secondary" disabled={locked} onClick={()=>setPlayer(true)}><Play size={16}/>Clip / boundary</button>
      </div>
      <div className="transition-buttons">
        <button className="secondary" disabled={locked} onClick={()=>swipe('A')}>Same item</button>
        <button className="undo" aria-label="Undo" disabled={locked} onClick={()=>void undo()}><RotateCcw/></button>
        <button className="primary" disabled={locked} onClick={()=>swipe('B')}>New item</button>
      </div>
      <div className="transition-buttons transition-other">
        <button className="secondary" disabled={locked} onClick={()=>decide('NO_PRODUCT')}>No product</button>
        <button className="secondary" disabled={locked} onClick={()=>decide('UNCERTAIN')}>Uncertain</button>
        <button className="secondary" disabled={locked} onClick={()=>decide('SKIP')}>Skip</button>
      </div>
      <CandidateStrip items={items} index={index} onPick={position=>{if(!locked)resetCard(position)}}/>
    </> : !notice && <div className="page-loader"/>}
    {notice && !complete && <button className="toast" onClick={()=>setNotice('')}>{notice}</button>}
    {player&&current&&<ClipPlayer datasetId={datasetId} item={current} refined={refined} boundaryStatus={boundaryStatus}
      onClose={()=>setPlayer(false)} onChange={ms=>{
        if (current.label==='NEW_ITEM') decide('NEW_ITEM',ms,false)
        else setDraft(ms)
      }}/>}
    {complete && <div className="modal-backdrop completion-backdrop" onClick={()=>{if(!busy)setComplete(false)}}>
      <section className="completion-modal" role="dialog" aria-modal="true" aria-labelledby="transition-completion"
        onClick={event=>event.stopPropagation()}>
        <button className="completion-close" disabled={busy} onClick={()=>setComplete(false)} aria-label="Close"><X/></button>
        <div className="completion-mark"><Download/></div>
        <h2 id="transition-completion">Labeling complete</h2>
        <p>Your dataset is ready to export</p>
        <div className="completion-stats">
          <div><strong>{items.filter(item=>item.label!=='SKIP').length.toLocaleString()}</strong><span>Exportable</span></div>
          <div><strong>{items.filter(item=>item.label==='SKIP').length.toLocaleString()}</strong><span>Skipped</span></div>
        </div>
        {notice && <div className="error" role="alert">{notice}</div>}
        <button className="primary wide" disabled={busy} onClick={()=>void exportZip()}><Download/>Download ZIP</button>
        <button className="completion-continue" disabled={busy} onClick={()=>setComplete(false)}>Continue reviewing</button>
      </section>
    </div>}
  </main>
}
