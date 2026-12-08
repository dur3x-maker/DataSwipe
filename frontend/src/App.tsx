import { useEffect, useRef, useState } from 'react'
import { animate, motion, useMotionValue, useReducedMotion, useTransform } from 'framer-motion'
import { ArrowLeft, Check, ChevronRight, Clock3, FileText, FileVideo2, LogOut, Moon, Plus, Sun, Trash2, Upload } from 'lucide-react'
import { api, clearToken, getRole, getToken } from './api'
import type { Dataset, PreferenceStats, VideoStats } from './types'
import { Labeler } from './Labeler'
import { PreferenceLabeler } from './PreferenceLabeler'
import { TransitionLabeler } from './TransitionLabeler'
import { TransitionUpload } from './TransitionUpload'

type DatasetKind = Dataset['kind']
type Screen = {kind:'home'}|{kind:'mode'}|{kind:'video-mode'}|{kind:'create';datasetKind:DatasetKind}|{kind:'dataset';id:string}|{kind:'label';id:string;datasetKind:DatasetKind}

function useTheme() {
  const [theme,setThemeState]=useState(()=>localStorage.getItem('dataswipe.theme')||'system')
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
  const submit=async(event:React.FormEvent)=>{event.preventDefault();setBusy(true);setError('');try{await api.login(username,password);onDone()}catch(reason){setError((reason as Error).message)}finally{setBusy(false)}}
  const startDemo=async()=>{setBusy(true);setError('');try{await api.demo();onDone()}catch(reason){setShowDemo(false);setError((reason as Error).message)}finally{setBusy(false)}}
  return <Shell><section className="login"><div className="login-mark">DS</div><div><p className="eyebrow">PRIVATE WORKSPACE</p><h1>Your data.<br/>Your decisions.</h1><p className="lede">A focused place to turn source data into clean training datasets.</p></div><form onSubmit={submit}><label>Логин<input autoFocus autoComplete="username" value={username} onChange={event=>setUsername(event.target.value)} placeholder="Логин владельца"/></label><label>Пароль<input type="password" autoComplete="current-password" value={password} onChange={event=>setPassword(event.target.value)} placeholder="Пароль"/></label>{error&&<p className="error login-error">{error}</p>}<button className="primary wide" disabled={busy||!username||!password}>{busy?'Входим…':'Войти'}</button><div className="login-divider"><span>или</span></div><button type="button" className="secondary wide" disabled={busy} onClick={()=>setShowDemo(true)}>Попробовать демо</button><p className="login-note">Без регистрации и персональных данных</p></form></section>{showDemo&&<div className="modal-backdrop" role="presentation" onClick={()=>setShowDemo(false)}><section className="demo-modal" role="dialog" aria-modal="true" aria-labelledby="demo-title" onClick={event=>event.stopPropagation()}><div className="demo-badge">DEMO</div><h2 id="demo-title">Попробовать DataSwipe</h2><p>Полная разметка и экспорт без регистрации.</p><ul><li>Один исходный файл до 250 МБ</li><li>Video Frames, Preference или Response Labeling</li><li>Одна успешная попытка для вашей сети</li><li>Данные автоматически удалятся через 3 часа</li></ul><button className="primary wide" disabled={busy} onClick={startDemo}>{busy?'Запускаем…':'Запустить демо'}</button><button className="modal-cancel" disabled={busy} onClick={()=>setShowDemo(false)}>Отмена</button></section></div>}</Shell>
}

function Empty({onCreate}:{onCreate:()=>void}) {return <section className="empty"><div className="empty-visual"><div className="stack one"/><div className="stack two"/><div className="stack main"><Plus/></div></div><h2>Start with your data</h2><p>Choose a labeling mode, import a source file, and make decisions with a swipe.</p><button className="primary" onClick={onCreate}><Plus/>New dataset</button></section>}

const deleteActionWidth = 64

function DatasetRow({dataset,revealed,deleting,onReveal,onOpen,onDelete}:{
  dataset:Dataset;revealed:boolean;deleting:boolean;onReveal:(open:boolean)=>void;onOpen:()=>void;onDelete:()=>void
}) {
  const x = useMotionValue(0)
  const visibility = useTransform(x,value=>value < -.5 ? 'visible' : 'hidden')
  const dragged = useRef(false)
  const reduced = useReducedMotion()
  const width = revealed ? -deleteActionWidth : 0
  useEffect(()=>{
    const animation = animate(x,width,{duration:reduced ? 0 : .18})
    return ()=>animation.stop()
  },[x,width,reduced])

  const {stats,status,progress} = dataset
  const reviewed = stats.total - stats.unlabeled
  const video = dataset.kind === 'video' || dataset.kind === 'item_transition'
  const detail = status === 'ready'
    ? `${reviewed.toLocaleString()} of ${stats.total.toLocaleString()} ${dataset.kind==='video'?'labeled':'reviewed'}`
    : !video ? 'JSONL or CSV'
    : status === 'processing' || status === 'queued' ? `Extracting · ${Math.round(progress*100)}%`
    : status === 'error' ? 'Needs attention'
    : `${dataset.videos.length} video${dataset.videos.length===1?'':'s'}`

  return <div className="dataset-swipe" data-dataset-id={dataset.id}>
    <motion.button className="dataset-row" style={{x}} drag={deleting ? false : 'x'}
      dragConstraints={{left:-deleteActionWidth,right:0}} dragElastic={0} dragMomentum={false}
      onPointerDown={()=>{dragged.current=false}}
      onDragStart={()=>{dragged.current=true}}
      onDragEnd={(_,info)=>{
        const offset = info.offset.x
        const show = offset < -20 || (offset <= 20 && revealed)
        if (show === revealed) animate(x,width,{duration:reduced ? 0 : .18})
        else onReveal(show)
      }}
      onKeyDown={event=>{
        if (!deleting && ['ArrowLeft','ArrowRight','Escape'].includes(event.key)) {
          event.preventDefault()
          onReveal(event.key==='ArrowLeft')
        }
      }}
      onClick={event=>{
        if (deleting || (dragged.current && event.detail !== 0)) return
        if (revealed) onReveal(false)
        else onOpen()
      }}>
      <div className="dataset-icon">{video?<FileVideo2/>:<FileText/>}</div>
      <div className="dataset-copy">
        <strong>{dataset.name}</strong><span>{detail}</span>
        <div className="mini-progress"><i style={{width:`${(stats.total ? reviewed/stats.total : progress)*100}%`}}/></div>
      </div>
      {dataset.delete_after?<Clock3 className="danger-icon"/>:<ChevronRight className="chevron"/>}
    </motion.button>
    <motion.button className="dataset-delete" style={{visibility}} aria-label={`Delete ${dataset.name}`}
      disabled={!revealed||deleting} aria-hidden={!revealed} onClick={onDelete}><Trash2/></motion.button>
  </div>
}

function Home({open,create,logout}:{open:(dataset:Dataset)=>void;create:()=>void;logout:()=>void}) {
  const [datasets,setDatasets] = useState<Dataset[]|null>(null)
  const [revealed,setRevealed] = useState<string|null>(null)
  const [deleting,setDeleting] = useState<string|null>(null)
  const [notice,setNotice] = useState('')
  useEffect(()=>{api.datasets().then(setDatasets).catch(()=>setDatasets([]))},[])
  useEffect(()=>{
    if (!revealed) return
    const dismiss = (event:PointerEvent) => {
      if ((event.target as Element).closest('.dataset-swipe')?.getAttribute('data-dataset-id') !== revealed) setRevealed(null)
    }
    document.addEventListener('pointerdown',dismiss)
    return ()=>document.removeEventListener('pointerdown',dismiss)
  },[revealed])

  async function remove(id:string) {
    if (revealed !== id || deleting) return
    setDeleting(id)
    setNotice('')
    try {
      await api.remove(id)
      setDatasets(list=>list?.filter(dataset=>dataset.id!==id) ?? null)
      setRevealed(current=>current===id ? null : current)
      if (getRole()==='demo') logout()
    } catch (reason) {
      setNotice((reason as Error).message)
    } finally {
      setDeleting(null)
    }
  }

  return <Shell onLogout={logout}>
    <section className="home-head">
      <div><p className="eyebrow">LIBRARY</p><h1>Datasets</h1></div>
      <button className="round-add" onClick={create}><Plus/></button>
    </section>
    {datasets===null ? <div className="skeleton-list"><i/><i/><i/></div>
      : datasets.length===0 ? <Empty onCreate={create}/>
      : <section className="dataset-list">{datasets.map(dataset=><DatasetRow key={dataset.id} dataset={dataset}
          revealed={revealed===dataset.id} deleting={deleting===dataset.id}
          onReveal={show=>setRevealed(current=>show ? dataset.id : current===dataset.id ? null : current)}
          onOpen={()=>open(dataset)} onDelete={()=>void remove(dataset.id)}/>)}</section>}
    {notice && <button className="toast" onClick={()=>setNotice('')}>{notice}</button>}
  </Shell>
}

function ModeChooser({back,choose,video}:{back:()=>void;choose:(kind:DatasetKind)=>void;video:()=>void}) {
  return <Shell onBack={back}><section className="mode-page"><p className="eyebrow">NEW DATASET</p><h1>Choose a labeling mode</h1><p className="lede">One focused workflow for each kind of training data.</p><div className="mode-list"><button onClick={video}><i><FileVideo2/></i><span><strong>Video Frame Labeling</strong><small>Rate individual frames or mark changes between items.</small></span><ChevronRight/></button><button onClick={()=>choose('preference')}><i><FileText/></i><span><strong>Preference Labeling</strong><small>Compare two responses and choose the stronger one.</small></span><ChevronRight/></button><button onClick={()=>choose('response')}><i><FileText/></i><span><strong>Response Labeling (KTO)</strong><small>Evaluate individual model responses</small></span><ChevronRight/></button><button onClick={()=>choose('classification')}><i><FileText/></i><span><strong>Text Classification</strong><small>Classify texts into custom categories</small></span><ChevronRight/></button></div></section></Shell>
}

function VideoModeChooser({back,choose}:{back:()=>void;choose:(kind:DatasetKind)=>void}) {
  return <Shell onBack={back}><section className="mode-page"><h1>Video Frame Labeling</h1><div className="mode-list">
    <button onClick={()=>choose('video')}><i><FileVideo2/></i><span><strong>Frame Quality</strong><small>Label individual frames GOOD or BAD.</small></span><ChevronRight/></button>
    <button onClick={()=>choose('item_transition')}><i><FileVideo2/></i><span><strong>Item Transition</strong><small>Label where the video switches to another item.</small></span><ChevronRight/></button>
  </div></section></Shell>
}

function Create({datasetKind,back,onCreated}:{datasetKind:DatasetKind;back:()=>void;onCreated:(id:string)=>void}) {
  const [name,setName]=useState(''),[leftCategory,setLeftCategory]=useState(''),[rightCategory,setRightCategory]=useState(''),[interval,setInterval]=useState(2),[busy,setBusy]=useState(false),[error,setError]=useState('')
  const isDemo=getRole()==='demo',isPreference=datasetKind==='preference',isResponse=datasetKind==='response',isClassification=datasetKind==='classification',isTransition=datasetKind==='item_transition',isText=datasetKind!=='video'&&!isTransition
  const submit=async(event:React.FormEvent)=>{event.preventDefault();setBusy(true);setError('');if(isClassification&&(!leftCategory.trim()||!rightCategory.trim()||leftCategory.trim()===rightCategory.trim())){setError('Enter two distinct category names');setBusy(false);return}try{const dataset=await api.create(name,interval,datasetKind,leftCategory,rightCategory);onCreated(dataset.id)}catch(reason){setError((reason as Error).message);setBusy(false)}}
  return <Shell onBack={back}><section className="form-page"><p className="eyebrow">{isDemo?'DEMO DATASET':isPreference?'PREFERENCE LABELING':isResponse?'RESPONSE LABELING':isClassification?'TEXT CLASSIFICATION':isTransition?'ITEM TRANSITION':'VIDEO FRAME LABELING'}</p><h1>{isText?'Name your dataset':'Set the rhythm'}</h1><p className="lede">{isPreference?'Import a JSONL or CSV file with prompts and two candidate responses.':isResponse?'Import a JSONL or CSV file with prompts and individual completions.':isClassification?'Import a JSONL or CSV file with texts.':isTransition?'Generate candidates from your video or import a candidate manifest.':isDemo?'Demo accepts one video up to 250 MB.':'You can upload multiple videos after this step.'}</p><form onSubmit={submit}><label>Dataset name<input required maxLength={80} value={name} onChange={event=>setName(event.target.value)} placeholder={isText?'Helpful answers, v1':'Street scenes, v1'}/></label>{isClassification&&<><label>Left category<input required maxLength={80} value={leftCategory} onChange={event=>setLeftCategory(event.target.value)} placeholder="NEGATIVE"/></label><label>Right category<input required maxLength={80} value={rightCategory} onChange={event=>setRightCategory(event.target.value)} placeholder="POSITIVE"/></label></>}{!isText&&<fieldset><legend>{isTransition?'Automatic candidate step':'Frame interval'}</legend><div className="segmented">{[1,2,5,10].map(value=><button type="button" className={interval===value?'active':''} onClick={()=>setInterval(value)} key={value}>{value}s</button>)}</div><p className="hint">One {isTransition?'candidate':'frame'} every {interval} second{interval===1?'':'s'}.</p></fieldset>}{error&&<p className="error">{error}</p>}<button className="primary wide" disabled={busy||!name.trim()||(isClassification&&(!leftCategory.trim()||!rightCategory.trim()||leftCategory.trim()===rightCategory.trim()))}>{busy?'Creating…':'Create dataset'}</button></form></section></Shell>
}

function DatasetPage({id,back,label}:{id:string;back:()=>void;label:(kind:DatasetKind)=>void}) {
  const [data,setData]=useState<Dataset|null>(null),[files,setFiles]=useState<File[]>([]),[upload,setUpload]=useState<number|null>(null),[error,setError]=useState('')
  const isDemo=getRole()==='demo'
  const load=()=>api.dataset(id).then(setData).catch(reason=>setError(reason.message))
  useEffect(()=>{void load();const timer=setInterval(()=>{if((data?.kind==='video'||data?.kind==='item_transition')&&(data.status==='processing'||data.status==='queued'))void load()},1200);return()=>clearInterval(timer)},[id,data?.kind,data?.status])
  const chooseVideo=(list:FileList|null)=>{const selected=Array.from(list||[]);if(isDemo&&selected[0]?.size>250*1024*1024){setFiles([]);setError('Demo video must be 250 MB or smaller');return}setError('');setFiles(isDemo?selected.slice(0,1):selected)}
  const choosePreference=(list:FileList|null)=>{const file=list?.[0];if(!file){setFiles([]);return}if(file.size>250*1024*1024&&isDemo){setFiles([]);setError('Demo preference file must be 250 MB or smaller');return}if(!/\.(jsonl|csv)$/i.test(file.name)){setFiles([]);setError('Choose a .jsonl or .csv file');return}setError('');setFiles([file])}
  const startVideo=async()=>{setError('');try{if(files.length){setUpload(0);await api.upload(id,files,setUpload);setFiles([]);setUpload(null)}await api.process(id);await load()}catch(reason){setError((reason as Error).message);setUpload(null)}}
  const startPreference=async()=>{if(!files[0])return;setError('');setUpload(0);try{await api.importPreferences(id,files[0],setUpload);setFiles([]);setUpload(null);await load()}catch(reason){setError((reason as Error).message);setUpload(null)}}
  if(!data)return <Shell onBack={back}><div className="page-loader"/></Shell>
  if(data.kind==='item_transition')return <Shell onBack={back}><TransitionUpload data={data} reload={load} onReady={()=>label('item_transition')}/></Shell>
  if(data.status==='ready'){
    if(data.kind!=='video'){const stats=data.stats as PreferenceStats;return <Shell onBack={back}><section className="ready-page"><div className="ready-hero"><Check/></div><p className="eyebrow">{data.kind==='response'?'READY TO EVALUATE':data.kind==='classification'?'READY TO CLASSIFY':'READY TO COMPARE'}</p><h1>{stats.total.toLocaleString()} {data.kind==='response'?'responses':data.kind==='classification'?'texts':'pairs'}</h1><p>{data.kind==='response'?'Swipe left for BAD or right for GOOD. Skip is available.':data.kind==='classification'?`Swipe left for ${data.left_category} or right for ${data.right_category}. Skip is available.`:'Choose response A or B with a swipe. Skip is available when neither answer should win.'}</p><div className="stats preference-stats"><div><strong>{stats.a}</strong><span>{data.kind==='response'?'Bad':data.kind==='classification'?data.left_category:'Response A'}</span></div><div><strong>{stats.b}</strong><span>{data.kind==='response'?'Good':data.kind==='classification'?data.right_category:'Response B'}</span></div><div><strong>{stats.skipped}</strong><span>Skipped</span></div></div><button className="primary wide" onClick={()=>label(data.kind)}>Continue labeling</button></section></Shell>}
    const stats=data.stats as VideoStats;return <Shell onBack={back}><section className="ready-page"><div className="ready-hero"><Check/></div><p className="eyebrow">READY TO LABEL</p><h1>{stats.total.toLocaleString()} frames</h1><p>Extracted from {data.videos.length} video{data.videos.length===1?'':'s'} at {data.interval_sec}s intervals.</p><div className="stats"><div><strong>{stats.good}</strong><span>Good</span></div><div><strong>{stats.bad}</strong><span>Bad</span></div><div><strong>{stats.unlabeled}</strong><span>Left</span></div></div><button className="primary wide" onClick={()=>label('video')}>Continue labeling</button></section></Shell>
  }
  if(data.kind!=='video')return <Shell onBack={back}><section className="upload-page"><p className="eyebrow">{isDemo?'DEMO · ONE FILE':data.kind==='response'?'IMPORT RESPONSES':data.kind==='classification'?'IMPORT TEXTS':'IMPORT PREFERENCES'}</p><h1>{data.name}</h1><p className="lede">{data.kind==='classification'?<>Each record needs <code>text</code>.</>:<>Each record needs <code>prompt</code> and {data.kind==='response'?<code>completion</code>:<><code>response_a</code> and <code>response_b</code></>}.</>}</p><label className="dropzone"><input type="file" onChange={event=>choosePreference(event.target.files)}/><Upload/>{files.length?<><strong>{files[0].name}</strong><span>{(files[0].size/1024).toFixed(1)} KB</span></>:<><strong>Choose JSONL or CSV</strong><span>{isDemo?'One file · max 250 MB':data.kind==='response'?'UTF-8 · prompt, completion':data.kind==='classification'?'UTF-8 · text':'UTF-8 · prompt, response_a, response_b'}</span></>}</label>{upload!==null&&<div className="upload-progress"><i style={{width:`${upload*100}%`}}/><span>Importing {Math.round(upload*100)}%</span></div>}{error&&<p className="error">{error}</p>}<button className="primary wide" disabled={!files.length||upload!==null} onClick={startPreference}>{upload!==null?'Importing…':data.kind==='response'?'Import responses':data.kind==='classification'?'Import texts':'Import pairs'}</button></section></Shell>
  const processing=data.status==='processing'||data.status==='queued',phaseTitle=data.processing_phase==='thumbnails'?'Creating thumbnails':data.processing_phase==='extracting'?'Extracting frames':'Preparing videos'
  return <Shell onBack={back}><section className="upload-page"><p className="eyebrow">{processing?'PROCESSING VIDEO':isDemo?'DEMO · ONE VIDEO':'ADD SOURCE VIDEO'}</p><h1>{data.name}</h1>{processing?<><div className="processing-orb"><svg viewBox="0 0 120 120"><circle cx="60" cy="60" r="52"/><circle className="value" cx="60" cy="60" r="52" pathLength="100" style={{strokeDashoffset:100-data.progress*100}}/></svg><strong>{Math.round(data.progress*100)}%</strong></div><h2>{phaseTitle}</h2>{data.stage_total>0&&<p className="process-count">{data.stage_current.toLocaleString()} of ~{data.stage_total.toLocaleString()} frames</p>}<p className="lede center">You can leave this page. Processing continues on the server.</p></>:<><label className="dropzone"><input type="file" accept="video/*,.mkv" multiple={!isDemo} onChange={event=>chooseVideo(event.target.files)}/><Upload/>{files.length?<><strong>{files.length} video{files.length===1?'':'s'} selected</strong><span>{files.map(file=>file.name).join(' · ')}</span></>:<><strong>Choose {isDemo?'a video':'videos'}</strong><span>{isDemo?'MP4, MOV, WebM, AVI or MKV · max 250 MB':'MP4, MOV, WebM, AVI or MKV'}</span></>}</label>{data.videos.length>0&&<div className="file-list">{data.videos.map(video=><div key={video.id}><FileVideo2/><span><strong>{video.original_name}</strong><small>{(video.size_bytes/1024/1024).toFixed(1)} MB</small></span><Check/></div>)}</div>}{upload!==null&&<div className="upload-progress"><i style={{width:`${upload*100}%`}}/><span>Uploading {Math.round(upload*100)}%</span></div>}{error&&<p className="error">{error}</p>}<button className="primary wide" disabled={!files.length&&data.videos.length===0||upload!==null} onClick={startVideo}>{upload!==null?'Uploading…':data.status==='error'?'Try again':'Extract frames'}</button></>}</section></Shell>
}

export function App() {
  const [logged,setLogged]=useState(!!getToken()),[screen,setScreen]=useState<Screen>({kind:'home'});useReducedMotion()
  useEffect(()=>{const out=()=>setLogged(false);addEventListener('dataswipe:logout',out);return()=>removeEventListener('dataswipe:logout',out)},[])
  const logout=()=>{clearToken();setLogged(false)}
  if(!logged)return <Login onDone={()=>setLogged(true)}/>
  const key=screen.kind+('id'in screen?screen.id:'')+('datasetKind'in screen?screen.datasetKind:'')
  return <motion.div key={key} initial={{opacity:0}} animate={{opacity:1}} transition={{duration:.18}}>{screen.kind==='home'&&<Home logout={logout} create={()=>setScreen({kind:'mode'})} open={dataset=>setScreen(dataset.status==='ready'?{kind:'label',id:dataset.id,datasetKind:dataset.kind}:{kind:'dataset',id:dataset.id})}/>} {screen.kind==='mode'&&<ModeChooser back={()=>setScreen({kind:'home'})} video={()=>setScreen({kind:'video-mode'})} choose={datasetKind=>setScreen({kind:'create',datasetKind})}/>} {screen.kind==='video-mode'&&<VideoModeChooser back={()=>setScreen({kind:'mode'})} choose={datasetKind=>setScreen({kind:'create',datasetKind})}/>} {screen.kind==='create'&&<Create datasetKind={screen.datasetKind} back={()=>setScreen({kind:screen.datasetKind==='video'||screen.datasetKind==='item_transition'?'video-mode':'mode'})} onCreated={id=>setScreen({kind:'dataset',id})}/>} {screen.kind==='dataset'&&<DatasetPage id={screen.id} back={()=>setScreen({kind:'home'})} label={datasetKind=>setScreen({kind:'label',id:screen.id,datasetKind})}/>} {screen.kind==='label'&&(screen.datasetKind==='video'?<Labeler datasetId={screen.id} onBack={()=>setScreen({kind:'home'})}/>:screen.datasetKind==='item_transition'?<TransitionLabeler datasetId={screen.id} onBack={()=>setScreen({kind:'home'})}/>:<PreferenceLabeler datasetId={screen.id} response={screen.datasetKind==='response'} classification={screen.datasetKind==='classification'} onBack={()=>setScreen({kind:'home'})}/>)}</motion.div>
}
