import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { animate, motion, PanInfo, useMotionValue, useReducedMotion, useTransform } from 'framer-motion'
import { ArrowLeft, Check, Clock3, Download, Ellipsis, RotateCcw, Search, X } from 'lucide-react'
import { api, download, getRole, mediaUrl } from './api'
import type { Dataset, Frame, Label } from './types'

type Pending = {datasetId:string;frameId:string;label:Label;actionId:string}
const queueKey='dataswipe.pending-labels'
const getQueue=():Pending[]=>{try{return JSON.parse(localStorage.getItem(queueKey)||'[]')}catch{return[]}}
const setQueue=(q:Pending[])=>localStorage.setItem(queueKey,JSON.stringify(q))
const actionId=()=>crypto.randomUUID?.()||`${Date.now()}-${Math.random()}`

function Countdown({deadline}:{deadline:string}) {
 const [now,setNow]=useState(Date.now());useEffect(()=>{const t=setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(t)},[])
 const left=Math.max(0,new Date(deadline).getTime()-now),h=Math.floor(left/3600000),m=Math.floor(left%3600000/60000),s=Math.floor(left%60000/1000)
 return <span>{h}:{String(m).padStart(2,'0')}:{String(s).padStart(2,'0')}</span>
}

function ThumbStrip({frames,current,datasetId,onPick}:{frames:Frame[];current:number;datasetId:string;onPick:(n:number)=>void}) {
 const ref=useRef<HTMLDivElement>(null),[range,setRange]=useState([0,40]);const width=72,gap=8
 const update=()=>{const el=ref.current;if(!el)return;const start=Math.max(0,Math.floor(el.scrollLeft/(width+gap))-8);setRange([start,Math.min(frames.length,start+55)])}
 useEffect(()=>{const el=ref.current;if(el)el.scrollTo({left:Math.max(0,current*(width+gap)-el.clientWidth/2+width/2),behavior:'smooth'})},[current])
 const visible=frames.slice(range[0],range[1])
 return <div className="thumb-strip" ref={ref} onScroll={update}><div className="thumb-spacer" style={{width:frames.length*(width+gap)}}>{visible.map((f,i)=>{const index=i+range[0];return <button key={f.id} onClick={()=>onPick(index)} className={`thumb ${index===current?'current':''} ${f.label.toLowerCase()}`} style={{left:index*(width+gap)}}><img loading="lazy" src={mediaUrl(datasetId,'thumb',f.id)}/><i/>{index===current&&<span>{index+1}</span>}</button>})}</div></div>
}

type DecisionRequest = {label:'GOOD'|'BAD';nonce:number}|null

function SwipeCard({frame,nextFrame,datasetId,onDecision,request,onRequestHandled}:{frame:Frame;nextFrame?:Frame;datasetId:string;onDecision:(l:Label)=>void;request:DecisionRequest;onRequestHandled:()=>void}) {
 const x=useMotionValue(0),rotate=useTransform(x,[-300,300],[-9,9]),good=useTransform(x,[15,120],[0,1]),bad=useTransform(x,[-120,-15],[1,0]),reduced=useReducedMotion()
 const nextOpacity=useTransform(x,[-180,-18,0,18,180],[1,.1,0,.1,1]),nextScale=useTransform(x,[-180,0,180],[1,.958,1]),nextY=useTransform(x,[-180,0,180],[0,10,0]),nextFilter=useTransform(x,[-180,0,180],['blur(0px)','blur(2.5px)','blur(0px)'])
 const flying=useRef(false),cardRef=useRef<HTMLDivElement>(null)
 const fly=useCallback(async(label:'GOOD'|'BAD')=>{if(flying.current)return;flying.current=true;onRequestHandled();const direction=label==='GOOD'?1:-1,target=direction*Math.max(window.innerWidth*1.25,520),cardWidth=cardRef.current?.getBoundingClientRect().width||window.innerWidth,clearDistance=(window.innerWidth+cardWidth)/2+2;let committed=false;const commit=()=>{if(committed)return;committed=true;onDecision(label)},unsubscribe=x.on('change',value=>{if(direction*value>=clearDistance)commit()});if(direction*x.get()>=clearDistance)commit();try{await animate(x,target,reduced?{duration:.01}:{type:'spring',stiffness:235,damping:27,mass:.78})}finally{unsubscribe();commit()}},[onDecision,onRequestHandled,reduced,x])
 useEffect(()=>{if(request)void fly(request.label)},[request?.nonce])
 const end=(_:unknown,info:PanInfo)=>{const score=info.offset.x+info.velocity.x*.12;if(score>105)void fly('GOOD');else if(score< -105)void fly('BAD');else animate(x,0,reduced?{duration:.01}:{type:'spring',stiffness:420,damping:31})}
 return <div className="card-deck">{nextFrame&&<motion.div className="swipe-card next-card" style={{opacity:nextOpacity,scale:nextScale,y:nextY,filter:nextFilter}}><img draggable={false} src={mediaUrl(datasetId,'frame',nextFrame.id)} alt="Next frame"/><div className="image-meta"><span>{nextFrame.timestamp_sec.toFixed(1)}s</span><span>{nextFrame.label==='UNLABELED'?'Not labeled':nextFrame.label}</span></div></motion.div>}<motion.div ref={cardRef} className="swipe-card active-card" style={{x,rotate}} drag="x" dragConstraints={{left:0,right:0}} dragElastic={.82} onDragEnd={end} whileDrag={{scale:reduced?1:1.012}}><img draggable={false} src={mediaUrl(datasetId,'frame',frame.id)} alt={`Frame ${frame.frame_index+1}`} /><motion.div className="swipe-stamp good-stamp" style={{opacity:good}}><Check/>GOOD</motion.div><motion.div className="swipe-stamp bad-stamp" style={{opacity:bad}}><X/>BAD</motion.div><div className="image-meta"><span>{frame.timestamp_sec.toFixed(1)}s</span><span>{frame.label==='UNLABELED'?'Not labeled':frame.label}</span></div></motion.div></div>
}

export function Labeler({datasetId,onBack}:{datasetId:string;onBack:()=>void}) {
 const [dataset,setDataset]=useState<Dataset|null>(null),[frames,setFrames]=useState<Frame[]>([]),[index,setIndex]=useState(0),[saving,setSaving]=useState(false),[menu,setMenu]=useState(false),[jump,setJump]=useState(''),[notice,setNotice]=useState(''),[decisionRequest,setDecisionRequest]=useState<DecisionRequest>(null)
 const current=frames[index],done=useMemo(()=>frames.filter(f=>f.label!=='UNLABELED').length,[frames]),percent=frames.length?done/frames.length*100:0
 const flush=useCallback(async()=>{if(!navigator.onLine)return;let q=getQueue(),changed=false;for(const item of q.filter(i=>i.datasetId===datasetId)){try{await api.label(item.datasetId,item.frameId,item.label,item.actionId);q=q.filter(x=>x.actionId!==item.actionId);changed=true}catch{break}}if(changed)setQueue(q);setSaving(q.some(i=>i.datasetId===datasetId))},[datasetId])
 useEffect(()=>{Promise.all([api.dataset(datasetId),api.frames(datasetId)]).then(([d,f])=>{setDataset(d);setFrames(f);const first=f.findIndex(x=>x.label==='UNLABELED');setIndex(Math.max(0,first))});flush();addEventListener('online',flush);return()=>removeEventListener('online',flush)},[datasetId,flush])
 const decide=useCallback((label:Label)=>{if(!current)return;const pending:Pending={datasetId,frameId:current.id,label,actionId:actionId()};setFrames(fs=>fs.map(f=>f.id===current.id?{...f,label}:f));const q=[...getQueue(),pending];setQueue(q);setSaving(true);if('vibrate'in navigator)navigator.vibrate?.(8);api.label(datasetId,current.id,label,pending.actionId).then(()=>{setQueue(getQueue().filter(x=>x.actionId!==pending.actionId));setSaving(getQueue().some(x=>x.datasetId===datasetId))}).catch(()=>setNotice('Saved on this device — waiting for connection'));if(label!=='UNLABELED')setIndex(i=>Math.min(frames.length-1,i+1))},[current,datasetId,frames.length])
 const requestDecision=useCallback((label:'GOOD'|'BAD')=>setDecisionRequest({label,nonce:Date.now()+Math.random()}),[])
 const undo=useCallback(async()=>{try{await flush();const r=await api.undo(datasetId);setFrames(fs=>fs.map(f=>f.id===r.frame_id?{...f,label:r.label}:f));const i=frames.findIndex(f=>f.id===r.frame_id);if(i>=0)setIndex(i)}catch(e){setNotice((e as Error).message)}},[datasetId,flush,frames])
 useEffect(()=>{const key=(e:KeyboardEvent)=>{const t=e.target as HTMLElement;if(['INPUT','TEXTAREA','SELECT'].includes(t.tagName)||t.isContentEditable)return;if((e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='z'){e.preventDefault();undo()}else if(e.key==='ArrowRight')requestDecision('GOOD');else if(e.key==='ArrowLeft')requestDecision('BAD');else if(e.key.toLowerCase()==='j')setIndex(i=>Math.min(frames.length-1,i+1));else if(e.key.toLowerCase()==='k')setIndex(i=>Math.max(0,i-1));else if(e.key==='Backspace'||e.key==='0')decide('UNLABELED')};addEventListener('keydown',key);return()=>removeEventListener('keydown',key)},[decide,requestDecision,undo,frames.length])
 useEffect(()=>{[-2,-1,1,2].forEach(offset=>{const f=frames[index+offset];if(f){const img=new Image();img.src=mediaUrl(datasetId,'frame',f.id)}})},[index,frames,datasetId])
 const exportFile=async(kind:'zip'|'csv')=>{setMenu(false);try{await download(`/api/datasets/${datasetId}/export.${kind}`,`${dataset?.name||'dataset'}.${kind}`);setDataset(d=>d?{...d,delete_after:new Date(Date.now()+10800000).toISOString()}:d)}catch(e){setNotice((e as Error).message)}}
 const keep=async()=>{await api.keep(datasetId);setDataset(d=>d?{...d,delete_after:null}:d)}
 const go=()=>{const n=Number(jump);if(n>=1&&n<=frames.length){setIndex(n-1);setJump('')}}
 if(!dataset||!current)return <main className="label-shell"><div className="page-loader"/></main>
 return <main className="label-shell"><header className="label-head"><button className="icon-btn" onClick={onBack}><ArrowLeft/></button><div className="label-title"><strong>{dataset.name}</strong><span>{saving?'Saving…':'Saved'}</span></div><button className="icon-btn" onClick={()=>setMenu(!menu)}><Ellipsis/></button>{menu&&<div className="export-menu"><button onClick={()=>exportFile('zip')}><Download/>Dataset ZIP</button><button onClick={()=>exportFile('csv')}><Download/>Labels CSV</button></div>}</header>{dataset.delete_after&&<div className="retention"><Clock3/><span>Auto-delete in <Countdown deadline={dataset.delete_after}/></span>{getRole()==='owner'&&<button onClick={keep}>Keep working</button>}</div>}<section className="label-progress"><div><strong>{done.toLocaleString()}</strong><span> of {frames.length.toLocaleString()} labeled</span></div><span>{Math.round(percent)}%</span><i><b style={{width:`${percent}%`}}/></i></section><section className="card-stage"><SwipeCard key={current.id} frame={current} nextFrame={frames[index+1]} datasetId={datasetId} onDecision={decide} request={decisionRequest} onRequestHandled={()=>setDecisionRequest(null)}/></section><section className="decision-controls"><button className="decision bad" onClick={()=>requestDecision('BAD')} aria-label="Bad"><X/></button><button className="undo" onClick={undo} aria-label="Undo"><RotateCcw/></button><button className="decision good" onClick={()=>requestDecision('GOOD')} aria-label="Good"><Check/></button></section><ThumbStrip frames={frames} current={index} datasetId={datasetId} onPick={setIndex}/><section className="jump-row"><Search/><input inputMode="numeric" value={jump} onChange={e=>setJump(e.target.value.replace(/\D/g,''))} onKeyDown={e=>e.key==='Enter'&&go()} placeholder={`Go to frame (1–${frames.length})`}/>{jump&&<button onClick={go}>Go</button>}</section>{notice&&<button className="toast" onClick={()=>setNotice('')}>{notice}</button>}</main>
}
