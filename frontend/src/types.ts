export type Label = 'GOOD' | 'BAD' | 'UNLABELED'
export type Frame = {id:string; video_id:string; frame_index:number; filename:string; timestamp_sec:number; label:Label; updated_at:string}
export type Video = {id:string; original_name:string; duration_sec:number|null; width:number|null; height:number|null; size_bytes:number; status:string; error:string|null}
export type Dataset = {id:string; name:string; interval_sec:number; status:'draft'|'uploading'|'queued'|'processing'|'ready'|'error'; progress:number; processing_phase:'preparing'|'extracting'|'thumbnails'|'complete'|null; stage_current:number; stage_total:number; error:string|null; created_at:string; updated_at:string; delete_after:string|null; stats:{total:number;good:number;bad:number;unlabeled:number}; videos:Video[]}
