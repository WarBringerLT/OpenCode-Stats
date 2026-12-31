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
let fontScale = 2;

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
  return crypto.subtle.importKey("raw",raw,"AES-GCM",false,["decrypt"])
    .then(key=>{sessionKey=key;});
}

async function getLogs(){
  const path=`/api/llm-servers/${encodeURIComponent(serverId)}/logs?lines=1000`;
  const response=await fetch(path,{
    method:"GET",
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
    const aad=encoder.encode(`${token}:GET:${path.split("?")[0]}`);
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

function lineClass(line){
  if(/\b(fatal|error|failed|exception|out of memory|not enough memory)\b/i.test(line)) return "console-line-error";
  if(/\b(warn(?:ing)?|deprecated|retry(?:ing)?)\b/i.test(line)) return "console-line-warning";
  if(/\b(listening on|server is listening|model loaded|ready)\b/i.test(line)) return "console-line-ready";
  if(/\b(debug|trace|verbose)\b/i.test(line)) return "console-line-debug";
  if(/\b(loading|initializ|prompt|generation)\b/i.test(line)) return "console-line-info";
  return "";
}

function makeLine(line,index){
  const node=document.createElement("div");
  node.className=`console-line ${lineClass(line)}`.trim();
  node.dataset.line=String(index);
  node.textContent=line;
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
  if(firstRender||nearBottom){
    const toLatest=()=>{mount.scrollTop=mount.scrollHeight;};
    toLatest();
    window.requestAnimationFrame(toLatest);
  }
}

async function refresh(){
  if(refreshing||!serverId) return;
  refreshing=true;
  try{
    const result=await getLogs();
    text($("#console-title"),result.name||"Managed llama-server");
    document.title=`OpenCode-Stats - Console - [${result.name||"Managed llama-server"}]`;
    setStatus(result.status);
    const logs=Array.isArray(result.logs)?result.logs:[];
    renderLogs(logs);
    text($("#console-summary"),`${logs.length.toLocaleString()} recent lines · newest at bottom`);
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

function applyFontScale(){
  const mount=$("#console-lines");
  mount.className=`console-lines console-font-${fontScale}${$("#console-wrap").checked?" console-wrap":""}`;
  $("#console-font-label").textContent=`${[80,90,100,115,130,150][fontScale]}%`;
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

document.addEventListener("DOMContentLoaded",async()=>{
  applyAppearance();
  $("#console-close").addEventListener("click",()=>window.close());
  $("#console-wrap").addEventListener("change",applyFontScale);
  $("#console-font-down").addEventListener("click",()=>{
    fontScale=Math.max(0,fontScale-1);applyFontScale();
  });
  $("#console-font-up").addEventListener("click",()=>{
    fontScale=Math.min(5,fontScale+1);applyFontScale();
  });
  applyFontScale();
  if(!serverId){
    setNotice("No managed server was selected. Close this window and use Open Console on a server card.");
    return;
  }
  try{
    await readSession();
    await refresh();
    refreshTimer=window.setInterval(refresh,2000);
  }catch(error){setNotice(error.message||"Could not restore the dashboard session.");}
});

window.addEventListener("pagehide",()=>{
  if(refreshTimer!==null) window.clearInterval(refreshTimer);
  refreshTimer=null;
});
