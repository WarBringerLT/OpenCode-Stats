"use strict";
// The bearer token exists only in this tab's JS heap: no cookies or storage.
let token = null;
let setupMode = false;
let stats = null;
let config = null;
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
    const result = await api(challenge.setup ? "/api/setup" : "/api/login", {method:"POST", body:JSON.stringify(body)});
    token = result.token;
    $("#password").value = "";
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
  const cal = $("#calendar"); cal.replaceChildren();
  // Align first column to a Monday, then append exactly 365 real days.
  const start = new Date(data.calendar[0].date+"T00:00:00Z");
  const pad = (start.getUTCDay()+6)%7;
  for (let i=0;i<pad;i++) cal.append(make("span","day-cell"));
  const highest = Math.max(1,...data.calendar.map(d=>d.count));
  data.calendar.forEach(day => {
    const node = make("span","day-cell");
    node.dataset.level = day.count ? Math.max(1,Math.ceil(day.count/highest*4)) : 0;
    node.title = `${day.date} · ${day.count} sessions`;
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
async function loadServers() {
  const mount=$("#server-grid"); mount.replaceChildren(make("p","muted","Checking configured endpoints…"));
  try {
    const entries=await api("/api/servers");
    mount.replaceChildren();
    if (!entries.length) mount.append(make("p","muted","No servers configured yet. Add one in Configuration."));
    entries.forEach(s=>{
      const card=make("article","server-card");
      const top=make("div","server-card-top");
      top.append(make("span","server-name",s.name),make("span","server-icon","◉"));
      card.append(top,make("p","",s.url));
      card.append(make("span","health-status "+(s.healthy?"good":"bad"),s.healthy?"● Healthy":"○ Unavailable"));
      card.append(make("span","health-latency",`${s.latency_ms} ms`));
      mount.append(card);
    });
  } catch (error) { mount.replaceChildren(make("p","muted",error.message)); }
}
function view(name) {
  document.querySelectorAll(".view").forEach(item=>item.classList.toggle("hidden",item.id !== "view-"+name));
  document.querySelectorAll(".nav-item[data-view]").forEach(item=>item.classList.toggle("active",item.dataset.view===name));
  const labels={dashboard:"Overview",projects:"Projects & sessions",models:"Models & tokens",servers:"LLM servers",config:"Configuration"};
  text($("#breadcrumb"),labels[name]||name);
  $("#sidebar").classList.remove("mobile-open");
  if(name==="servers") loadServers();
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
  $("#probe-refresh").addEventListener("click",loadServers);
  $("#add-server").addEventListener("click",()=>serverField());
  $("#save-config").addEventListener("click",saveConfig);
  $("#logout").addEventListener("click",async()=>{
    try { await api("/api/logout",{method:"POST",body:"{}"}); } finally { lockTab(); }
  });
  try {
    const status=await api("/api/status");
    setupMode=!status.setup;
    $("#auth-title").textContent=setupMode?"Make it yours.":"Welcome back.";
    $("#auth-subtitle").textContent=setupMode?
      "Create the owner account for this private workspace. Use a long, unique password.":
      "Sign in to your private dashboard. This tab is a fresh session.";
    $("#auth-submit").firstElementChild.textContent=setupMode?"Create workspace":"Unlock dashboard";
  } catch (error) { $("#auth-error").textContent=error.message; }
});
