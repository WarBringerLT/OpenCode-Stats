"use strict";
// The bearer token exists only in this tab's JS heap: no cookies or storage.
let token = null;
let setupMode = false;
let recoveryMode = false;
let stats = null;
let config = null;
let selectedServer = null;
let checkingServers = false;
const lastCheckTimes = new Map();
const $ = (selector) => document.querySelector(selector);
const text = (node, value) => { node.textContent = String(value); return node; };
const encoder = new TextEncoder();
const accents = {
  orange:"#fa8c52", lime:"#addd76", red:"#ed6868", blue:"#72aefa",
  purple:"#af92ff", cherry:"#ee79ab", "neon-lime":"#bcff4f", "neon-orange":"#ff9a3c"
};
const fmt = (n) => new Intl.NumberFormat().format(n || 0);
const compact = (n) => new Intl.NumberFormat("en", {notation:"compact", maximumFractionDigits:1}).format(n || 0);
const bytes = (value) => Uint8Array.from(atob(value.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4-value.length%4)%4)), c => c.charCodeAt(0));
const b64 = (value) => btoa(String.fromCharCode(...new Uint8Array(value))).replace(/\+/g, "-").replace(/\//g, "_").replace(/=/g, "");

async function api(path, options = {}) {
  const headers = {"Content-Type":"application/json"};
  if (token) headers.Authorization = `Bearer ${token}`;
  const response = await fetch(path, {...options, headers, cache:"no-store", credentials:"omit"});
  const result = await response.json();
  if (!response.ok) {
    if (response.status === 401 && token) lockTab();
    throw Error(result.error || `Request failed (${response.status})`);
  }
  return result;
}
function lockTab() {
  token = null; stats = null; config = null;
  $("#app").classList.add("hidden");
  $("#auth").classList.remove("hidden");
  $("#password").value = "";
  $("#auth-error").textContent = "";
}
async function authenticate(event) {
  event.preventDefault();
  const submit = $("#auth-submit");
  submit.disabled = true;
  $("#auth-error").textContent = "";
  try {
    const username = $("#username").value.trim();
    const password = $("#password").value;
    if (password.length < 12) throw Error("Use at least 12 characters.");
    const challenge = await api("/api/challenge", {method:"POST", body:"{}"});
    const hashInput = new Uint8Array([...bytes(challenge.username_salt), ...encoder.encode(username)]);
    const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", hashInput));
    const usernameHash = Array.from(digest, b => b.toString(16).padStart(2, "0")).join("");
    const baseKey = await crypto.subtle.importKey("raw", encoder.encode(password), "PBKDF2", false, ["deriveBits"]);
    const verifier = await crypto.subtle.deriveBits(
      {name:"PBKDF2", salt:bytes(challenge.password_salt), iterations:challenge.iterations, hash:"SHA-256"}, baseKey, 256
    );
    const pair = await crypto.subtle.generateKey({name:"ECDSA", namedCurve:"P-256"}, true, ["sign", "verify"]);
    const publicKey = b64(await crypto.subtle.exportKey("spki", pair.publicKey));
    const message = encoder.encode(`${challenge.nonce}:${usernameHash}:${publicKey}`);
    const hmacKey = await crypto.subtle.importKey("raw", verifier, {name:"HMAC", hash:"SHA-256"}, false, ["sign"]);
    const proof = b64(await crypto.subtle.sign("HMAC", hmacKey, message));
    const signature = b64(await crypto.subtle.sign({name:"ECDSA", hash:"SHA-256"}, pair.privateKey, message));
    const body = {nonce:challenge.nonce, username_hash:usernameHash, public_key:publicKey, proof, signature};
    if (challenge.setup) body.verifier = b64(verifier);
    if (challenge.recovery) body.recovery_code = $("#recovery-code").value.trim();
    const result = await api(challenge.setup ? "/api/setup" : "/api/login", {method:"POST", body:JSON.stringify(body)});
    token = result.token;
    $("#password").value = "";
    $("#recovery-code").value = "";
    $("#auth").classList.add("hidden");
    $("#app").classList.remove("hidden");
    await loadDashboard();
  } catch (error) {
    $("#auth-error").textContent = error.message === "Authentication failed." ? "Incorrect credentials. Please try again." : error.message;
  } finally { submit.disabled = false; }
}

function table(mount, headers, rows) {
  mount.replaceChildren();
  const wrapper = document.createElement("table");
  wrapper.className = "data-table";
  const head = wrapper.createTHead().insertRow();
  head.replaceChildren(...headers.map(label => text(document.createElement("th"), label)));
  const body = wrapper.createTBody();
  if (!rows.length) {
    const row = body.insertRow();
    const cell = row.insertCell();
    cell.colSpan = headers.length;
    cell.textContent = "No data yet.";
  }
  rows.forEach(values => {
    const row = body.insertRow();
    values.forEach(value => text(row.insertCell(), value));
  });
  mount.append(wrapper);
}
function chart(daily) {
  const mount = $("#trend-chart");
  mount.replaceChildren();
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox","0 0 720 190"); svg.setAttribute("preserveAspectRatio","none");
  const indexed = new Map(daily.map(d=>[d.day,d]));
  const source = Array.from({length:90},(_,i)=>{
    const date = new Date();
    date.setUTCHours(0,0,0,0);
    date.setUTCDate(date.getUTCDate() - 89 + i);
    return indexed.get(date.toISOString().slice(0,10)) || {input:0,output:0};
  });
  const max = Math.max(1,...source.map(d => (d.input||0) + (d.output||0)));
  for (let i=0;i<4;i++) {
    const line = document.createElementNS(svg.namespaceURI,"line");
    for (const [key,value] of Object.entries({x1:0,x2:720,y1:15+i*51,y2:15+i*51,stroke:"var(--line)","stroke-dasharray":"3 5"})) line.setAttribute(key,value);
    svg.append(line);
  }
  function draw(key,color,fill) {
    const points = source.map((d,i) => [source.length < 2 ? 0 : i*720/(source.length-1), 173 - (d[key]||0)*148/max]);
    if (!points.length) return;
    const path = document.createElementNS(svg.namespaceURI,"path");
    path.setAttribute("d", "M" + points.map(p => p.join(",")).join(" L") + (fill ? " L720,173 L0,173 Z" : ""));
    path.setAttribute("fill",fill ? "rgba(var(--accent-rgb),.08)" : "none");
    path.setAttribute("stroke",fill ? "none" : color);
    path.setAttribute("stroke-width",fill ? "0" : "2");
    path.setAttribute("vector-effect","non-scaling-stroke");
    svg.append(path);
  }
  draw("input","",true);
  draw("input","var(--accent)",false);
  draw("output","#81828a",false);
  mount.append(svg);
}
function make(tag, cls, value) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (value !== undefined) node.textContent = value;
  return node;
}
function showDayTooltip(node, day, daily, event) {
  const tip=$("#calendar-tooltip");
  const date=new Date(day.date+"T00:00:00Z").toLocaleDateString("en",{
    timeZone:"UTC",weekday:"long",month:"long",day:"numeric",year:"numeric"
  });
  tip.replaceChildren(make("strong","",date),
    make("span","",`${fmt(day.count)} sessions · ${fmt(daily?.messages||0)} messages`),
    make("small","",`${compact((daily?.input||0)+(daily?.output||0))} reported input + output tokens`));
  tip.classList.remove("hidden");
  const box=tip.getBoundingClientRect();
  const x=event?.clientX ?? node.getBoundingClientRect().left;
  const y=event?.clientY ?? node.getBoundingClientRect().top;
  tip.style.left=Math.max(8,Math.min(window.innerWidth-box.width-8,x+14))+"px";
  tip.style.top=Math.max(8, y-box.height-14)+"px";
}
async function previewDay(date) {
  const dialog=$("#day-dialog");
  $("#calendar-tooltip").classList.add("hidden");
  text($("#day-title"),new Date(date+"T00:00:00Z").toLocaleDateString("en",{
    timeZone:"UTC",weekday:"long",month:"long",day:"numeric",year:"numeric"
  }));
  $("#day-stats").replaceChildren(make("p","muted","Loading activity…"));
  $("#day-sessions").replaceChildren();
  if (!dialog.open) dialog.showModal();
  try {
    const data=await api("/api/day/"+date);
    const totalInput=data.sessions.reduce((sum,s)=>sum+s.input,0);
    const totalOutput=data.sessions.reduce((sum,s)=>sum+s.output,0);
    const values=[
      ["SESSIONS",data.session_count],["MESSAGES",Object.values(data.messages).reduce((a,b)=>a+b,0)],
      ["FRESH INPUT",compact(totalInput)],["OUTPUT",compact(totalOutput)]
    ];
    $("#day-stats").replaceChildren(...values.map(([label,value])=>{
      const box=make("div","day-stat");
      box.append(make("strong","",String(value)),make("small","",label));
      return box;
    }));
    const mount=$("#day-sessions");
    if (!data.sessions.length) mount.append(make("p","muted","No sessions started on this day. Messages may belong to earlier sessions."));
    if(data.session_count>data.sessions.length) mount.append(make("p","muted",`Showing the latest ${data.sessions.length} of ${data.session_count} sessions.`));
    data.sessions.forEach(s=>{
      const row=make("div","day-session");
      row.append(make("div","day-session-title",s.title),
        make("div","day-session-meta",`${s.project} · ${new Date(s.started_at).toLocaleTimeString("en",{timeZone:"UTC",hour:"2-digit",minute:"2-digit",hour12:false})} UTC`),
        make("div","day-session-tokens",`${compact(s.input)} input · ${compact(s.output)} output · ${compact(s.cache_read)} cached`));
      mount.append(row);
    });
  } catch(error){ $("#day-stats").replaceChildren(make("p","muted",error.message)); }
}
function renderDashboard(data) {
  $("#db-alert").classList.add("hidden");
  const t = data.tokens;
  text($("#stat-sessions"),fmt(data.sessions));
  text($("#stat-input"),compact(t.tokens_input + t.tokens_cache_read));
  text($("#stat-output"),compact(t.tokens_output));
  text($("#stat-user"),"~" + compact(data.user_tokens_estimate));
  text($("#stat-messages"),fmt(data.messages.user));
  text($("#updated-at"),new Date(data.updated_at).toLocaleString());
  chart(data.daily);
  const hours = $("#hours-chart"); hours.replaceChildren();
  const max = Math.max(1,...data.hours_utc);
  const peak = data.hours_utc.indexOf(max);
  data.hours_utc.forEach((count,hour) => {
    const bar = make("div","hour-bar" + (hour===peak ? " peak" : ""));
    bar.style.height = Math.max(3, count/max*100) + "%";
    bar.title = `${hour}:00 UTC · ${fmt(count)} sessions`;
    hours.append(bar);
  });
  text($("#peak-label"),"Peak: " + String(peak).padStart(2,"0") + ":00–" + String((peak+1)%24).padStart(2,"0") + ":00 UTC · " + fmt(max) + " sessions");
  const insights=$("#rhythm-insights"); insights.replaceChildren();
  [
    ["BUSIEST DAY",data.insights.busiest_weekday],
    ["LAST 30 DAYS",fmt(data.insights.recent_sessions)+" sessions"],
    ["BEST STREAK",fmt(data.insights.longest_streak)+" days"]
  ].forEach(([label,value])=>{
    const card=make("div","rhythm-insight");
    card.append(make("small","",label),make("strong","",value));insights.append(card);
  });
  const cal = $("#calendar"); cal.replaceChildren();
  const byDay=new Map(data.daily.map(item=>[item.day,item]));
  // Align first column to a Monday, then append exactly 365 real days.
  const start = new Date(data.calendar[0].date+"T00:00:00Z");
  const pad = (start.getUTCDay()+6)%7;
  for (let i=0;i<pad;i++) cal.append(make("span","day-cell"));
  const highest = Math.max(1,...data.calendar.map(d=>d.count));
  data.calendar.forEach(day => {
    const node = make("button","day-cell");
    node.type="button";
    node.dataset.level = day.count ? Math.max(1,Math.ceil(day.count/highest*4)) : 0;
    node.setAttribute("aria-label",`${day.date}: ${day.count} sessions; open day preview`);
    node.addEventListener("pointermove",event=>showDayTooltip(node,day,byDay.get(day.date),event));
    node.addEventListener("pointerleave",()=>$("#calendar-tooltip").classList.add("hidden"));
    node.addEventListener("focus",()=>showDayTooltip(node,day,byDay.get(day.date)));
    node.addEventListener("blur",()=>$("#calendar-tooltip").classList.add("hidden"));
    node.addEventListener("click",()=>previewDay(day.date));
    cal.append(node);
  });
  text($("#calendar-total"),fmt(data.calendar.reduce((sum,d)=>sum+d.count,0))+" SESSIONS");
  text($("#active-days"),fmt(data.calendar.filter(d=>d.count).length)+" ACTIVE DAYS");
  const preview = $("#project-preview"); preview.replaceChildren();
  (data.projects.slice(0,4)).forEach(p => {
    const row = make("div","project-entry");
    row.append(make("span","project-glyph","▧"));
    const copy = make("div","project-copy");
    copy.append(make("b","",p.name),make("small","",`${fmt(p.sessions)} lifetime sessions`));
    row.append(copy,make("strong","",fmt(p.recent)));
    preview.append(row);
  });
  if (!data.projects.length) preview.append(make("p","muted","No projects recorded yet."));
  table($("#project-table"),["PROJECT","LAST 30 DAYS","ALL SESSIONS","INPUT TOKENS","OUTPUT TOKENS"],
    data.projects.map(p => [p.name,fmt(p.recent),fmt(p.sessions),fmt(p.input),fmt(p.output)]));
  table($("#session-table"),["SESSION","PROJECT","INPUT","OUTPUT","CACHED READS"],
    data.top_sessions.map(s => [s.title,s.project,fmt(s.input),fmt(s.output),fmt(s.cache_read)]));
  const details = $("#token-details"); details.replaceChildren();
  const values = [
    ["FRESH INPUT",t.tokens_input],["CACHED CONTEXT",t.tokens_cache_read],
    ["OUTPUT",t.tokens_output],["REASONING",t.tokens_reasoning]
  ];
  values.forEach(([label,value]) => {
    const card = make("article","stat-card");
    card.append(make("div","stat-top",label),make("strong","",compact(value)),make("div","stat-foot",fmt(value)+" recorded tokens"));
    details.append(card);
  });
  table($("#model-table"),["MODEL","ASSISTANT MESSAGES","INPUT","OUTPUT"],
    data.models.map(m => [m.name,fmt(m.messages),fmt(m.input),fmt(m.output)]));
}
async function loadDashboard() {
  try {
    const [data, settings] = await Promise.all([api("/api/stats"),api("/api/config")]);
    stats = data; config = settings;
    renderDashboard(data); renderConfig(settings);
  } catch (error) {
    if (!token) return;
    const alert = $("#db-alert");
    alert.textContent = error.message + " Open Configuration to set the database path.";
    alert.classList.remove("hidden");
    try { config = await api("/api/config"); renderConfig(config); } catch (_) { /* Already reported */ }
  }
}
function serverField(name="",url="") {
  const row = make("div","server-field");
  const nameInput=make("input"), urlInput=make("input");
  nameInput.placeholder="Display name"; nameInput.value=name; nameInput.maxLength=64;
  urlInput.placeholder="http://127.0.0.1:8080"; urlInput.value=url; urlInput.maxLength=250;
  const remove=make("button","remove-server","×");
  remove.type="button"; remove.title="Remove server";
  remove.addEventListener("click",()=>row.remove());
  row.append(nameInput,urlInput,remove);
  $("#server-fields").append(row);
}
function renderConfig(settings) {
  $("#db-path").value=settings.database || "";
  $("#server-fields").replaceChildren();
  settings.servers.forEach(s=>serverField(s.name,s.url));
}
async function saveConfig() {
  const servers=[...$("#server-fields").children].map(row=>({
    name:row.children[0].value.trim(),url:row.children[1].value.trim()
  }));
  try {
    await api("/api/config",{method:"PUT",body:JSON.stringify({database:$("#db-path").value.trim(),servers})});
    $("#settings-message").textContent="Configuration saved securely.";
    await loadDashboard();
  } catch (error) { $("#settings-message").textContent=error.message; }
}
function healthState(sample) {
  return !sample ? "unknown" : sample.healthy ? "good" : sample.status === null ? "bad" : "warn";
}
function healthLabel(sample) {
  return !sample ? "Awaiting first check" : sample.healthy ? "Healthy" :
    sample.status === null ? "No response" : `HTTP ${sample.status}`;
}
function svgElement(name, attributes={}) {
  const node=document.createElementNS("http://www.w3.org/2000/svg",name);
  Object.entries(attributes).forEach(([key,value])=>node.setAttribute(key,String(value)));
  return node;
}
function renderLatency(server) {
  text($("#server-detail-name"),server?.name||"Choose a server");
  const samples=server?.history||[];
  const latest=server?.latest;
  const meta=$("#server-detail-meta"); meta.replaceChildren();
  const cards=[
    ["LAST RESPONSE",latest ? `${fmt(latest.latency_ms)} ms` : "—"],
    ["UPTIME / 24H",samples.length ? `${Math.round(samples.filter(s=>s.healthy).length/samples.length*100)}%` : "—"],
    ["CHECKS",fmt(samples.length)],
    ["LAST CHECK",latest ? new Date(latest.at).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"}) : "—"]
  ];
  cards.forEach(([label,value])=>{
    const item=make("div","detail-metric");
    item.append(make("small","",label),make("strong","",value));meta.append(item);
  });
  const mount=$("#latency-chart");mount.replaceChildren();
  if (!samples.length) {
    mount.append(make("div","latency-empty","No samples yet · ping the server to start its 24-hour history."));
    return;
  }
  const width=800,height=220,left=48,right=18,top=16,bottom=25;
  const max=Math.max(100,...samples.map(s=>s.latency_ms||0))*1.18;
  const now=Date.now(), start=now-24*60*60*1000;
  const x=(at)=>left+Math.max(0,Math.min(1,(at-start)/(now-start)))*(width-left-right);
  const y=(ms)=>height-bottom-(ms/max)*(height-top-bottom);
  const svg=svgElement("svg",{viewBox:`0 0 ${width} ${height}`,preserveAspectRatio:"none",role:"img",
    "aria-label":`${server.name}: ${samples.length} health checks and latency in milliseconds in the last 24 hours`});
  for(let i=0;i<4;i++){
    const value=Math.round(max*i/3);
    const yy=y(value);
    svg.append(svgElement("line",{x1:left,x2:width-right,y1:yy,y2:yy,stroke:"var(--line)","stroke-dasharray":"3 6"}));
    const label=svgElement("text",{x:3,y:yy+3,fill:"var(--faint)","font-size":10});
    label.textContent=compact(value);svg.append(label);
  }
  for(const fraction of [0,.5,1]){
    const xx=left+(width-left-right)*fraction;
    svg.append(svgElement("line",{x1:xx,x2:xx,y1:top,y2:height-bottom,stroke:"var(--line)","stroke-dasharray":"2 8"}));
  }
  samples.forEach((sample,index)=>{
    const state=healthState(sample);
    const color=state==="good"?"var(--accent)":state==="warn"?"#eab95d":"#f06b70";
    const xx=x(sample.at), yy=y(sample.latency_ms||0);
    if(index>0){
      const before=samples[index-1];
      svg.append(svgElement("line",{x1:x(before.at),y1:y(before.latency_ms||0),x2:xx,y2:yy,
        stroke:color,"stroke-width":2.2,"vector-effect":"non-scaling-stroke",opacity:.75}));
    }
    const point=svgElement("circle",{cx:xx,cy:yy,r:state==="good"?4:5,fill:color,
      stroke:"var(--surface)","stroke-width":1.5,"vector-effect":"non-scaling-stroke"});
    const tip=svgElement("title");
    tip.textContent=`${new Date(sample.at).toLocaleString()} · ${fmt(sample.latency_ms)} ms · ${healthLabel(sample)}`;
    point.append(tip);svg.append(point);
  });
  mount.append(svg);
}
function renderServers(entries, pingFinished=false) {
  const mount=$("#server-list");mount.replaceChildren();
  text($("#server-total"),fmt(entries.length));
  text($("#server-healthy"),fmt(entries.filter(s=>s.latest?.healthy).length));
  if(!entries.length){
    mount.append(make("p","monitor-empty","Nothing is being monitored yet. Add a private endpoint in Configuration."));
    renderLatency(null);return;
  }
  if(!entries.some(s=>s.url===selectedServer)) selectedServer=entries[0].url;
  entries.forEach(server=>{
    const current=server.latest;
    const state=healthState(current);
    const row=make("button","server-row"+(server.url===selectedServer?" selected":""));
    row.type="button";row.dataset.url=server.url;
    const led=make("span",`heartbeat ${state}`);
    const copy=make("span","server-row-copy");
    copy.append(make("strong","",server.name),make("small","",server.url));
    const right=make("span","server-row-right");
    right.append(make("strong","",state==="unknown"?"—":`${fmt(current.latency_ms)} ms`),
      make("small",state,healthLabel(current)));
    row.append(led,copy,right);
    row.addEventListener("click",()=>{selectedServer=server.url;renderServers(entries);});
    if(current && current.at!==lastCheckTimes.get(server.url) &&
       (pingFinished || lastCheckTimes.has(server.url))){
      row.classList.add("just-pinged");
      row.addEventListener("animationend",()=>row.classList.remove("just-pinged"),{once:true});
    }
    if(current) lastCheckTimes.set(server.url,current.at);
    mount.append(row);
  });
  renderLatency(entries.find(s=>s.url===selectedServer));
}
async function loadServers(check=false) {
  if(check && checkingServers) return;
  const button=$("#probe-refresh");
  if(check){
    checkingServers=true;button.disabled=true;
    $("#server-list").querySelectorAll(".server-row").forEach(row=>row.classList.add("pinging"));
  }
  try{
    const entries=await api(check?"/api/servers/check":"/api/servers",
      check?{method:"POST",body:"{}"}:{});
    renderServers(entries,check);
  }catch(error){
    $("#server-list").replaceChildren(make("p","monitor-empty",error.message));
  }finally{
    if(check){checkingServers=false;button.disabled=false;}
  }
}
function view(name) {
  document.querySelectorAll(".view").forEach(item=>item.classList.toggle("hidden",item.id !== "view-"+name));
  document.querySelectorAll(".nav-item[data-view]").forEach(item=>item.classList.toggle("active",item.dataset.view===name));
  const labels={dashboard:"Overview",projects:"Projects & sessions",models:"Models & tokens",servers:"LLM servers",config:"Configuration"};
  text($("#breadcrumb"),labels[name]||name);
  $("#sidebar").classList.remove("mobile-open");
  if(name==="servers") loadServers(true);
  window.scrollTo({top:0,behavior:"smooth"});
}
function appearance() {
  const root=document.documentElement;
  const savedTheme=localStorage.getItem("stats.theme");
  const savedAccent=localStorage.getItem("stats.accent");
  const theme=["dark","light","amoled"].includes(savedTheme)?savedTheme:"dark";
  const accent=Object.hasOwn(accents,savedAccent)?savedAccent:"orange";
  root.dataset.theme=theme; root.dataset.accent=accent;
  $("#theme-choice").value=theme;
  const picker=$("#accent-picker"); picker.replaceChildren();
  Object.entries(accents).forEach(([name,color])=>{
    const button=make("button",accent===name?"selected":"");
    button.type="button";button.title=name.replace("-"," ");button.setAttribute("aria-label",name);
    button.style.setProperty("--swatch",color);
    button.addEventListener("click",()=>{
      root.dataset.accent=name;localStorage.setItem("stats.accent",name);
      picker.querySelectorAll("button").forEach(el=>el.classList.toggle("selected",el===button));
    });
    picker.append(button);
  });
}
document.addEventListener("DOMContentLoaded",async()=>{
  appearance();
  $("#theme-choice").addEventListener("change",event=>{
    document.documentElement.dataset.theme=event.target.value;
    localStorage.setItem("stats.theme",event.target.value);
  });
  $("#auth-form").addEventListener("submit",authenticate);
  $("#reveal").addEventListener("click",()=>{
    const input=$("#password");
    input.type=input.type==="password"?"text":"password";
  });
  document.querySelectorAll("[data-view]").forEach(button=>button.addEventListener("click",()=>view(button.dataset.view)));
  $("#mobile-menu").addEventListener("click",()=>$("#sidebar").classList.toggle("mobile-open"));
  $("#collapse").addEventListener("click",()=>$("#sidebar").classList.toggle("collapsed"));
  $("#refresh").addEventListener("click",loadDashboard);
  $("#probe-refresh").addEventListener("click",()=>loadServers(true));
  $("#day-close").addEventListener("click",()=>$("#day-dialog").close());
  $("#day-dialog").addEventListener("click",event=>{
    if(event.target===event.currentTarget) event.currentTarget.close();
  });
  window.setInterval(()=>{
    if(token && !$("#view-servers").classList.contains("hidden") && !checkingServers) loadServers();
  },60_000);
  $("#add-server").addEventListener("click",()=>serverField());
  $("#save-config").addEventListener("click",saveConfig);
  $("#logout").addEventListener("click",async()=>{
    try { await api("/api/logout",{method:"POST",body:"{}"}); } finally { lockTab(); }
  });
  try {
    const status=await api("/api/status");
    setupMode=!status.setup;
    recoveryMode=Boolean(status.recovery);
    $("#recovery-group").classList.toggle("hidden",!recoveryMode);
    $("#recovery-code").required=recoveryMode;
    $("#auth-title").textContent=recoveryMode?"Restore access.":setupMode?"Make it yours.":"Welcome back.";
    $("#auth-subtitle").textContent=recoveryMode?
      "Choose a new username and password. Enter the one-time code from the local recovery file to preserve your settings.":
      setupMode?"Create the owner account for this private workspace. Use a long, unique password.":
      "Sign in to your private dashboard. This tab is a fresh session.";
    $("#auth-submit").firstElementChild.textContent=recoveryMode?"Restore workspace":setupMode?"Create workspace":"Unlock dashboard";
  } catch (error) { $("#auth-error").textContent=error.message; }
});
