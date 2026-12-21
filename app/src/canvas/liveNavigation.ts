import {useEffect,useRef,useState} from "react";
import type {Workspace} from "./useWorkspace";

export type Destination={key:string;at:number;id:string;pageId:string;thread:string};
export const watchEvent="swissui-watch-changed";
export const watchEnabled=()=>localStorage.getItem("canvas.watch")!=="0";
export const editing=()=>!!document.querySelector('dialog[open],[role="dialog"]:not([hidden]),.cv-dialog')||
  !!document.activeElement?.closest('textarea,input:not([type=button],[type=checkbox],[type=range]),[contenteditable=true]');

// One subscription for Studio, Bildstudio and the design canvas. Never open a tab from browser script.
export function useLiveNavigation(show:(target:Destination)=>boolean){
  const latest=useRef(show); latest.current=show;
  const [tab]=useState(()=>crypto.randomUUID());
  useEffect(()=>{
    let active=true,timer=0,generation=0,pressed=false,setup=true;
    let since=Date.now()-20000;
    const post=(fields:Record<string,unknown>,keepalive=false)=>fetch("/api/canvas",{method:"POST",keepalive,
      headers:{"Content-Type":"application/json","X-SwissUI":"canvas"},
      body:JSON.stringify({action:"watch",tab,enabled:watchEnabled(),...fields})});
    async function read(){
      const ticket=++generation;
      clearTimeout(timer);
      try{
        const response=await post({setup});
        if(!response.ok)throw Error("Live-Status nicht verfügbar");
        const {target}=await response.json() as {target?:Destination};
        if(!active||generation!==ticket)return;
        setup=false;
        if(!pressed && watchEnabled() && target && target.at*1000>=since &&
           sessionStorage.getItem("canvas.destination")!==target.key && !editing() && latest.current(target)){
          sessionStorage.setItem("canvas.destination",target.key);
        }
      }catch{/* Offline editing can continue. */}
      if(active&&generation===ticket&&(watchEnabled()||setup))
        timer=window.setTimeout(read,document.hidden?2200:390);
    }
    function changed(e:Event){
      if(e instanceof StorageEvent&&e.key!=="canvas.watch")return;
      since=Date.now();setup=true;void read();
    }
    function leave(){
      ++generation;clearTimeout(timer);
      void post({leave:true},true).catch(()=>{});
    }
    const down=()=>{pressed=true;};
    const up=()=>{pressed=false;};
    const refresh=()=>{if(watchEnabled())void read();};
    void read();
    window.addEventListener("storage",changed);
    window.addEventListener(watchEvent,changed);
    window.addEventListener("pointerdown",down,true);
    window.addEventListener("pointerup",up,true);
    window.addEventListener("pointercancel",up,true);
    window.addEventListener("blur",up);
    window.addEventListener("pagehide",leave);
    window.addEventListener("pageshow",refresh);
    document.addEventListener("visibilitychange",refresh);
    return ()=>{
      active=false;clearTimeout(timer);
      window.removeEventListener("storage",changed);
      window.removeEventListener(watchEvent,changed);
      window.removeEventListener("pointerdown",down,true);
      window.removeEventListener("pointerup",up,true);
      window.removeEventListener("pointercancel",up,true);
      window.removeEventListener("blur",up);
      window.removeEventListener("pagehide",leave);
      window.removeEventListener("pageshow",refresh);
      document.removeEventListener("visibilitychange",refresh);
    };
  },[tab]);
}

export function useFollowDestination(target:Destination|undefined,ws:Workspace|undefined,blocked:boolean,
  open:(id:string,action:string,name?:string,page?:string)=>Promise<void>,done:()=>void){
  const current=useRef({open,done,ws,blocked});
  current.current={open,done,ws,blocked};
  useEffect(()=>{
    if(!target)return;
    let timer=0,active=true;
    function attempt(){
      if(!active||!target)return;
      const {open,done,ws,blocked}=current.current;
      if(!watchEnabled()||Date.now()-target.at*1000>20000)return done();
      if(ws?.id===target.id&&ws.pageId===target.pageId)return done();
      if(blocked||editing()){
        timer=window.setTimeout(attempt,250);return;
      }
      void open(target.id,"open",undefined,target.pageId);
      done();
    }
    timer=window.setTimeout(attempt,30);
    return ()=>{active=false;clearTimeout(timer);};
  },[target]);
}
