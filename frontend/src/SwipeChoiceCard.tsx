import { useCallback, useEffect, useRef, type ReactNode } from 'react'
import { animate, motion, PanInfo, useMotionValue, useReducedMotion, useTransform } from 'framer-motion'

export type DecisionRequest = {choice:'A'|'B';nonce:number}|null

export function SwipeChoiceCard({content,next,onDecision,request,onRequestHandled}:{content:ReactNode;next?:ReactNode;onDecision:(choice:"A"|"B")=>void;request:DecisionRequest;onRequestHandled:()=>void}) {
 const x=useMotionValue(0),rotate=useTransform(x,[-300,300],[-9,9]),leftGlow=useTransform(x,[-120,-15],[1,0]),rightGlow=useTransform(x,[15,120],[0,1]),reduced=useReducedMotion()
 const nextOpacity=useTransform(x,[-180,-18,0,18,180],[1,.1,0,.1,1]),nextScale=useTransform(x,[-180,0,180],[1,.958,1]),nextY=useTransform(x,[-180,0,180],[0,10,0]),nextFilter=useTransform(x,[-180,0,180],['blur(0px)','blur(2.5px)','blur(0px)'])
 const flying=useRef(false),cardRef=useRef<HTMLDivElement>(null)
 const fly=useCallback(async(choice:'A'|'B')=>{if(flying.current)return;flying.current=true;onRequestHandled();const direction=choice==='B'?1:-1,target=direction*Math.max(window.innerWidth*1.25,520),cardWidth=cardRef.current?.getBoundingClientRect().width||window.innerWidth,clearDistance=(window.innerWidth+cardWidth)/2+2;let committed=false;const commit=()=>{if(committed)return;committed=true;onDecision(choice)},unsubscribe=x.on('change',value=>{if(direction*value>=clearDistance)commit()});if(direction*x.get()>=clearDistance)commit();try{await animate(x,target,reduced?{duration:.01}:{type:'spring',stiffness:235,damping:27,mass:.78})}finally{unsubscribe();commit()}},[onDecision,onRequestHandled,reduced,x])
 useEffect(()=>{if(request)void fly(request.choice)},[request?.nonce])
 const end=(_:unknown,info:PanInfo)=>{const score=info.offset.x+info.velocity.x*.12;if(score>105)void fly('B');else if(score< -105)void fly('A');else animate(x,0,reduced?{duration:.01}:{type:'spring',stiffness:420,damping:31})}
 return <div className="preference-deck">{next&&<motion.div className="preference-card preference-next" style={{opacity:nextOpacity,scale:nextScale,y:nextY,filter:nextFilter}}>{next}</motion.div>}<motion.div ref={cardRef} className="preference-card preference-active" style={{x,rotate}} drag="x" dragConstraints={{left:0,right:0}} dragElastic={.82} onDragEnd={end} whileDrag={{scale:reduced?1:1.012}}>{content}<motion.i className="preference-glow glow-a" style={{opacity:leftGlow}}/><motion.i className="preference-glow glow-b" style={{opacity:rightGlow}}/></motion.div></div>
}
