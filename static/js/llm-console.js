"use strict";

if(window.opener) window.opener=null;
const $ = selector => document.querySelector(selector);
const SESSION_STORE_KEY = "stats.session";
const serverId = new URLSearchParams(location.search).get("server") || "";
const encoder = new TextEncoder();
let token = null;
let sessionKey = null;
let refreshTimer = null;
let refreshing = false;
let priorLines = [];
let remoteTarget = "";
let remoteName = "";
const DISPLAY_STORE_KEY = "stats.console-display";
const FONT_SIZES = [50, 65, 80, 90, 100, 115, 130, 150];
const DEFAULT_DISPLAY = {wrap: true, timestamps: true, autoScroll: true, font: 4};
let display = {...DEFAULT_DISPLAY};
let modalFont = 4;
let modalOpener = null;

function decodeUrlBytes(value){
  const padded=value.replace(/-/g,"+").replace(/_/g,"/")+"=".repeat((4-value.length%4)%4);
  const binary=atob(padded),bytes=new Uint8Array(binary.length);
  for(let index=0;index<binary.length;index++) bytes[index]=binary.charCodeAt(index);
  return bytes;
}

function setNotice(message){
  $("#console-notice").textContent=message;
}

function text(node,value){
  if(node) node.textContent=String(value??"");
}

function setStatus(value){
  const node=$("#console-status");
  const state=["running","starting","failed","stopped","disabled","suspended"].includes(value)?value:"unknown";
  node.dataset.state=state;
  node.textContent=state.toUpperCase();
}

function readSession(){
  let stored;
  try{stored=JSON.parse(sessionStorage.getItem(SESSION_STORE_KEY)||"null");}
  catch(_){stored=null;}
  if(!stored||typeof stored.token!=="string"||stored.token.length<32||
     typeof stored.key!=="string") throw Error("Session not available. Open the console from the signed-in dashboard.");
  token=stored.token;
  const raw=decodeUrlBytes(stored.key);
  if(raw.length!==32) throw Error("Stored dashboard session is invalid. Sign in again.");
  return crypto.subtle.importKey("raw",raw,"AES-GCM",false,["encrypt","decrypt"])
    .then(key=>{sessionKey=key;});
}

function encodeUrlBytes(bytes){
  let value="";
  for(const byte of bytes) value+=String.fromCharCode(byte);
  return btoa(value).replace(/\+/g,"-").replace(/\//g,"_").replace(/=+$/,"");
}
async function consoleRequest(path,method="GET",payload={}){
  let body;
  if(method!=="GET"){
    const iv=crypto.getRandomValues(new Uint8Array(12));
    const ct=await crypto.subtle.encrypt({name:"AES-GCM",iv,
      additionalData:encoder.encode(`${token}:${method}:${path}`)},
    sessionKey,encoder.encode(JSON.stringify(payload)));
    body=JSON.stringify({enc:1,iv:encodeUrlBytes(iv),ct:encodeUrlBytes(new Uint8Array(ct))});
  }
  const response=await fetch(path,{
    method,body,
    headers:{Authorization:`Bearer ${token}`,"Content-Type":"application/json"},
    cache:"no-store",
    credentials:"omit"
  });
  let result;
  try{result=await response.json();}catch(_){result=null;}
  if(response.status===401){
    try{sessionStorage.removeItem(SESSION_STORE_KEY);}catch(_){/* Storage may be unavailable. */}
    throw Error("Dashboard session expired. Sign in again and reopen this console.");
  }
  if(result?.enc===1){
    const aad=encoder.encode(`${token}:${method}:${path.split("?")[0]}`);
    const clear=await crypto.subtle.decrypt(
      {name:"AES-GCM",iv:decodeUrlBytes(result.iv),additionalData:aad},
      sessionKey,decodeUrlBytes(result.ct));
    result=JSON.parse(new TextDecoder().decode(clear));
  }else if(response.ok){
    throw Error("The encrypted console response was invalid.");
  }
  if(!response.ok) throw Error(result?.error||`Console request failed (${response.status}).`);
  return result;
}
async function getLogs(){
  return consoleRequest(`/api/llm-servers/${encodeURIComponent(serverId)}/logs?lines=1000`);
}
async function getRemoteSnapshot(){
  const base=`/api/agents/${encodeURIComponent(remoteTarget)}/operations`;
  // A read-only snapshot may be requested again on the next interval. Never
  // retry an uncertain submission within the same request.
  const operation=await consoleRequest(base,"POST",{name:"snapshot",payload:{}});
  for(let attempt=0;attempt<65;attempt++){
    const state=await consoleRequest(`${base}/${encodeURIComponent(operation.id)}`);
    if(["succeeded","failed","unknown","expired"].includes(state.status)){
      if(state.status!=="succeeded") throw Error(state.error||`Snapshot ${state.status}.`);
      const server=state.result?.servers?.find(item=>item.id===serverId);
      if(!server) throw Error("This model is not present in the latest agent snapshot.");
      return server;
    }
    await new Promise(resolve=>setTimeout(resolve,1000));
  }
  throw Error("Agent snapshot timed out; live state is unknown.");
}

function parseConsoleLine(value){
  const raw=String(value);
  const match=raw.match(/^(\d{2}\.\d{2}\.\d{3}\.\d{3})\s+([IWEVD])\s+(.*)$/);
  const timestamp=match?.[1]||"";
  const code=match?.[2]||"";
  const message=match?.[3]||raw;
  const level={I:"INFO",W:"WARN",E:"ERROR",D:"DEBUG",V:"TRACE"}[code]||"";
  let kind="",summary=message;
  const generation=message.match(/\bn_gen\s*=\s*(\d+),\s*tg\s*=\s*([\d.]+)\s*t\/s(?:,\s*tg_3s\s*=\s*([\d.]+)\s*t\/s)?/i);
  const prompt=message.match(/prompt eval time\s*=\s*([\d.]+)\s*ms\s*\/\s*(\d+)\s*tokens.*?([\d.]+)\s*tokens per second/i);
  const livePrompt=message.match(/prompt processing,\s*n_tokens\s*=\s*(\d+).*?\bt\s*=\s*([\d.]+)\s*s\s*\/\s*([\d.]+)\s*tokens per second/i);
  if(generation){
    kind="generation";
    summary=`Generation · ${Number(generation[2]).toFixed(2)} tok/s`
      +(generation[3]?` · 3s avg ${Number(generation[3]).toFixed(2)}`:"")
      +` · ${Number(generation[1]).toLocaleString()} tokens`;
  }else if(prompt){
    kind="prompt";
    summary=`Prompt processing · ${Number(prompt[3]).toFixed(2)} tok/s`
      +` · ${Number(prompt[2]).toLocaleString()} tokens`
      +` · ${Number(prompt[1]).toLocaleString()} ms`;
  }else if(livePrompt){
    kind="prompt";
    summary=`Prompt processing · ${Number(livePrompt[3]).toFixed(2)} tok/s`
      +` · ${Number(livePrompt[1]).toLocaleString()} tokens`
      +` · ${Number(livePrompt[2]).toFixed(2)} s`;
  }else if(/\blaunch_slot_:/i.test(message)){
    kind="request-start";
    summary=message.replace(/^.*?\|\s*/,"Request started · ");
  }else if(/\brelease:/i.test(message)&&/\bstop processing\b/i.test(message)){
    kind="request-end";
    summary=message.replace(/^.*?\|\s*/,"Request finished · ");
  }
  return{raw,timestamp,level,message,kind,summary};
}

function lineClass(line){
  const parsed=parseConsoleLine(line);
  const message=parsed.message;
  if(parsed.level==="ERROR"||/\b(fatal|error|failed|exception|out of memory|not enough memory)\b/i.test(message)) return "console-line-error";
  if(parsed.level==="WARN"||/\b(warn(?:ing)?|deprecated|retry(?:ing)?)\b/i.test(message)) return "console-line-warning";
  if(/\b(listening on|server is listening|model loaded|ready)\b/i.test(message)) return "console-line-ready";
  if(["DEBUG","TRACE"].includes(parsed.level)||/\b(debug|trace|verbose)\b/i.test(message)) return "console-line-debug";
  if(parsed.kind||/\b(loading|initializ|prompt|generation)\b/i.test(message)) return "console-line-info";
  return "";
}

function makeLine(line,index){
  const node=document.createElement("div");
  const parsed=parseConsoleLine(line);
  node.className=`console-line ${lineClass(line)}${parsed.kind?` console-line-${parsed.kind}`:""}`.trim();
  node.dataset.line=String(index);
  if(parsed.summary!==parsed.message) node.title=parsed.raw;
  if(parsed.timestamp){
    const time=document.createElement("span");
    time.className="console-line-time";
    time.textContent=parsed.timestamp;
    node.append(time);
  }
  if(parsed.level){
    const level=document.createElement("span");
    level.className=`console-line-level console-level-${parsed.level.toLowerCase()}`;
    level.textContent=parsed.level;
    node.append(level);
  }
  const message=document.createElement("span");
  message.className="console-line-message";
  message.textContent=parsed.summary;
  node.append(message);
  return node;
}

function renderLogs(logs){
  const mount=$("#console-lines");
  const nearBottom=mount.scrollHeight-mount.scrollTop-mount.clientHeight<80;
  const firstRender=priorLines.length===0;
  let common=0;
  while(common<priorLines.length&&common<logs.length&&priorLines[common]===logs[common]) common++;
  while(mount.children.length>common) mount.lastElementChild.remove();
  const fragment=document.createDocumentFragment();
  for(let index=common;index<logs.length;index++) fragment.append(makeLine(String(logs[index]),index));
  mount.append(fragment);
  priorLines=logs.map(String);
  if(display.autoScroll&&(firstRender||nearBottom)){
    const toLatest=()=>{mount.scrollTop=mount.scrollHeight;};
    toLatest();
    window.requestAnimationFrame(toLatest);
  }
}

async function refresh(){
  if(refreshing||!serverId) return;
  refreshing=true;
  try{
    const result=remoteTarget?await getRemoteSnapshot():await getLogs();
    const name=result.name||remoteName||"Managed llama-server";
    text($("#console-title"),name);
    text($("#console-model"),name);
    $("#console-model").title=name;
    document.title=`OpenCode-Stats - Console - [${name}]`;
    setStatus(result.status);
    const logs=Array.isArray(result.logs)?result.logs:[];
    renderLogs(logs);
    text($("#console-summary"),`${logs.length.toLocaleString()} recent lines${remoteTarget?" · bounded agent snapshot (not live)":""} · newest at bottom`);
    $("#console-updated").textContent=new Date().toLocaleTimeString();
    setNotice(result.error||"");
  }catch(error){
    setNotice(error.message||"Could not load console output.");
    if(error.message?.startsWith("Dashboard session expired")){
      if(refreshTimer!==null) window.clearInterval(refreshTimer);
      refreshTimer=null;
    }
  }finally{refreshing=false;}
}

function loadDisplay(){
  try{
    const stored=JSON.parse(localStorage.getItem(DISPLAY_STORE_KEY)||"null");
    if(!stored||typeof stored!=="object") return;
    for(const key of ["wrap","timestamps","autoScroll"])
      if(typeof stored[key]==="boolean") display[key]=stored[key];
    if(Number.isInteger(stored.font)&&stored.font>=0&&stored.font<FONT_SIZES.length) display.font=stored.font;
  }catch(_){/* Keep the defaults when storage is unavailable or the value is invalid. */}
}

function saveDisplay(){
  try{localStorage.setItem(DISPLAY_STORE_KEY,JSON.stringify(display));}
  catch(_){/* The settings still apply for this session. */}
}

function applyDisplay(){
  const mount=$("#console-lines");
  mount.className=`console-lines console-font-${display.font}${display.wrap?" console-wrap":""}${display.timestamps?"":" console-hide-times"}`;
  text($("#console-font-label"),`${FONT_SIZES[display.font]}%`);
}

function setModalFont(step){
  modalFont=Math.min(FONT_SIZES.length-1,Math.max(0,step));
  text($("#console-font-label"),`${FONT_SIZES[modalFont]}%`);
}

function applyAppearance(){
  try{
    const theme=localStorage.getItem("stats.theme");
    const accent=localStorage.getItem("stats.accent");
    if(["dark","amoled","light"].includes(theme)) document.documentElement.dataset.theme=theme;
    if(["orange","lime","red","blue","purple","cherry","neon-lime","neon-orange"].includes(accent))
      document.documentElement.dataset.accent=accent;
  }catch(_){/* Keep the local dark/high-contrast defaults. */}
}

function openSettings(){
  modalOpener=document.activeElement;
  $("#console-setting-wrap").checked=display.wrap;
  $("#console-setting-time").checked=display.timestamps;
  $("#console-setting-scroll").checked=display.autoScroll;
  setModalFont(display.font);
  $("#console-settings-modal").hidden=false;
  $("#console-setting-wrap").focus();
}

function closeSettings(){
  $("#console-settings-modal").hidden=true;
  if(modalOpener&&typeof modalOpener.focus==="function") modalOpener.focus();
  modalOpener=null;
}

function saveSettings(){
  display={
    wrap:$("#console-setting-wrap").checked,
    timestamps:$("#console-setting-time").checked,
    autoScroll:$("#console-setting-scroll").checked,
    font:modalFont,
  };
  saveDisplay();
  applyDisplay();
  closeSettings();
}

document.addEventListener("DOMContentLoaded",async()=>{
  applyAppearance();
  loadDisplay();
  applyDisplay();
  $("#console-settings").addEventListener("click",openSettings);
  $("#console-settings-close").addEventListener("click",closeSettings);
  $("#console-settings-save").addEventListener("click",saveSettings);
  $(".console-modal-backdrop").addEventListener("click",closeSettings);
  $("#console-font-down").addEventListener("click",()=>setModalFont(modalFont-1));
  $("#console-font-up").addEventListener("click",()=>setModalFont(modalFont+1));
  document.addEventListener("keydown",event=>{
    const modal=$("#console-settings-modal");
    if(modal.hidden) return;
    if(event.key==="Escape"){event.preventDefault();closeSettings();return;}
    if(event.key!=="Tab") return;
    const focusable=[...modal.querySelectorAll("button,input")];
    if(!focusable.length) return;
    const first=focusable[0],last=focusable.at(-1);
    if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}
    else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}
  });
  if(!serverId){
    setNotice("No managed server was selected. Close this window and use Open Console on a server card.");
    return;
  }
  try{
    await readSession();
    const listing=await consoleRequest("/api/llm-servers");
    const selected=listing.servers?.find(item=>item.id===serverId);
    if(!selected) throw Error("Managed server not found.");
    remoteTarget=selected.execution_target&&selected.execution_target!=="local"?selected.execution_target:"";
    remoteName=selected.name||"";
    if(remoteTarget) setNotice("Agent snapshots are bounded and sampled; process state may change between requests.");
    await refresh();
    refreshTimer=window.setInterval(refresh,remoteTarget?10000:1000);
  }catch(error){setNotice(error.message||"Could not restore the dashboard session.");}
});

window.addEventListener("pagehide",()=>{
  if(refreshTimer!==null) window.clearInterval(refreshTimer);
  refreshTimer=null;
});
