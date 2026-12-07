export type Label = 'GOOD' | 'BAD' | 'UNLABELED'
export type Frame = {id:string; video_id:string; frame_index:number; filename:string; timestamp_sec:number; label:Label; updated_at:string}
export type Video = {id:string; original_name:string; duration_sec:number|null; width:number|null; height:number|null; size_bytes:number; status:string; error:string|null}
export type PreferenceChoice = 'A'|'B'|'SKIP'|'UNLABELED'
export type Preference = {id:string; position:number; prompt:string; response_a:string; response_b:string; choice:PreferenceChoice; updated_at:string}
export type VideoStats = {total:number;good:number;bad:number;unlabeled:number}
export type PreferenceStats = {total:number;a:number;b:number;skipped:number;unlabeled:number}
export type Dataset = {id:string; name:string; kind:'video'|'preference'|'response'|'classification'|'item_transition'; interval_sec:number; left_category:string|null; right_category:string|null; status:'draft'|'uploading'|'queued'|'processing'|'ready'|'error'; progress:number; processing_phase:'preparing'|'extracting'|'thumbnails'|'complete'|null; stage_current:number; stage_total:number; error:string|null; created_at:string; updated_at:string; delete_after:string|null; stats:VideoStats|PreferenceStats; videos:Video[]}

export type TransitionLabel = 'NEW_ITEM'|'SAME_ITEM'|'NO_PRODUCT'|'UNCERTAIN'|'SKIP'|'UNLABELED'
export type ContextFrame = {timestamp_ms:number; path:string}
export type TransitionCard = {
  id:string; video_id:string; video_name:string; candidate_ms:number; refined_ms:number|null
  clip_start_ms:number; clip_end_ms:number; label:TransitionLabel; transcript:string|null
  before:ContextFrame[]; after:ContextFrame[]
}
