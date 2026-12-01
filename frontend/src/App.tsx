import { useEffect, useState } from 'react'
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion'
import { ArrowLeft, Check, ChevronRight, Clock3, Download, FileVideo2, LogOut, Moon, Plus, Sun, Trash2, Upload, X } from 'lucide-react'
import { api, clearToken, getRole, getToken } from './api'
import type { Dataset } from './types'
import { Labeler } from './Labeler'

type Screen = {kind:'home'} | {kind:'create'} | {kind:'dataset';id:string} | {kind:'label';id:string}

function useTheme() {
  const [theme,setThemeState]=useState(()=>localStorage.getItem('dataswipe.theme') || 'system')
  useEffect(()=>{const dark=theme==='dark'||(theme==='system'&&matchMedia('(prefers-color-scheme: dark)').matches);document.documentElement.dataset.theme=dark?'dark':'light'},[theme])
  const toggle=()=>{const next=document.documentElement.dataset.theme==='dark'?'light':'dark';localStorage.setItem('dataswipe.theme',next);setThemeState(next)}
  return [document.documentElement.dataset.theme,toggle] as const
}

function Shell({children,onBack,onLogout}:{children:React.ReactNode;onBack?:()=>void;onLogout?:()=>void}) {
  const [theme,toggle]=useTheme()
  return <main className="shell"><header className="topbar">{onBack?<button className="icon-btn" onClick={onBack} aria-label="Back"><ArrowLeft/></button>:<div className="brand"><i/>DataSwipe</div>}<div className="top-actions"><button className="icon-btn" onClick={toggle} aria-label="Toggle theme">{theme==='dark'?<Sun/>:<Moon/>}</button>{onLogout&&<button className="icon-btn subtle" onClick={onLogout} aria-label="Log out"><LogOut/></button>}</div></header>{children}</main>
}

function Login({onDone}:{onDone:()=>void}) {
  const [username,setUsername]=useState(''),[password,setPassword]=useState(''),[error,setError]=useState(''),[busy,setBusy]=useState(false),[showDemo,setShowDemo]=useState(false)
  const submit=async(e:React.FormEvent)=>{e.preventDefault();setBusy(true);setError('');try{await api.login(username,password);onDone()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
  const startDemo=async()=>{setBusy(true);setError('');try{await api.demo();onDone()}catch(e){setShowDemo(false);setError((e as Error).message)}finally{setBusy(false)}}
  return <Shell><section className="login"><div className="login-mark">DS</div><div><p className="eyebrow">PRIVATE WORKSPACE</p><h1>Your frames.<br/>Your decisions.</h1><p className="lede">A focused place to turn video into clean training data.</p></div><form onSubmit={submit}><label>Логин<input autoFocus autoComplete="username" value={username} onChange={e=>setUsername(e.target.value)} placeholder="Логин владельца"/></label><label>Пароль<input type="password" autoComplete="current-password" value={password} onChange={e=>setPassword(e.target.value)} placeholder="Пароль"/></label>{error&&<p className="error login-error">{error}</p>}<button className="primary wide" disabled={busy||!username||!password}>{busy?'Входим…':'Войти'}</button><div className="login-divider"><span>или</span></div><button type="button" className="secondary wide" disabled={busy} onClick={()=>setShowDemo(true)}>Попробовать демо</button><p className="login-note">Без регистрации и персональных данных</p></form></section>{showDemo&&<div className="modal-backdrop" role="presentation" onClick={()=>setShowDemo(false)}><section className="demo-modal" role="dialog" aria-modal="true" aria-labelledby="demo-title" onClick={e=>e.stopPropagation()}><div className="demo-badge">DEMO</div><h2 id="demo-title">Попробовать DataSwipe</h2><p>Полная разметка и экспорт без регистрации.</p><ul><li>Одно видео до 250 МБ</li><li>Одна успешная попытка для вашей сети</li><li>Данные автоматически удалятся через 3 часа</li></ul><button className="primary wide" disabled={busy} onClick={startDemo}>{busy?'Запускаем…':'Запустить демо'}</button><button className="modal-cancel" disabled={busy} onClick={()=>setShowDemo(false)}>Отмена</button></section></div>}</Shell>
}

function Empty({onCreate}:{onCreate:()=>void}) {return <section className="empty"><div className="empty-visual"><div className="stack one"/><div className="stack two"/><div className="stack main"><FileVideo2/></div></div><h2>Start with a video</h2><p>Extract frames at your pace, then sort them with a swipe.</p><button className="primary" onClick={onCreate}><Plus/>New dataset</button></section>}

function Home({open,create,logout}:{open:(d:Dataset)=>void;create:()=>void;logout:()=>void}) {
  const [datasets,setDatasets]=useState<Dataset[]|null>(null)
  useEffect(()=>{api.datasets().then(setDatasets).catch(()=>setDatasets([]))},[])
  return <Shell onLogout={logout}><section className="home-head"><div><p className="eyebrow">LIBRARY</p><h1>Datasets</h1></div><button className="round-add" onClick={create}><Plus/></button></section>{datasets===null?<div className="skeleton-list"><i/><i/><i/></div>:datasets.length===0?<Empty onCreate={create}/>:<section className="dataset-list">{datasets.map(d=>{const done=d.stats.total-d.stats.unlabeled;return <button className="dataset-row" key={d.id} onClick={()=>open(d)}><div className="dataset-icon"><FileVideo2/></div><div className="dataset-copy"><strong>{d.name}</strong><span>{d.status==='ready'?`${done.toLocaleString()} of ${d.stats.total.toLocaleString()} labeled`:d.status==='processing'||d.status==='queued'?`Extracting · ${Math.round(d.progress*100)}%`:d.status==='error'?'Needs attention':`${d.videos.length} video${d.videos.length===1?'':'s'}`}</span><div className="mini-progress"><i style={{width:`${d.stats.total?done/d.stats.total*100:d.progress*100}%`}}/></div></div>{d.delete_after?<Clock3 className="danger-icon"/>:<ChevronRight className="chevron"/>}</button>})}</section>}</Shell>
}

function Create({back,onCreated}:{back:()=>void;onCreated:(id:string)=>void}) {
 const [name,setName]=useState(''),[interval,setInterval]=useState(2),[busy,setBusy]=useState(false),[error,setError]=useState('')
 const isDemo=getRole()==='demo'
 const submit=async(e:React.FormEvent)=>{e.preventDefault();setBusy(true);try{const d=await api.create(name,interval);onCreated(d.id)}catch(e){setError((e as Error).message);setBusy(false)}}
 return <Shell onBack={back}><section className="form-page"><p className="eyebrow">{isDemo?'DEMO DATASET':'NEW DATASET'}</p><h1>Set the rhythm</h1><p className="lede">{isDemo?'Demo accepts one video up to 250 MB.':'You can upload multiple videos after this step.'}</p><form onSubmit={submit}><label>Dataset name<input required maxLength={80} value={name} onChange={e=>setName(e.target.value)} placeholder="Street scenes, v1"/></label><fieldset><legend>Frame interval</legend><div className="segmented">{[1,2,5,10].map(n=><button type="button" className={interval===n?'active':''} onClick={()=>setInterval(n)} key={n}>{n}s</button>)}</div><p className="hint">One frame every {interval} second{interval===1?'':'s'}.</p></fieldset>{error&&<p className="error">{error}</p>}<button className="primary wide" disabled={busy||!name.trim()}>{busy?'Creating…':'Create dataset'}</button></form></section></Shell>
}

function DatasetPage({id,back,label}:{id:string;back:()=>void;label:()=>void}) {
 const [data,setData]=useState<Dataset|null>(null),[files,setFiles]=useState<File[]>([]),[upload,setUpload]=useState<number|null>(null),[error,setError]=useState('')
 const isDemo=getRole()==='demo'
 const load=()=>api.dataset(id).then(setData).catch(e=>setError(e.message))
 const chooseFiles=(list:FileList|null)=>{const selected=Array.from(list||[]);if(isDemo&&selected[0]?.size>250*1024*1024){setFiles([]);setError('Demo video must be 250 MB or smaller');return}setError('');setFiles(isDemo?selected.slice(0,1):selected)}
 useEffect(()=>{load();const timer=setInterval(()=>{if(data?.status==='processing'||data?.status==='queued')load()},1200);return()=>clearInterval(timer)},[id,data?.status])
 const start=async()=>{setError('');try{if(files.length){setUpload(0);await api.upload(id,files,setUpload);setFiles([]);setUpload(null)}await api.process(id);await load()}catch(e){setError((e as Error).message);setUpload(null)}}
 if(!data)return <Shell onBack={back}><div className="page-loader"/></Shell>
 if(data.status==='ready')return <Shell onBack={back}><section className="ready-page"><div className="ready-hero"><Check/></div><p className="eyebrow">READY TO LABEL</p><h1>{data.stats.total.toLocaleString()} frames</h1><p>Extracted from {data.videos.length} video{data.videos.length===1?'':'s'} at {data.interval_sec}s intervals.</p><div className="stats"><div><strong>{data.stats.good}</strong><span>Good</span></div><div><strong>{data.stats.bad}</strong><span>Bad</span></div><div><strong>{data.stats.unlabeled}</strong><span>Left</span></div></div><button className="primary wide" onClick={label}>Continue labeling</button></section></Shell>
 const processing=data.status==='processing'||data.status==='queued'
 const phaseTitle=data.processing_phase==='thumbnails'?'Creating thumbnails':data.processing_phase==='extracting'?'Extracting frames':'Preparing videos'
 return <Shell onBack={back}><section className="upload-page"><p className="eyebrow">{processing?'PROCESSING VIDEO':isDemo?'DEMO · ONE VIDEO':'ADD SOURCE VIDEO'}</p><h1>{data.name}</h1>{processing?<><div className="processing-orb"><svg viewBox="0 0 120 120"><circle cx="60" cy="60" r="52"/><circle className="value" cx="60" cy="60" r="52" pathLength="100" style={{strokeDashoffset:100-data.progress*100}}/></svg><strong>{Math.round(data.progress*100)}%</strong></div><h2>{phaseTitle}</h2>{data.stage_total>0&&<p className="process-count">{data.stage_current.toLocaleString()} of ~{data.stage_total.toLocaleString()} frames</p>}<p className="lede center">You can leave this page. Processing continues on the server.</p></>:<><label className="dropzone"><input type="file" accept="video/*,.mkv" multiple={!isDemo} onChange={e=>chooseFiles(e.target.files)}/><Upload/>{files.length?<><strong>{files.length} video{files.length===1?'':'s'} selected</strong><span>{files.map(f=>f.name).join(' · ')}</span></>:<><strong>Choose {isDemo?'a video':'videos'}</strong><span>{isDemo?'MP4, MOV, WebM, AVI or MKV · max 250 MB':'MP4, MOV, WebM, AVI or MKV'}</span></>}</label>{data.videos.length>0&&<div className="file-list">{data.videos.map(v=><div key={v.id}><FileVideo2/><span><strong>{v.original_name}</strong><small>{(v.size_bytes/1024/1024).toFixed(1)} MB</small></span><Check/></div>)}</div>}{upload!==null&&<div className="upload-progress"><i style={{width:`${upload*100}%`}}/><span>Uploading {Math.round(upload*100)}%</span></div>}{error&&<p className="error">{error}</p>}<button className="primary wide" disabled={!files.length&&data.videos.length===0||upload!==null} onClick={start}>{upload!==null?'Uploading…':data.status==='error'?'Try again':'Extract frames'}</button></>}</section></Shell>
}

export function App() {
 const [logged,setLogged]=useState(!!getToken()),[screen,setScreen]=useState<Screen>({kind:'home'});useReducedMotion()
 useEffect(()=>{const out=()=>setLogged(false);addEventListener('dataswipe:logout',out);return()=>removeEventListener('dataswipe:logout',out)},[])
 const logout=()=>{clearToken();setLogged(false)}
 if(!logged)return <Login onDone={()=>setLogged(true)}/>
 return <AnimatePresence mode="wait"><motion.div key={screen.kind+(screen.kind==='dataset'||screen.kind==='label'?screen.id:'')} initial={{opacity:0}} animate={{opacity:1}} exit={{opacity:0}} transition={{duration:.18}}>{screen.kind==='home'&&<Home logout={logout} create={()=>setScreen({kind:'create'})} open={d=>setScreen({kind:d.status==='ready'?'label':'dataset',id:d.id})}/>} {screen.kind==='create'&&<Create back={()=>setScreen({kind:'home'})} onCreated={id=>setScreen({kind:'dataset',id})}/>} {screen.kind==='dataset'&&<DatasetPage id={screen.id} back={()=>setScreen({kind:'home'})} label={()=>setScreen({kind:'label',id:screen.id})}/>} {screen.kind==='label'&&<Labeler datasetId={screen.id} onBack={()=>setScreen({kind:'home'})}/>}</motion.div></AnimatePresence>
}
