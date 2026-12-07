import type { Dataset, Frame, Label, Preference, PreferenceChoice, TransitionCard, TransitionLabel } from './types'

const TOKEN = 'dataswipe.token'
const ROLE = 'dataswipe.role'
export const getToken = () => localStorage.getItem(TOKEN)
export const getRole = () => localStorage.getItem(ROLE) as 'owner'|'demo'|null
export const clearToken = () => {localStorage.removeItem(TOKEN);localStorage.removeItem(ROLE)}
const saveSession = (token:string,role:'owner'|'demo') => {localStorage.setItem(TOKEN,token);localStorage.setItem(ROLE,role)}
export const transitionImage = (id:string,path:string) =>
  `/api/datasets/${id}/transition-frames/${path.split('/').pop()}?token=${encodeURIComponent(getToken() || '')}`
export const transitionPlayback = (id:string,video:string) =>
  `/api/datasets/${id}/videos/${video}/playback?token=${encodeURIComponent(getToken() || '')}`
export const mediaUrl = (datasetId:string, kind:'frame'|'thumb', frameId:string) => `/media/${datasetId}/${kind}/${frameId}?token=${encodeURIComponent(getToken() || '')}`

async function request<T>(path:string, options:RequestInit = {}):Promise<T> {
  const headers = new Headers(options.headers)
  if (!(options.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  const token = getToken(); if (token) headers.set('Authorization', `Bearer ${token}`)
  const response = await fetch(path, {...options, headers})
  if (response.status === 401) { clearToken(); window.dispatchEvent(new Event('dataswipe:logout')) }
  if (!response.ok) { let message = 'Something went wrong'; try { message = (await response.json()).detail || message } catch {} throw new Error(message) }
  return response.json()
}

export const api = {
  async login(username:string,password:string) { const result = await request<{token:string;role:'owner'}>('/api/login', {method:'POST', body:JSON.stringify({username,password})}); saveSession(result.token,result.role) },
  async demo() { const result = await request<{token:string;role:'demo'}>('/api/demo/start', {method:'POST'}); saveSession(result.token,result.role) },
  session: () => request<{role:'owner'|'demo'}>('/api/session'),
  datasets: () => request<Dataset[]>('/api/datasets'),
  dataset: (id:string) => request<Dataset>(`/api/datasets/${id}`),
  create: (name:string, interval_sec:number, kind:Dataset['kind'], left_category?:string, right_category?:string) => request<Dataset>('/api/datasets', {method:'POST', body:JSON.stringify({name, interval_sec, kind, left_category, right_category})}),
  upload: (id:string, files:File[], onProgress:(n:number)=>void) => new Promise<void>((resolve,reject) => { const xhr = new XMLHttpRequest(); const data = new FormData(); files.forEach(f=>data.append('files',f)); xhr.open('POST',`/api/datasets/${id}/videos`); xhr.setRequestHeader('Authorization',`Bearer ${getToken()}`); xhr.upload.onprogress=e=>onProgress(e.lengthComputable ? e.loaded/e.total : 0); xhr.onload=()=>{if(xhr.status<300){resolve();return}let message='Upload failed';try{message=JSON.parse(xhr.responseText).detail||message}catch{}reject(new Error(message))}; xhr.onerror=()=>reject(new Error('Network error during upload')); xhr.send(data) }),
  process: (id:string) => request(`/api/datasets/${id}/process`, {method:'POST'}),
  processTransitions: (id:string, manifest?:File) => {
    const body = new FormData()
    if (manifest) body.append('manifest', manifest)
    return request(`/api/datasets/${id}/transitions/process`, {method:'POST', body})
  },
  transitions: (id:string) => request<TransitionCard[]>(`/api/datasets/${id}/transitions`),
  transitionDecision: (id:string, cardId:string, label:TransitionLabel, refined_ms:number|null, action_id:string) =>
    request<{saved:boolean}>(`/api/datasets/${id}/transitions/${cardId}/decision`, {method:'PUT',body:JSON.stringify({label,refined_ms,action_id})}),
  frames: (id:string) => request<Frame[]>(`/api/datasets/${id}/frames`),
  preferences: (id:string) => request<Preference[]>(`/api/datasets/${id}/preferences`),
  importPreferences: (id:string, file:File, onProgress:(n:number)=>void) => uploadFile(`/api/datasets/${id}/preferences/import`,'file',file,onProgress),
  label: (id:string, frameId:string, label:Label, action_id:string) => request(`/api/datasets/${id}/frames/${frameId}/label`, {method:'PUT',body:JSON.stringify({label,action_id})}),
  preferenceChoice: (id:string, preferenceId:string, choice:PreferenceChoice, action_id:string) => request(`/api/datasets/${id}/preferences/${preferenceId}/choice`, {method:'PUT',body:JSON.stringify({choice,action_id})}),
  undo: (id:string) => request<{frame_id:string,label:Label}|{preference_id:string,choice:PreferenceChoice}|{card_id:string,label:TransitionLabel,refined_ms:number|null}>(`/api/datasets/${id}/undo`, {method:'POST'}),
  keep: (id:string) => request(`/api/datasets/${id}/keep`, {method:'POST'}),
  remove: (id:string) => request(`/api/datasets/${id}`, {method:'DELETE'}),
}

function uploadFile(path:string, field:string, file:File, onProgress:(n:number)=>void) {
  return new Promise<void>((resolve,reject) => { const xhr = new XMLHttpRequest(); const data = new FormData(); data.append(field,file); xhr.open('POST',path); xhr.setRequestHeader('Authorization',`Bearer ${getToken()}`); xhr.upload.onprogress=e=>onProgress(e.lengthComputable?e.loaded/e.total:0); xhr.onload=()=>{if(xhr.status<300){resolve();return}let message='Import failed';try{message=JSON.parse(xhr.responseText).detail||message}catch{}reject(new Error(message))};xhr.onerror=()=>reject(new Error('Network error during import'));xhr.send(data) })
}

export async function download(path:string, filename:string) {
  const response = await fetch(path,{headers:{Authorization:`Bearer ${getToken()}`}})
  if (!response.ok) {let message='Export failed';try{message=(await response.json()).detail||message}catch{}throw new Error(message)}
  const source=await response.blob()
  const blob=filename.toLowerCase().endsWith('.jsonl')?new Blob([source],{type:'application/jsonl;charset=utf-8'}):source
  const url=URL.createObjectURL(blob), a=document.createElement('a'); a.href=url;a.download=filename;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)
}
