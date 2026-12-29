"use strict";
// The bearer token lives in this tab's JS heap; a copy is kept in this tab's
// sessionStorage so reloads and server restarts continue the same session.
// sessionStorage is per-tab, never sent to the server, and dies with the tab.
let token = null;
let setupMode = false;
let recoveryMode = false;
let stats = null;
let config = null;
let selectedServer = null;
let checkingServers = false;
let lastHash = null;
let refreshTimer = null;
let refreshing = false;
let dbLastCheckAt = null; // client epoch ms of the last successful server DB read
let dbAgeTimer = null;    // 1s interval rendering the DB check count-up
let wasNarrow = false;
let calendarAtRight = true;        // user follows the newest days; drives re-pinning after refresh
let calendarScrollWatched = false; // the scroll listener is attached only once
// In-app changelog feed: lazy-loaded pages of the public GitHub release history.
const CHANGELOG_PAGE_SIZE = 5;
let changelogStarted = false;
let changelogPage = 0;
let changelogLoading = false;
let changelogDone = false;
let changelogErrored = false;
let changelogScrollQueued = false;
const trendVisible = {input:true, output:true, cache:true};
let mobileDay = null;
let trendPinned = false;
let latencyPinned = false;
let releaseInfo = null;
let releaseCheckTimer = null;
let toastTimer = null;
// Per-login transport encryption: a fresh ECDH pair per login, derived AES-256-GCM
// key held in this tab's JS heap (plus this tab's sessionStorage, see below).
let encPrivate = null;
let sessionKey = null;
let sessionKeyRaw = null;        // the same key as raw bytes, for sessionStorage
let serverVersion = null;        // version the page was built against; a change means reload
let sessionLostDialogOpen = false;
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
function unbytes(value) {
  const raw = atob(value.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - value.length % 4) % 4));
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

// ---- Per-session transport encryption ------------------------------------
// Handshake endpoints (/api/status, /api/challenge, /api/login, /api/setup)
// speak plaintext because no session key exists yet. Every other API call uses
// AES-256-GCM envelopes with the key derived from a fresh ECDH exchange done
// during login; the key lives in this tab (heap + per-tab sessionStorage) and
// dies with the tab.
// The derivation is done manually (deriveBits + HMAC) instead of WebCrypto's
// ECDH deriveKey, which is broken in some builds; the output is byte-identical
// to the server's HKDF-SHA256: PRK = HMAC(salt, shared), T(1) = HMAC(PRK, info||0x01).
async function generateEcdhPair() {
  try {
    return await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, []);
  } catch {
    // Some engines reject empty usages for ECDH key generation.
    return await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveKey", "deriveBits"]);
  }
}
async function sessionKeyFrom(serverPubRaw) {
  const serverPub = await crypto.subtle.importKey("raw", serverPubRaw,
    { name: "ECDH", namedCurve: "P-256" }, false, []);
  const shared = await crypto.subtle.deriveBits({ name: "ECDH", public: serverPub }, encPrivate, 256);
  const salt = encoder.encode("opencode-stats-salt-v1");
  const info = encoder.encode("opencode-stats-session-v1:" + token);
  const saltKey = await crypto.subtle.importKey("raw", salt, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const prk = new Uint8Array(await crypto.subtle.sign("HMAC", saltKey, shared));
  const prkKey = await crypto.subtle.importKey("raw", prk, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const block = new Uint8Array(info.length + 1);
  block.set(info);
  block[info.length] = 1;
  const okm = new Uint8Array(await crypto.subtle.sign("HMAC", prkKey, block));
  const raw = okm.subarray(0, 32).slice();
  const key = await crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"]);
  return {key, raw};
}
// The server binds the envelope AAD to request.path, which excludes any query
// string; the client mirrors that by hashing the path without "?…".
function envelopePath(path) {
  const cut = path.indexOf("?");
  return cut < 0 ? path : path.slice(0, cut);
}
async function sealEnvelope(method, path, payload) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await crypto.subtle.encrypt(
    { name: "AES-GCM", iv, additionalData: encoder.encode(token + ":" + method + ":" + envelopePath(path)) },
    sessionKey, encoder.encode(JSON.stringify(payload ?? {}))));
  return { enc: 1, iv: b64url(iv), ct: b64url(ct) };
}
async function openEnvelope(method, path, envelope) {
  const plaintext = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv: unbytes(envelope.iv),
      additionalData: encoder.encode(token + ":" + method + ":" + envelopePath(path)) },
    sessionKey, unbytes(envelope.ct));
  return JSON.parse(new TextDecoder().decode(plaintext));
}
function b64url(input) {
  const bytes = input instanceof ArrayBuffer ? new Uint8Array(input) : input;
  let str = "";
  for (const byte of bytes) str += String.fromCharCode(byte);
  return btoa(str).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

async function api(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const headers = {"Content-Type":"application/json"};
  if (token) headers.Authorization = `Bearer ${token}`;
  const fetchOptions = {...options, headers, cache:"no-store", credentials:"omit"};
  // Non-handshake writes travel as sealed envelopes; the server refuses plaintext.
  if (method !== "GET" && sessionKey) {
    fetchOptions.body = JSON.stringify(await sealEnvelope(method, path, JSON.parse(options.body || "{}")));
  }
  const response = await fetch(path, fetchOptions);
  let result;
  try { result = await response.json(); } catch { result = null; }
  if (result && result.enc === 1 && sessionKey) {
    try { result = await openEnvelope(method, path, result); } catch { result = null; }
  }
  if (!response.ok) {
    if (response.status === 401 && token) expireSession(result);
    throw Error((result && result.error) || `Request failed (${response.status})`);
  }
  return result;
}
// The server dropped this session (idle expiry, restart before persistence,
// account reset). Clear the stored session, return to the sign-in page and
// explain why with a modal notice.
function expireSession(result) {
  const inactivity = !result || result.code === "session_expired";
  clearStoredSession();
  lockTab();
  if (sessionLostDialogOpen) return;
  sessionLostDialogOpen = true;
  text($("#session-lost-message"), inactivity
    ? "This session has been logged out for inactivity. Please sign in again to continue."
    : "This session has ended. Please sign in again to continue.");
  const dialog = $("#session-lost-dialog");
  if (!dialog.open) dialog.showModal();
}
function lockTab() {
  token = null; stats = null; config = null;
  encPrivate = null; sessionKey = null; sessionKeyRaw = null;
  clearStoredSession();
  lastHash = null;
  dbLastCheckAt = null;
  clearTimeout(refreshTimer); refreshTimer = null;
  clearTimeout(releaseCheckTimer); releaseCheckTimer = null;
  clearInterval(dbAgeTimer); dbAgeTimer = null;
  renderDbAge();
  closeAccountPanel(); closeSidebar();
  $("#app").classList.add("hidden");
  $("#auth").classList.remove("hidden");
  $("#password").value = "";
  $("#auth-error").textContent = "";
}
// ---- Per-tab session persistence -------------------------------------------
// sessionStorage holds the bearer token and the raw session key for this tab
// only: a reload — or a server update/restart — continues the same session
// instead of forcing a sign-in. It is per-tab, never sent to the server, and
// is cleared on tab close, sign-out and session expiry.
const SESSION_STORE_KEY = "stats.session";
function storeSession() {
  try {
    if (!token || !sessionKeyRaw) return;
    sessionStorage.setItem(SESSION_STORE_KEY,
      JSON.stringify({token, key: b64url(sessionKeyRaw)}));
  } catch (_) { /* Storage unavailable; the session stays heap-only. */ }
}
function clearStoredSession() {
  try { sessionStorage.removeItem(SESSION_STORE_KEY); } catch (_) { /* Nothing stored. */ }
}
async function restoreStoredSession() {
  let saved = null;
  try { saved = JSON.parse(sessionStorage.getItem(SESSION_STORE_KEY) || "null"); }
  catch (_) { saved = null; }
  if (!saved || typeof saved.token !== "string" || saved.token.length < 32 ||
      saved.token.length > 128 || typeof saved.key !== "string") {
    clearStoredSession();
    return false;
  }
  try {
    const raw = unbytes(saved.key);
    if (raw.length !== 32) throw Error("Invalid session key.");
    token = saved.token;
    sessionKeyRaw = raw;
    sessionKey = await crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"]);
    return true;
  } catch (_) {
    token = null; sessionKey = null; sessionKeyRaw = null;
    clearStoredSession();
    return false;
  }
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
    // Fresh ECDH pair for this login only; enc_key is committed into the signed
    // message so a substituted point breaks both the HMAC proof and the signature.
    const encPair = await generateEcdhPair();
    encPrivate = encPair.privateKey;
    const encKey = b64(await crypto.subtle.exportKey("raw", encPair.publicKey));
    const message = encoder.encode(`${challenge.nonce}:${usernameHash}:${publicKey}:${encKey}`);
    const hmacKey = await crypto.subtle.importKey("raw", verifier, {name:"HMAC", hash:"SHA-256"}, false, ["sign"]);
    const proof = b64(await crypto.subtle.sign("HMAC", hmacKey, message));
    const signature = b64(await crypto.subtle.sign({name:"ECDSA", hash:"SHA-256"}, pair.privateKey, message));
    const body = {nonce:challenge.nonce, username_hash:usernameHash, public_key:publicKey, enc_key:encKey, proof, signature};
    if (challenge.setup) body.verifier = b64(verifier);
    if (challenge.recovery) body.recovery_code = $("#recovery-code").value.trim();
    const result = await api(challenge.setup ? "/api/setup" : "/api/login", {method:"POST", body:JSON.stringify(body)});
    token = result.token;
    // Rebuild the server's uncompressed P-256 point (0x04 || x || y) and derive
    // the session key; it never leaves this tab and is destroyed on lock/logout.
    const serverPoint = new Uint8Array(65);
    serverPoint[0] = 4;
    serverPoint.set(unbytes(result.enc_pub.x), 1);
    serverPoint.set(unbytes(result.enc_pub.y), 33);
    const derived = await sessionKeyFrom(serverPoint);
    sessionKey = derived.key;
    sessionKeyRaw = derived.raw;
    storeSession();
    $("#password").value = "";
    $("#recovery-code").value = "";
    $("#auth").classList.add("hidden");
    $("#app").classList.remove("hidden");
    await loadDashboard();
    await startRefreshLoop();
    startDbAgeTimer();
  } catch (error) {
    encPrivate = null; sessionKey = null; sessionKeyRaw = null;
    clearStoredSession();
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
// Unstacked log10 scale. Cache tokens run ~95% of the combined daily total and
// input/output sit ~2 orders of magnitude below cache, so a linear axis (stacked
// or not) collapses the three series onto each other. Each visible series is now
// drawn from the axis floor to its own value on a log10 axis: ceiling is the next
// power of ten above the largest individual value, floor is the decade of the
// smallest positive value (values below the floor clamp to it, so quiet days sit
// on the baseline). Returns {floor, ceiling, decades}.
function trendScale(source, visible) {
  const keys = Object.keys(visible).filter(key => visible[key]);
  let minPositive = Infinity, max = 0;
  source.forEach(d => keys.forEach(key => {
    const value = d[key] || 0;
    if (value > 0) {
      if (value < minPositive) minPositive = value;
      if (value > max) max = value;
    }
  }));
  if (!(max > 0)) { max = 1; minPositive = 1; }
  const floorExp = Math.floor(Math.log10(minPositive));
  const ceilingExp = Math.floor(Math.log10(max)) + 1;
  return {
    floor: Math.pow(10, floorExp),
    ceiling: Math.pow(10, ceilingExp),
    decades: ceilingExp - floorExp
  };
}
function toggleTrend(key) {
  if(trendVisible[key] && Object.values(trendVisible).filter(Boolean).length===1) return false;
  trendVisible[key]=!trendVisible[key];
  return true;
}
// Momentum window: the last 90 days, but when the source holds fewer days the
// window starts at the earliest available day, so the full chart width shows
// real data instead of empty floor space. Days without data inside the window
// still plot on the baseline.
function trendDates(daily, today) {
  const end = new Date(today);
  end.setUTCHours(0,0,0,0);
  let start = end.getTime() - 89*86_400_000;
  const earliest = (daily || []).map(d => d && d.day).filter(day => typeof day === "string").sort()[0];
  if (earliest) {
    const parsed = Date.parse(earliest + "T00:00:00Z");
    if (Number.isFinite(parsed) && parsed > start && parsed <= end.getTime()) start = parsed;
  }
  const dates = [];
  for (let ms = start; ms <= end.getTime(); ms += 86_400_000) dates.push(new Date(ms).toISOString().slice(0,10));
  return dates;
}
function chart(daily) {
  const mount = $("#trend-chart");
  trendPinned=false;
  mount.replaceChildren();
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox","0 0 720 190"); svg.setAttribute("preserveAspectRatio","none");
  const indexed = new Map(daily.map(d=>[d.day,d]));
  const dates = trendDates(daily, new Date());
  const source = dates.map(day => indexed.get(day) || {input:0,output:0,cache:0});
  // Axis labels follow the actual window instead of always claiming 90 days.
  const daysAgo = dates.length - 1;
  const windowLabel = $("#trend-window"), startLabel = $("#trend-start");
  if (windowLabel) windowLabel.textContent = dates.length >= 90 ? "/ 90 days" : `/ ${dates.length} day${dates.length===1?"":"s"}`;
  if (startLabel) startLabel.textContent = dates.length === 1 ? "TODAY" : daysAgo === 89 ? "90 DAYS AGO" : `${daysAgo} DAY${daysAgo===1?"":"S"} AGO`;
  mount.setAttribute("aria-label", dates.length >= 90 ? "Daily token activity over the last 90 days"
    : `Daily token activity over the last ${dates.length} ${dates.length===1?"day":"days"}`);
  const {floor,decades}=trendScale(source,trendVisible);
  const left=0, right=710, top=15, bottom=173;
  const axis=make("div","trend-y-axis");
  axis.setAttribute("aria-hidden","true");
  for (let i=0;i<=decades;i++) {
    const line = document.createElementNS(svg.namespaceURI,"line");
    const yy=bottom-(bottom-top)*i/decades;
    for (const [key,value] of Object.entries({x1:left,x2:right,y1:yy,y2:yy,stroke:"var(--line)","stroke-dasharray":"3 5"})) line.setAttribute(key,value);
    svg.append(line);
    const label=make("span","",compact(floor*Math.pow(10,i)));
    label.style.top=(yy/190*100)+"%";
    axis.append(label);
  }
  // A single-day window centers its one point instead of dividing by zero.
  const xAt = i => source.length > 1 ? left + i*(right-left)/(source.length-1) : (left+right)/2;
  // Log10 mapping; values below the floor clamp to the baseline.
  const logFloor = Math.log10(floor);
  const yAt = v => bottom - (bottom-top)*(Math.log10(Math.max(v||0,floor))-logFloor)/decades;
  // Unstacked overlay, back to front: cache (gray), input (accent), output (blue).
  // Areas are drawn first and every stroke afterwards so no fill can hide a line.
  const bands = [
    {key:"cache", fill:"rgba(138,141,150,.30)", stroke:"var(--chart-cache)"},
    {key:"input", fill:"rgba(var(--accent-rgb),.40)", stroke:"var(--accent)"},
    {key:"output", fill:"var(--chart-output)", stroke:"var(--chart-output)", opacity:.55}
  ].filter(band=>trendVisible[band.key]);
  const series = bands.map(band => source.map(d => d[band.key]||0));
  bands.forEach((band,bandIndex) => {
    const crest = series[bandIndex].map((v,i) => `${xAt(i)},${yAt(v)}`);
    const area = document.createElementNS(svg.namespaceURI,"path");
    area.setAttribute("d", "M" + crest.join(" L") + ` L${right},${bottom} L${left},${bottom} Z`);
    area.setAttribute("fill", band.fill);
    if (band.opacity !== undefined) area.setAttribute("fill-opacity", band.opacity);
    svg.append(area);
  });
  bands.forEach((band,bandIndex) => {
    const edge = document.createElementNS(svg.namespaceURI,"path");
    edge.setAttribute("d", "M" + series[bandIndex].map((v,i) => `${xAt(i)},${yAt(v)}`).join(" L"));
    edge.setAttribute("fill","none");
    edge.setAttribute("stroke", band.stroke);
    edge.setAttribute("stroke-width","1.5");
    edge.setAttribute("vector-effect","non-scaling-stroke");
    svg.append(edge);
  });
  const guide = svgElement("line",{x1:0,x2:0,y1:top,y2:bottom,stroke:"var(--muted)","stroke-width":1,"stroke-dasharray":"3 4",opacity:0});
  svg.append(guide);
  const dots = bands.map(band => svgElement("circle",{r:3,fill:band.stroke,stroke:"var(--surface)","stroke-width":1.5,"vector-effect":"non-scaling-stroke",opacity:0}));
  dots.forEach(dot => svg.append(dot));
  const hideTrendTip = () => {
    guide.setAttribute("opacity",0);
    dots.forEach(dot => dot.setAttribute("opacity",0));
    $("#calendar-tooltip").classList.add("hidden");
  };
  const showTrend = event => {
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return;
    const svgX=(event.clientX-rect.left)/rect.width*720;
    const idx = Math.max(0, Math.min(source.length-1, Math.round((svgX-left)/(right-left)*(source.length-1))));
    const xx = xAt(idx);
    guide.setAttribute("x1",xx); guide.setAttribute("x2",xx); guide.setAttribute("opacity",1);
    series.forEach((values,bandIndex) => {
      dots[bandIndex].setAttribute("cx",xx);
      dots[bandIndex].setAttribute("cy",yAt(values[idx]));
      dots[bandIndex].setAttribute("opacity",1);
    });
    const input = source[idx].input||0, output = source[idx].output||0, cache = source[idx].cache||0;
    const total = make("small","tip-row tip-total");
    total.append(document.createTextNode("Visible total"), make("b","",fmt(
      (trendVisible.input?input:0)+(trendVisible.output?output:0)+(trendVisible.cache?cache:0))));
    showTip([
      make("strong","",new Date(dates[idx]+"T00:00:00Z").toLocaleDateString("en",{
        timeZone:"UTC",weekday:"long",month:"long",day:"numeric",year:"numeric"
      })),
      ...(trendVisible.input?[tipRow("Input","tip-input",input)]:[]),
      ...(trendVisible.output?[tipRow("Output","tip-output",output)]:[]),
      ...(trendVisible.cache?[tipRow("Cache","tip-cache",cache)]:[]),
      total
    ], event);
  };
  svg.addEventListener("pointermove", event=>{if(!trendPinned && event.pointerType!=="touch") showTrend(event);});
  svg.addEventListener("click",event=>{trendPinned=true;showTrend(event);});
  svg.addEventListener("pointerleave",()=>{if(!trendPinned) hideTrendTip();});
  svg.addEventListener("pointerdown",()=>{trendPinned=false;});
  mount.append(axis,svg);
}
function tipRow(label, cls, value, unit="") {
  const row = make("span","tip-row");
  row.append(make("i","tip-dot " + cls), document.createTextNode(label), make("b","",fmt(value)+(unit?" "+unit:"")));
  return row;
}
function make(tag, cls, value) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (value !== undefined) node.textContent = value;
  return node;
}
function showTip(children, event, anchor) {
  const tip=$("#calendar-tooltip");
  tip.classList.remove("interactive");
  tip.replaceChildren(...children);
  tip.classList.remove("hidden");
  const box=tip.getBoundingClientRect();
  const rect=anchor?.getBoundingClientRect();
  const x=event?.clientX ?? rect?.left ?? 8;
  const y=event?.clientY ?? rect?.top ?? 8;
  tip.style.left=Math.max(8,Math.min(window.innerWidth-box.width-8,x+14))+"px";
  tip.style.top=Math.max(8, y-box.height-14)+"px";
}
function showDayTooltip(node, day, daily, event, mobile=false) {
  const date=new Date(day.date+"T00:00:00Z").toLocaleDateString("en",{
    timeZone:"UTC",weekday:"long",month:"long",day:"numeric",year:"numeric"
  });
  const children=[make("strong","",date),
    make("span","",`${fmt(day.count)} sessions · ${fmt(daily?.messages||0)} messages`),
    make("small","",`${compact((daily?.input||0)+(daily?.output||0))} reported input + output tokens`)];
  if(mobile){
    const details=make("button","tip-details","(show more details)");
    details.type="button";
    details.addEventListener("click",event=>{event.stopPropagation();mobileDay=null;previewDay(day.date);});
    children.push(details);
  }
  const tip=$("#calendar-tooltip");
  showTip(children, event, node);
  tip.classList.toggle("interactive",mobile);
}
function hourTip(bar, hour, count, event) {
  const end = (hour+1)%24;
  showTip([make("strong","",`${String(hour).padStart(2,"0")}:00 – ${String(end).padStart(2,"0")}:00 UTC`),
    make("span","",`${fmt(count)} sessions started`)], event, bar);
}
function closeSidebar() {
  document.body.classList.remove("sidebar-open");
  $("#mobile-menu").setAttribute("aria-expanded","false");
}
function toggleSidebar() {
  const open = document.body.classList.toggle("sidebar-open");
  $("#mobile-menu").setAttribute("aria-expanded", String(open));
}
function closeAccountPanel() {
  $("#account-panel").classList.add("hidden");
  $("#account-menu").setAttribute("aria-expanded","false");
}
function toggleAccountPanel() {
  const nowHidden = $("#account-panel").classList.toggle("hidden");
  $("#account-menu").setAttribute("aria-expanded", String(!nowHidden));
}
async function signOut() {
  try { await api("/api/logout",{method:"POST",body:"{}"}); } finally { lockTab(); }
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
// The 365-day grid is always wider than its scroller. On first load — and
// whenever the user is already sitting at the right edge — the view re-pins to
// the newest days; once the user scrolls left to browse history, refreshes
// leave their position alone. Narrow screens always pin to the right.
function watchCalendarScroll() {
  const scroller = $(".calendar-scroll");
  if (!scroller || calendarScrollWatched) return;
  calendarScrollWatched = true;
  scroller.addEventListener("scroll", () => {
    calendarAtRight = scroller.scrollWidth - scroller.scrollLeft - scroller.clientWidth <= 60;
  }, {passive:true});
}
function syncCalendarScroll() {
  const scroller = $(".calendar-scroll");
  if (!scroller) return;
  watchCalendarScroll();
  if ($("#view-dashboard").classList.contains("hidden")) return; // scroll metrics are meaningless while hidden
  const narrow = window.matchMedia("(max-width:760px)").matches;
  if (narrow || calendarAtRight) scroller.scrollLeft = scroller.scrollWidth;
}
// Pure summary of the trailing 31-day window for the "365 days of making" panel;
// `today` is injected so the window can be tested deterministically.
function calendarFacts(daily, calendar, today) {
  const end = new Date(today);
  if (Number.isNaN(end.getTime())) end.setTime(Date.now());
  const start = new Date(end);
  start.setUTCDate(start.getUTCDate() - 30);
  const from = start.toISOString().slice(0, 10);
  const to = end.toISOString().slice(0, 10);
  const inWindow = (value) => {
    const day = String(value || "");
    return day >= from && day <= to;
  };
  const rows = (daily || []).filter(item => item && inWindow(item.day));
  const sum = (key) => rows.reduce((acc, row) => acc + (Number(row[key]) || 0), 0);
  let sessions = 0;
  let activeDays = 0;
  let busiest = null;
  (calendar || []).forEach(item => {
    if (!item || !inWindow(item.date)) return;
    const count = Number(item.count) || 0;
    sessions += count;
    if (count > 0) {
      activeDays += 1;
      if (!busiest || count > busiest.count) busiest = {date:String(item.date), count};
    }
  });
  return {
    input: sum("input"), output: sum("output"), cache: sum("cache"),
    messages: sum("messages"), sessions, activeDays, busiest,
    days: Math.min(31, (calendar || []).filter(item => item && inWindow(item.date)).length),
  };
}
function renderCalendarFacts(data) {
  const mount = $("#calendar-facts");
  if (!mount) return;
  mount.replaceChildren();
  const facts = calendarFacts(data.daily, data.calendar, new Date(data.updated_at || Date.now()));
  if (!facts.sessions && !facts.input && !facts.output) {
    mount.append(make("p", "calendar-facts-lead",
      "No activity in the last 31 days yet — start a session and these numbers come alive."));
    return;
  }
  const span = facts.days < 31 ? `last ${facts.days} days` : "last 31 days";
  const books = facts.output / 200000; // a 300-page book ≈ 200k tokens
  const lead = make("p", "calendar-facts-lead");
  lead.append(document.createTextNode(`In the ${span} you told it around `));
  lead.append(make("b", "", fmt(facts.input)), document.createTextNode(" words!"));
  if (facts.output > 0) {
    lead.append(document.createTextNode(" It generated "));
    lead.append(make("b", "", fmt(facts.output)), document.createTextNode(" tokens — "));
    if (books >= 0.05) {
      lead.append(document.createTextNode("about "));
      lead.append(make("b", "", (Math.round(books * 10) / 10).toFixed(1)));
      lead.append(document.createTextNode(" 300-page books worth of writing."));
    } else {
      lead.append(document.createTextNode("not quite one 300-page book yet — keep going."));
    }
  } else {
    lead.append(document.createTextNode(" No output yet — tell it more and watch the words stack up."));
  }
  mount.append(lead);
  const busiestDay = facts.busiest
    ? new Date(facts.busiest.date + "T00:00:00Z").toLocaleDateString("en", {month:"short", day:"numeric"})
    : "—";
  const grid = make("div", "calendar-fact-grid");
  [
    ["SESSIONS STARTED", fmt(facts.sessions), `across ${facts.activeDays} active day${facts.activeDays === 1 ? "" : "s"}`],
    ["BUSIEST DAY", fmt(facts.busiest ? facts.busiest.count : 0), facts.busiest ? `${busiestDay} · sessions in a single day` : "no sessions recorded yet"],
    ["MESSAGES EXCHANGED", fmt(facts.messages), "your prompts and its replies"],
    ["CACHED CONTEXT", compact(facts.cache), "tokens re-read from memory"],
  ].forEach(([label, value, note]) => {
    const card = make("div", "calendar-fact");
    card.append(make("small", "", label), make("strong", "", value), make("span", "", note));
    grid.append(card);
  });
  mount.append(grid);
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
    const bar = make("div","hour-bar");
    bar.style.height = Math.max(3, count/max*100) + "%";
    bar.tabIndex = 0;
    bar.setAttribute("aria-label",`${String(hour).padStart(2,"0")}:00 UTC · ${fmt(count)} sessions`);
    bar.addEventListener("pointerenter",event=>hourTip(bar,hour,count,event));
    bar.addEventListener("pointermove",event=>hourTip(bar,hour,count,event));
    bar.addEventListener("focus",event=>hourTip(bar,hour,count,event));
    bar.addEventListener("click",event=>{
      hours.querySelectorAll(".hour-bar").forEach(item=>item.classList.toggle("selected",item===bar));
      hours.classList.add("has-selection");
      hourTip(bar,hour,count,event);
    });
    bar.addEventListener("pointerleave",()=>$("#calendar-tooltip").classList.add("hidden"));
    bar.addEventListener("blur",()=>$("#calendar-tooltip").classList.add("hidden"));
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
    node.addEventListener("pointermove",event=>{
      if(!window.matchMedia("(max-width:760px)").matches) showDayTooltip(node,day,byDay.get(day.date),event);
    });
    node.addEventListener("pointerleave",()=>{
      if(!window.matchMedia("(max-width:760px)").matches) $("#calendar-tooltip").classList.add("hidden");
    });
    node.addEventListener("focus",()=>{
      if(!window.matchMedia("(max-width:760px)").matches) showDayTooltip(node,day,byDay.get(day.date));
    });
    node.addEventListener("blur",()=>{
      if(!window.matchMedia("(max-width:760px)").matches) $("#calendar-tooltip").classList.add("hidden");
    });
    node.addEventListener("click",event=>{
      if(window.matchMedia("(max-width:760px)").matches){
        mobileDay=day.date;
        showDayTooltip(node,day,byDay.get(day.date),event,true);
      } else previewDay(day.date);
    });
    cal.append(node);
  });
  const totalSessions = make("b","stat-num",fmt(data.calendar.reduce((sum,d)=>sum+d.count,0)));
  $("#calendar-total").replaceChildren(totalSessions,document.createTextNode(" SESSIONS"));
  const activeCount = make("b","stat-num",fmt(data.calendar.filter(d=>d.count).length));
  $("#active-days").replaceChildren(activeCount,document.createTextNode(" ACTIVE DAYS"));
  renderCalendarFacts(data);
  const preview = $("#project-preview"); preview.replaceChildren();
  (data.projects.slice(0,4)).forEach(p => {
    const row = make("div","project-entry");
    row.append(make("span","project-glyph","▧"));
    const copy = make("div","project-copy");
    copy.append(make("b","",p.name),make("small","",`${fmt(p.sessions)} total sessions`));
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
  table($("#model-table"),["MODEL","PROVIDER / ID","ASSISTANT MESSAGES","INPUT","OUTPUT"],
    data.models.map(m => [m.label||m.name,m.name,fmt(m.messages),fmt(m.input),fmt(m.output)]));
  table($("#catalog-table"),["SAVED MODEL","PROVIDER / ID"],
    (data.catalog||[]).map(m => [m.name,m.key]));
  syncCalendarScroll();
  wasNarrow = window.matchMedia("(max-width:760px)").matches;
}
function renderServerCard(entries) {
  const total = entries.length;
  const online = entries.filter(s=>s.latest?.healthy).length;
  text($("#stat-servers"), total ? `${online} / ${total}` : "—");
  text($("#stat-servers-foot"), total ? "Online / total tracked" : "No servers tracked yet");
}
async function loadDashboard() {
  try {
    const [data, settings, servers] = await Promise.all([api("/api/stats"),api("/api/config"),api("/api/servers")]);
    stats = data; config = settings;
    markDbCheck();
    renderDashboard(data); renderConfig(settings); renderServerCard(servers);
  } catch (error) {
    if (!token) return;
    const alert = $("#db-alert");
    alert.textContent = error.message + " Open Configuration to set the database path.";
    alert.classList.remove("hidden");
    try { config = await api("/api/config"); renderConfig(config); } catch (_) { /* Already reported */ }
  } finally { if(token) await checkForUpdates(); }
}
function changelogKind(value) {
  const line = String(value || "").trim().replace(/^(?:[-*+]|\d+\.)\s+/, "").replace(/^\[[ xX]\]\s*/, "");
  if (/^(?:feat(?:ure)?|add(?:ed|s|ing)?|new)\b/i.test(line)) return "added";
  if (/^(?:remove(?:d|s|ing)?|delete(?:d|s)?|drop(?:ped|s)?|deprecat(?:e|ed|ion))\b/i.test(line)) return "removed";
  if (/^(?:fix(?:ed|es|ing)?|bug(?:fix)?|repair(?:ed|s)?|security)\b/i.test(line)) return "fixed";
  return "changed";
}
// Bare http(s) URLs (e.g. the "**Full Changelog**:" line GitHub appends to
// release notes) become real links too; trailing sentence punctuation is trimmed.
function releaseInlineUrl(part) {
  if (!/^https?:\/\//i.test(part)) return null;
  const url = part.replace(/[.,;:!?]+$/, "");
  return /^https?:\/\//i.test(url) ? url : null;
}
function appendReleaseInline(parent, value) {
  const parts = String(value).split(/(\[[^\]]+\]\(https:\/\/[^)\s]+\)|\*\*[^*]+\*\*|`[^`]+`|https?:\/\/[^\s<>()\[\]]+)/g);
  for (const part of parts) {
    const link = part.match(/^\[([^\]]+)\]\((https:\/\/[^)\s]+)\)$/);
    const url = releaseInlineUrl(part);
    if (link) {
      const anchor = document.createElement("a");
      anchor.href = link[2];
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
      anchor.textContent = link[1];
      parent.append(anchor);
    } else if (url) {
      const anchor = document.createElement("a");
      anchor.className = "release-link";
      anchor.href = url;
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
      anchor.textContent = url;
      parent.append(anchor);
    } else if (part.startsWith("**") && part.endsWith("**")) {
      const strong = document.createElement("strong");
      strong.textContent = part.slice(2, -2);
      parent.append(strong);
    } else if (part.startsWith("`") && part.endsWith("`")) {
      const code = document.createElement("code");
      code.textContent = part.slice(1, -1);
      parent.append(code);
    } else if (part) parent.append(document.createTextNode(part));
  }
}
function renderReleaseNotes(body) {
  const fragment = document.createDocumentFragment();
  let list = null;
  for (const raw of String(body || "").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) { list = null; continue; }
    const heading = line.match(/^(#{1,3})\s+(.+)$/);
    if (heading) {
      list = null;
      const node = document.createElement(`h${heading[1].length + 2}`);
      appendReleaseInline(node, heading[2].replace(/\s+#+$/, ""));
      fragment.append(node);
      continue;
    }
    const bullet = line.match(/^(?:[-*+]\s+|\d+[.)]\s+)(.+)$/);
    if (bullet) {
      if (!list) {
        list = document.createElement("ul");
        list.className = "release-note-list";
        fragment.append(list);
      }
      const item = document.createElement("li");
      item.className = `release-note-item is-${changelogKind(bullet[1])}`;
      const marker = document.createElement("i");
      marker.className = "release-note-marker";
      marker.setAttribute("aria-hidden", "true");
      marker.textContent = item.classList.contains("is-added") ? "+" :
        item.classList.contains("is-removed") ? "−" :
        item.classList.contains("is-fixed") ? "✓" : "•";
      const copy = document.createElement("span");
      appendReleaseInline(copy, bullet[1]);
      item.append(marker, copy);
      list.append(item);
      continue;
    }
    list = null;
    if (/^(?:---+|\*\*\*+)$/.test(line)) {
      fragment.append(document.createElement("hr"));
      continue;
    }
    const paragraph = document.createElement("p");
    paragraph.className = "release-description";
    appendReleaseInline(paragraph, line.replace(/^>\s?/, ""));
    fragment.append(paragraph);
  }
  return fragment;
}
function showChangelog(info, heading) {
  const dialog = $("#changelog-dialog");
  text($("#changelog-title"), heading || `What’s new in ${info.latest}`);
  text($("#changelog-subtitle"), `Version ${info.latest} · ${info.commits?.length || 0} commits since the previous release`);
  const content = $("#changelog-content");
  content.replaceChildren();
  if (info.body?.trim()) {
    content.append(renderReleaseNotes(info.body.trim()));
  }
  if (info.commits?.length) {
    const list = document.createElement("ol");
    list.className = "changelog-list";
    for (const commit of info.commits) {
      const item = document.createElement("li");
      item.className = `is-${changelogKind(commit.message)}`;
      const marker = document.createElement("i");
      marker.className = "changelog-marker";
      marker.setAttribute("aria-hidden", "true");
      marker.textContent = item.classList.contains("is-added") ? "+" :
        item.classList.contains("is-removed") ? "−" :
        item.classList.contains("is-fixed") ? "✓" : "•";
      const copy = document.createElement("span");
      copy.className = "changelog-copy";
      copy.textContent = commit.message;
      const sha = document.createElement("a");
      sha.className = "changelog-commit";
      sha.textContent = String(commit.sha || "").slice(0, 7);
      const url = String(commit.url || "");
      if (/^https:\/\/github\.com\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+\/commit\/[a-f0-9]{40}$/i.test(url)) {
        sha.href = url;
        sha.target = "_blank";
        sha.rel = "noopener noreferrer";
        sha.setAttribute("aria-label", `Open commit ${sha.textContent} on GitHub`);
      } else {
        sha.removeAttribute("href");
        sha.setAttribute("aria-disabled", "true");
      }
      item.append(marker, copy, sha);
      list.append(item);
    }
    content.append(list);
  } else if (!info.body?.trim()) {
    const empty = document.createElement("p");
    empty.className = "release-description";
    empty.textContent = "A fresh release, ready for your next session.";
    content.append(empty);
  }
  dialog.showModal();
}
async function openVersionChangelog() {
  try {
    if (!releaseInfo) releaseInfo = await api("/api/updates");
    const version = releaseInfo.updated_to || releaseInfo.latest || releaseInfo.current;
    showChangelog(releaseInfo, `What’s new in ${version}`);
  } catch (_) {
    showToast("Couldn’t load release notes. Please try again.", "error");
  }
}

// ---- In-app changelog feed ----------------------------------------------------
// The browser never calls GitHub directly (the site CSP keeps connect-src on
// 'self'), so pages of the public release history arrive through /api/changelog
// and are rendered with the same release-notes renderer the update dialog uses.
// Pages load lazily: the first on view entry, then as the sentinel scrolls in.
function changelogDate(value) {
  const stamp = String(value || "");
  if (!stamp) return "Unknown date";
  const date = new Date(stamp);
  if (Number.isNaN(date.getTime())) return stamp;
  return date.toLocaleDateString("en", {year:"numeric", month:"short", day:"numeric"});
}
function changelogReleaseCard(release) {
  const card = make("article", "changelog-release");
  const head = make("div", "changelog-release-head");
  const tag = make("a", "changelog-release-tag", release.tag || "Release");
  const url = String(release.url || "");
  if (/^https:\/\/github\.com\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+\//i.test(url)) {
    tag.href = url;
    tag.target = "_blank";
    tag.rel = "noopener noreferrer";
    tag.setAttribute("aria-label", `Open ${release.tag || "release"} on GitHub`);
  } else {
    tag.removeAttribute("href");
    tag.setAttribute("aria-disabled", "true");
  }
  head.append(tag, make("time", "changelog-release-date", changelogDate(release.date)));
  const body = make("div", "changelog-release-body");
  const notes = String(release.body || "").trim();
  if (notes) body.append(renderReleaseNotes(notes));
  else body.append(make("p", "release-description", "No release notes were published for this version."));
  card.append(head, body);
  return card;
}
function changelogRetryButton() {
  const retry = make("button", "text-link", "TRY AGAIN ↗");
  retry.type = "button";
  retry.addEventListener("click", () => {
    changelogErrored = false;
    loadChangelogPage();
  });
  return retry;
}
function maybeLoadMoreChangelog() {
  if (!changelogStarted || changelogLoading || changelogDone || changelogErrored) return;
  if ($("#view-changelog").classList.contains("hidden")) return;
  const sentinel = $("#changelog-sentinel");
  if (!sentinel) return;
  if (sentinel.getBoundingClientRect().top < window.innerHeight + 500) loadChangelogPage();
}
async function loadChangelogPage() {
  if (changelogLoading || changelogDone || changelogErrored) return;
  changelogLoading = true;
  const status = $("#changelog-status");
  status.classList.remove("hidden");
  text(status, changelogPage ? "Loading more releases…" : "Loading the release history…");
  try {
    const data = await api(`/api/changelog?page=${changelogPage + 1}&per_page=${CHANGELOG_PAGE_SIZE}`);
    changelogPage += 1;
    const feed = $("#changelog-feed");
    (data.releases || []).forEach(release => feed.append(changelogReleaseCard(release)));
    changelogDone = !data.has_more;
    if (changelogDone) {
      text(status, !(data.releases || []).length && changelogPage === 1
        ? "No releases have been published yet."
        : "You’re all caught up — that’s the complete public history.");
    } else {
      status.classList.add("hidden");
    }
    maybeLoadMoreChangelog(); // a short first page should keep filling the viewport
  } catch (error) {
    changelogErrored = true;
    status.replaceChildren(document.createTextNode(error.message + " "), changelogRetryButton());
  } finally {
    changelogLoading = false;
  }
}
function ensureChangelogFeed() {
  if (changelogStarted) { maybeLoadMoreChangelog(); return; }
  changelogStarted = true;
  const sentinel = $("#changelog-sentinel");
  if (sentinel && "IntersectionObserver" in window) {
    new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) maybeLoadMoreChangelog();
    }, {rootMargin:"500px 0px"}).observe(sentinel);
  }
  window.addEventListener("scroll", () => {
    if (changelogScrollQueued) return;
    changelogScrollQueued = true;
    requestAnimationFrame(() => {
      changelogScrollQueued = false;
      maybeLoadMoreChangelog();
    });
  }, {passive:true});
  loadChangelogPage();
}
function showToast(message, kind="") {
  const toast=$("#toast");
  toast.textContent=message;
  toast.classList.toggle("toast-error",kind==="error");
  toast.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer=setTimeout(()=>toast.classList.add("hidden"),4200);
}
function setUpdateFrequency(value) {
  const valid=["never","12h","24h"].includes(value)?value:"12h";
  document.querySelectorAll("[data-update-frequency]").forEach(button=>{
    button.setAttribute("aria-pressed",String(button.dataset.updateFrequency===valid));
  });
  const labels={never:"Automatic update checks are off.", "12h":"Automatic checks are set to every 12 hours.",
    "24h":"Automatic checks are set to every 24 hours."};
  $("#update-check-status").textContent=labels[valid];
}
function scheduleUpdateCheck() {
  clearTimeout(releaseCheckTimer);
  const frequency=config?.update_check||"12h";
  const hours=frequency==="12h"?12:frequency==="24h"?24:0;
  if(!token||!hours) return;
  const waitForVisible=()=>{
    if(!token) return;
    if(document.visibilityState==="visible") checkForUpdates();
    else releaseCheckTimer=setTimeout(waitForVisible,60*1000);
  };
  releaseCheckTimer=setTimeout(waitForVisible,hours*60*60*1000);
}
async function checkForUpdates({manual=false}={}) {
  if(!manual && config?.update_check==="never") {
    $("#update-check-status").textContent="Automatic update checks are off. Use Check Now to request one manually.";
    clearTimeout(releaseCheckTimer);
    return;
  }
  $("#update-check-status").textContent=manual?"Checking GitHub releases…":
    `Checking GitHub releases · every ${config?.update_check||"12h"}…`;
  try {
    releaseInfo = await api("/api/updates");
    const hasPackage=Boolean(releaseInfo.available&&releaseInfo.asset_url);
    if (releaseInfo.available) {
      text($("#update-current"), releaseInfo.current);
      text($("#update-latest"), releaseInfo.latest);
      $("#update-banner").classList.remove("hidden");
      $("#update-now").disabled=false;
      $("#update-now").title=hasPackage?"Download and install this release":"Release package is not available yet.";
    } else {
      $("#update-banner").classList.add("hidden");
      $("#update-now").disabled=true;
    }
    $("#install-update").classList.toggle("hidden",!releaseInfo.available);
    $("#install-update").disabled=!releaseInfo.available;
    $("#update-check-status").textContent=releaseInfo.available?
      `Version ${releaseInfo.latest} is available.`:`You’re up to date · version ${releaseInfo.current}.`;
    const pending = releaseInfo.updated_to;
    const initialKey = `opencode-stats-welcome-${releaseInfo.latest}`;
    if (pending) {
      showChangelog({...releaseInfo, latest:pending}, `Updated to ${pending}`);
    } else if (setupMode && !localStorage.getItem(initialKey)) {
      showChangelog(releaseInfo, `Welcome · version ${releaseInfo.current}`);
      localStorage.setItem(initialKey, "seen");
    }
    if(manual&&!releaseInfo.available) showToast("Already on latest software version!");
  } catch (_) {
    $("#update-check-status").textContent="Couldn’t reach GitHub releases. You can try again.";
    if(manual) showToast("Couldn’t check GitHub releases. Please try again.", "error");
  } finally { scheduleUpdateCheck(); }
}
async function installUpdate() {
  if(!releaseInfo?.available||!releaseInfo.asset_url) {
    showToast(releaseInfo?.available?"This release does not have a downloadable ZIP yet.":"No downloadable update is available.");
    return;
  }
  const buttons=[$("#update-now"),$("#install-update")];
  buttons.forEach(button=>{button.disabled=true;});
  $("#update-now").textContent="Preparing update…";
  $("#install-update").textContent="Preparing update…";
  const progress=$("#update-progress");
  const downloadProgress=$("#update-download-progress");
  const installProgress=$("#update-install-progress");
  const progressBar=$("#update-progress-bar");
  const progressSize=$("#update-progress-size");
  const progressMessage=$("#update-progress-message");
  progress.classList.remove("hidden");
  downloadProgress.classList.remove("hidden");
  installProgress.classList.add("hidden");
  progressSize.textContent="Preparing download…";
  progressBar.removeAttribute("value");
  let requestAccepted=false;
  let requestError=null;
  api("/api/updates/apply",{method:"POST",body:"{}"})
    .then(()=>{requestAccepted=true;})
    .catch(error=>{requestError=error;});
  try {
    for(let attempt=0;attempt<300;attempt++) {
      if(requestError) throw requestError;
      let state=null;
      try {
        state=await api("/api/updates/progress");
      } catch(error) {
        if(!(error instanceof TypeError) && !/^Request failed \((?:502|503|504)\)$/.test(error.message)) throw error;
      }
      if(state?.stage==="error") throw Error(state.error||"The update download failed.");
      if(state) {
        if(state.stage==="downloading") {
          downloadProgress.classList.remove("hidden");
          installProgress.classList.add("hidden");
          const downloaded=Number(state.downloaded)||0;
          const total=Number(state.total)||0;
          progressSize.textContent=total?
            `${(downloaded/1_000_000).toFixed(2)} MB / ${(total/1_000_000).toFixed(2)} MB`:
            `${(downloaded/1_000_000).toFixed(2)} MB downloaded`;
          if(total) progressBar.value=Math.min(100,downloaded/total*100);
          else progressBar.removeAttribute("value");
        } else if(state.stage==="preparing") {
          progressSize.textContent="Preparing download…";
          progressBar.removeAttribute("value");
        } else if(state.stage==="installing") {
          downloadProgress.classList.add("hidden");
          installProgress.classList.remove("hidden");
          progressMessage.textContent="Installing update…";
        }
      }
      if(requestError) throw requestError;
      try {
        const response=await fetch("/api/status",{cache:"no-store",credentials:"omit"});
        const status=await response.json();
        if(response.ok && status.version===releaseInfo.latest) {
          downloadProgress.classList.add("hidden");
          installProgress.classList.remove("hidden");
          progressMessage.textContent="✅ Updated! Restarting...";
          $("#update-check-status").textContent="✅ Updated! Restarting...";
          await new Promise(resolve=>setTimeout(resolve,900));
          location.reload();
          return;
        }
      } catch (_) { /* The dashboard is restarting. */ }
      if(requestAccepted && !$("#update-progress").classList.contains("hidden")) {
        downloadProgress.classList.add("hidden");
        installProgress.classList.remove("hidden");
        progressMessage.textContent="Installing update…";
      }
      await new Promise(resolve=>setTimeout(resolve,350));
    }
    throw Error("The update did not come back online. Restart the dashboard manually.");
  } catch(error) {
    buttons.forEach(button=>{button.disabled=false;});
    $("#update-now").textContent="Update Now";
    $("#install-update").textContent="Download & Install Update";
    progress.classList.add("hidden");
    $("#update-check-status").textContent=error.message;
    showToast(error.message,"error");
  }
}
async function serviceControl(action) {
  const restart=action==="restart";
  if(!window.confirm(restart
    ?"Restart the dashboard now? Open tabs stay signed in and refresh automatically."
    :"Shut the dashboard down? It stays offline until you start it again.")) return;
  const buttons=[$("#service-restart"),$("#service-shutdown")];
  buttons.forEach(button=>{button.disabled=true;});
  $("#service-message").textContent=restart?"Restarting the dashboard…":"Shutting the dashboard down…";
  try { await api(`/api/service/${action}`,{method:"POST",body:"{}"}); }
  catch(error) {
    buttons.forEach(button=>{button.disabled=false;});
    $("#service-message").textContent=error.message;
    showToast(error.message,"error");
    return;
  }
  if(!restart) {
    $("#service-message").textContent="The dashboard is offline. Start it again to bring the dashboard back.";
    return;
  }
  // The service relaunches itself; wait for it to answer again, then reload.
  for(let attempt=0;attempt<120;attempt++) {
    try {
      const response=await fetch("/api/status",{cache:"no-store",credentials:"omit"});
      if(response.ok) { location.reload(); return; }
    } catch (_) { /* Still restarting. */ }
    await new Promise(resolve=>setTimeout(resolve,500));
  }
  buttons.forEach(button=>{button.disabled=false;});
  $("#service-message").textContent="The dashboard has not come back online. Start it manually.";
}
async function syncHash() {
  try { lastHash = (await api("/api/stats/fingerprint")).hash; markDbCheck(); } catch (_) { /* The next cycle will retry */ }
}
async function startRefreshLoop() {
  clearTimeout(refreshTimer);
  await syncHash();
  refreshCycle();
}
function refreshCycle() {
  clearTimeout(refreshTimer);
  const seconds = Number(config?.refresh_interval) || 60;
  refreshTimer = setTimeout(async () => {
    if (!token) return;
    if (document.visibilityState !== "visible") { refreshCycle(); return; }
    await pollFingerprint();
    refreshCycle();
  }, seconds*1000);
}
async function pollFingerprint() {
  if (refreshing || !token) return;
  refreshing = true;
  let changed = false;
  try {
    const result = await api("/api/stats/fingerprint");
    markDbCheck();
    // The server updated underneath this tab (restart, in-app update): reload
    // so the new build's HTML/CSS/JS is picked up; the stored session carries
    // the user straight back in.
    if (result.version && serverVersion && result.version !== serverVersion) {
      location.reload();
      return;
    }
    changed = result.hash !== lastHash;
    if (changed) lastHash = result.hash;
  } catch (error) {
    const alert = $("#db-alert");
    if (alert.classList.contains("hidden")) {
      alert.textContent = error.message + " Open Configuration to check the database path.";
      alert.classList.remove("hidden");
    }
  } finally { refreshing = false; }
  if (changed) await silentRefresh();
}
async function silentRefresh() {
  if (refreshing || !token) return;
  refreshing = true;
  try {
    const [data, servers] = await Promise.all([api("/api/stats"),api("/api/servers")]);
    stats = data;
    markDbCheck();
    renderDashboard(data); renderServerCard(servers);
    $("#db-alert").classList.add("hidden");
  } catch (error) {
    const alert = $("#db-alert");
    alert.textContent = error.message + " Open Configuration to check the database path.";
    alert.classList.remove("hidden");
  } finally { refreshing = false; }
}
// ---- DB read-liveness indicator --------------------------------------------
// The header bubble reports how long ago the server last read the OpenCode
// database. The client's receive time is the source of truth (the server's
// checked_at is informational only), so clock skew can never make the
// count-up negative.
function dbHealth(elapsedMs, intervalSec) {
  // Thresholds (elapsed ms): "good" within one poll interval plus a 3s grace
  // for slow networks; "warn" beyond the grace but within one more missed
  // cycle (3*interval + 3s); "bad" when the server has not answered longer.
  const grace = (intervalSec + 3) * 1000;
  if (elapsedMs <= grace) return "good";
  if (elapsedMs <= (3 * intervalSec + 3) * 1000) return "warn";
  return "bad";
}
function markDbCheck() { dbLastCheckAt = Date.now(); }
function renderDbAge() {
  const dot = $("#db-health"), age = $("#db-check-age");
  if (!dot || !age) return; // a cached template may predate the indicator
  if (!dbLastCheckAt) {
    text(age, "Awaiting first .db check…");
    dot.className = "live-dot";
    age.className = "";
    return;
  }
  const interval = Number(config?.refresh_interval) || 60;
  const elapsed = Math.max(0, Date.now() - dbLastCheckAt);
  const seconds = Math.floor(elapsed / 1000);
  const value = seconds < 60 ? seconds : Math.floor(seconds / 60);
  const unit = seconds < 60 ? (seconds === 1 ? "second" : "seconds")
    : (value === 1 ? "minute" : "minutes");
  text(age, `Time since last .db check: ${value} ${unit} ago`);
  const state = dbHealth(elapsed, interval);
  dot.className = "live-dot db-" + state;
  age.className = "db-" + state;
}
function startDbAgeTimer() {
  clearInterval(dbAgeTimer);
  renderDbAge();
  dbAgeTimer = setInterval(renderDbAge, 1000);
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
  const intervals=[...$("#refresh-interval").options].map(option=>Number(option.value));
  const interval=intervals.includes(Number(settings.refresh_interval))?Number(settings.refresh_interval):60;
  $("#refresh-interval").value=String(interval);
  setUpdateFrequency(settings.update_check);
  $("#server-fields").replaceChildren();
  settings.servers.forEach(s=>serverField(s.name,s.url));
}
async function saveConfig() {
  const servers=[...$("#server-fields").children].map(row=>({
    name:row.children[0].value.trim(),url:row.children[1].value.trim()
  }));
  try {
    const selectedUpdateCheck=document.querySelector("[data-update-frequency][aria-pressed=true]")?.dataset.updateFrequency||"12h";
    await api("/api/config",{method:"PUT",body:JSON.stringify({
      database:$("#db-path").value.trim(),servers,
      refresh_interval:Number($("#refresh-interval").value),update_check:selectedUpdateCheck
    })});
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
function latencySamples(history, now) {
  return history.filter(sample=>Number.isFinite(sample.at) &&
    sample.at>=now-24*60*60*1000 && sample.at<=now).slice().sort((a,b)=>a.at-b.at);
}
function latencyX(at, start, end, left, right) {
  return left+(end===start ? .5 : Math.max(0,Math.min(1,(at-start)/(end-start))))*(right-left);
}
function latencyColor(state) {
  return state==="good" ? "var(--accent)" : state==="warn" ? "#eab95d" : "#f06b70";
}
function nearestSample(samples, at) {
  let best = null;
  samples.forEach(sample => {
    if (!best || Math.abs(sample.at-at) < Math.abs(best.at-at)) best = sample;
  });
  return best;
}
function renderLatency(server) {
  latencyPinned=false;
  text($("#server-detail-name"),server?.name||"Choose a server");
  const now=Date.now();
  const samples=latencySamples(server?.history||[],now);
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
    ["#latency-start","#latency-middle","#latency-end"].forEach(selector=>text($(selector),"—"));
    mount.append(make("div","latency-empty","No samples yet · ping the server to start its 24-hour history."));
    return;
  }
  const width=720,height=220,left=3,right=717,top=12,bottom=20;
  const max=Math.max(100,...samples.map(s=>s.latency_ms||0))*1.18;
  const start=samples[0].at, end=samples[samples.length-1].at;
  const x=(at)=>latencyX(at,start,end,left,right);
  const axisTime=at=>new Date(at).toLocaleString([], {month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});
  text($("#latency-start"),axisTime(start));
  text($("#latency-middle"),end===start?"":axisTime((start+end)/2));
  text($("#latency-end"),end===start?"":axisTime(end));
  const y=(ms)=>height-bottom-(ms/max)*(height-top-bottom);
  // The y-axis lives in HTML, not inside the stretched SVG: preserveAspectRatio="none"
  // would squeeze SVG text on narrow screens.
  const body=make("div","latency-chart-body");
  const yAxis=make("div","latency-y-axis");
  yAxis.setAttribute("aria-hidden","true");
  const svg=svgElement("svg",{viewBox:`0 0 ${width} ${height}`,preserveAspectRatio:"none",role:"img",
    "aria-label":`${server.name}: ${samples.length} health checks and latency in milliseconds in the last 24 hours`});
  for(let i=0;i<4;i++){
    const value=Math.round(max*i/3);
    const yy=y(value);
    svg.append(svgElement("line",{x1:left,x2:right,y1:yy,y2:yy,stroke:"var(--line)","stroke-dasharray":"3 6"}));
    const label=make("span","",compact(value));
    label.style.top=(yy/height*100)+"%";
    yAxis.append(label);
  }
  for(const fraction of [0,.5,1]){
    const xx=left+(width-left-right)*fraction;
    svg.append(svgElement("line",{x1:xx,x2:xx,y1:top,y2:height-bottom,stroke:"var(--line)","stroke-dasharray":"2 8"}));
  }
  // One continuous colored line; per-sample bubbles were removed because dense
  // check intervals clustered them into an unreadable band.
  samples.forEach((sample,index)=>{
    if(index===0) return;
    const before=samples[index-1];
    const state=healthState(sample);
    svg.append(svgElement("line",{x1:x(before.at),y1:y(before.latency_ms||0),x2:x(sample.at),y2:y(sample.latency_ms||0),
      stroke:latencyColor(state),"stroke-width":2.2,"vector-effect":"non-scaling-stroke",opacity:.75}));
  });
  const guide=svgElement("line",{x1:0,x2:0,y1:top,y2:height-bottom,stroke:"var(--muted)","stroke-width":1,"stroke-dasharray":"3 4",opacity:0});
  const dot=svgElement("circle",{r:3.5,stroke:"var(--surface)","stroke-width":1.5,"vector-effect":"non-scaling-stroke",opacity:0});
  svg.append(guide,dot);
  const hideLatencyTip=()=>{
    guide.setAttribute("opacity",0);
    dot.setAttribute("opacity",0);
    $("#calendar-tooltip").classList.add("hidden");
  };
  const showLatency=event=>{
    const rect=svg.getBoundingClientRect();
    if(!rect.width) return;
    const svgX=(event.clientX-rect.left)/rect.width*width;
    const at=start+Math.max(0,Math.min(1,(svgX-left)/(right-left)))*(end-start);
    const sample=nearestSample(samples,at);
    if(!sample) return;
    const xx=x(sample.at);
    guide.setAttribute("x1",xx);guide.setAttribute("x2",xx);guide.setAttribute("opacity",1);
    const state=healthState(sample);
    dot.setAttribute("cx",xx);
    dot.setAttribute("cy",y(sample.latency_ms||0));
    dot.setAttribute("fill",latencyColor(state));
    dot.setAttribute("opacity",1);
    showTip([
      make("strong","",new Date(sample.at).toLocaleString()),
      tipRow("Ping","tip-"+state,sample.latency_ms,"ms"),
      make("small","",healthLabel(sample))
    ],event);
  };
  svg.addEventListener("pointermove",event=>{if(!latencyPinned && event.pointerType!=="touch") showLatency(event);});
  svg.addEventListener("click",event=>{latencyPinned=true;showLatency(event);});
  svg.addEventListener("pointerleave",()=>{if(!latencyPinned) hideLatencyTip();});
  svg.addEventListener("pointerdown",()=>{latencyPinned=false;});
  body.append(yAxis,svg);
  mount.append(body);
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
    if(server.providers?.length) copy.append(make("small","",`Providers: ${server.providers.join(", ")}`));
    if(server.models?.length) copy.append(make("small","",`Models: ${server.models.join(", ")}`));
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
function serverSpinner(label="Loading endpoints…") {
  const wrap=make("div","server-loading");
  wrap.setAttribute("role","status");
  const svg=svgElement("svg",{viewBox:"0 0 24 24",width:"20",height:"20","aria-hidden":"true"});
  svg.append(svgElement("circle",{cx:12,cy:12,r:9,fill:"none",stroke:"var(--line)","stroke-width":2.5}));
  // ~1/4 arc of the 2π·9≈56.5 circumference in the accent colour.
  svg.append(svgElement("circle",{cx:12,cy:12,r:9,fill:"none",stroke:"var(--accent)","stroke-width":2.5,
    "stroke-linecap":"round","stroke-dasharray":"16 41","stroke-dashoffset":"-7"}));
  wrap.append(svg,make("span","",label));
  return wrap;
}
async function loadServers(check=false) {
  if(check && checkingServers) return;
  const button=$("#probe-refresh");
  const list=$("#server-list");
  // First paint of the list can take seconds while offline endpoints hit their
  // probe timeout; show a spinner instead of an empty panel. Never clobber an
  // existing list, the "nothing monitored" note, or an error message.
  if(!list.querySelector(".server-row,.monitor-empty")) list.replaceChildren(serverSpinner(check?"Checking endpoints…":"Loading endpoints…"));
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
  const labels={dashboard:"Overview",projects:"Projects & sessions",models:"Models & tokens",servers:"LLM servers",config:"Configuration",changelog:"Changelog"};
  text($("#breadcrumb"),labels[name]||name);
  closeSidebar();
  if(name==="servers") loadServers(true);
  if(name==="changelog") ensureChangelogFeed();
  if(name==="dashboard") syncCalendarScroll();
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
function ensureChartControls() {
  // A running production server may still have the previous template cached.
  const legend=$(".chart-legend");
  if(legend && !legend.querySelector("[data-series]")){
    legend.replaceChildren();
    [["input","legend-accent","Input tokens"],["output","legend-output","Output tokens"],
      ["cache","legend-cache","Cache tokens"]].forEach(([key,cls,label])=>{
      const button=make("button");
      button.type="button"; button.dataset.series=key; button.setAttribute("aria-pressed","true");
      button.append(make("i",cls),make("span","",label));
      legend.append(button);
    });
  }
  const axis=document.querySelectorAll(".latency-axis span");
  ["latency-start","latency-middle","latency-end"].forEach((id,index)=>{
    if(axis[index] && !axis[index].id) axis[index].id=id;
  });
}
document.addEventListener("DOMContentLoaded",async()=>{
  ensureChartControls();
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
  $("#mobile-menu").addEventListener("click",toggleSidebar);
  $("#sidebar-backdrop").addEventListener("click",closeSidebar);
  document.querySelectorAll("[data-series]").forEach(button=>button.addEventListener("click",()=>{
    const key=button.dataset.series;
    if(!toggleTrend(key)) return;
    button.setAttribute("aria-pressed",String(trendVisible[key]));
    $("#calendar-tooltip").classList.add("hidden");
    if(stats) chart(stats.daily);
  }));
  document.addEventListener("click",event=>{
    if(!event.target.closest("#hours-chart")){
      $("#hours-chart").classList.remove("has-selection");
      $("#hours-chart").querySelectorAll(".selected").forEach(item=>item.classList.remove("selected"));
    }
    if(!event.target.closest("#calendar, #calendar-tooltip, #trend-chart, #hours-chart, #latency-chart")){
      mobileDay=null;
      trendPinned=false;
      latencyPinned=false;
      $("#calendar-tooltip").classList.add("hidden");
    }
  });
  let swipe=null;
  document.addEventListener("touchstart",event=>{
    if(!window.matchMedia("(max-width:760px)").matches || $("#app").classList.contains("hidden") ||
       event.touches.length!==1) {swipe=null;return;}
    const touch=event.touches[0], open=document.body.classList.contains("sidebar-open");
    if((!open && touch.clientX<=30) || (open && event.target.closest("#sidebar-backdrop")))
      swipe={x:touch.clientX,y:touch.clientY,open};
    else swipe=null;
  },{passive:true});
  document.addEventListener("touchend",event=>{
    if(!swipe || event.changedTouches.length!==1) return;
    const touch=event.changedTouches[0], dx=touch.clientX-swipe.x, dy=touch.clientY-swipe.y;
    if(Math.abs(dx)>60 && Math.abs(dx)>Math.abs(dy)*1.5){
      if(!swipe.open && dx>0) toggleSidebar();
      if(swipe.open && dx<0) closeSidebar();
    }
    swipe=null;
  },{passive:true});
  $("#account-menu").addEventListener("click",event=>{event.stopPropagation();toggleAccountPanel();});
  $("#account-panel").addEventListener("click",event=>event.stopPropagation());
  document.addEventListener("click",closeAccountPanel);
  $("#account-signout").addEventListener("click",signOut);
  document.addEventListener("keydown",event=>{
    if(event.key!=="Escape") return;
    closeAccountPanel();
    closeSidebar();
  });
  window.addEventListener("resize",()=>{
    if(window.innerWidth>760) closeSidebar();
    const narrow=window.matchMedia("(max-width:760px)").matches;
    if(narrow && !wasNarrow && stats){
      const scroller=$(".calendar-scroll");
      scroller.scrollLeft=scroller.scrollWidth;
    }
    wasNarrow=narrow;
  });
  document.addEventListener("visibilitychange",async()=>{
    if(document.visibilityState==="visible" && token){
      clearTimeout(refreshTimer);
      await pollFingerprint();
      refreshCycle();
    }
  });
  $("#collapse").addEventListener("click",()=>$("#sidebar").classList.toggle("collapsed"));
  $("#refresh").addEventListener("click",async()=>{
    await loadDashboard();
    await syncHash();
    refreshCycle();
  });
  $("#probe-refresh").addEventListener("click",()=>loadServers(true));
  $("#day-close").addEventListener("click",()=>$("#day-dialog").close());
  $("#version-link").addEventListener("click",openVersionChangelog);
  const closeChangelog=async()=>{
    $("#changelog-dialog").close();
    if(releaseInfo?.updated_to) {
      try { await api("/api/updates/acknowledge",{method:"POST",body:"{}"}); } catch (_) { /* Retry next visit. */ }
    }
  };
  $("#changelog-close").addEventListener("click",closeChangelog);
  $("#changelog-done").addEventListener("click",closeChangelog);
  $("#changelog-dialog").addEventListener("click",event=>{
    if(event.target===event.currentTarget) closeChangelog();
  });
  // The signed-out notice is deliberate: it closes only via its Ok button.
  const sessionLostDialog=$("#session-lost-dialog");
  sessionLostDialog.addEventListener("cancel",event=>event.preventDefault());
  $("#session-lost-ok").addEventListener("click",()=>sessionLostDialog.close());
  sessionLostDialog.addEventListener("close",()=>{sessionLostDialogOpen=false;});
  $("#update-now").addEventListener("click",installUpdate);
  $("#install-update").addEventListener("click",installUpdate);
  $("#check-updates-now").addEventListener("click",()=>checkForUpdates({manual:true}));
  $("#service-restart").addEventListener("click",()=>serviceControl("restart"));
  $("#service-shutdown").addEventListener("click",()=>serviceControl("shutdown"));
  document.querySelectorAll("[data-update-frequency]").forEach(button=>{
    button.addEventListener("click",()=>{
      setUpdateFrequency(button.dataset.updateFrequency);
      config.update_check=button.dataset.updateFrequency;
      scheduleUpdateCheck();
    });
  });
  $("#day-dialog").addEventListener("click",event=>{
    if(event.target===event.currentTarget) event.currentTarget.close();
  });
  window.setInterval(()=>{
    if(token && !$("#view-servers").classList.contains("hidden") && !checkingServers) loadServers();
  },60_000);
  $("#add-server").addEventListener("click",()=>serverField());
  $("#save-config").addEventListener("click",saveConfig);
  $("#logout").addEventListener("click",signOut);
  // Continue a stored per-tab session so a reload — or a server update or
  // restart — never forces a sign-in. Anything the server rejects (expired,
  // reset, unknown) is reported by expireSession(); network errors fall back
  // to the sign-in page.
  if (await restoreStoredSession()) {
    $("#auth").classList.add("hidden");
    $("#app").classList.remove("hidden");
    try {
      await loadDashboard();
      await startRefreshLoop();
      startDbAgeTimer();
    } catch (_) {
      if (token) {
        lockTab();
        $("#auth-error").textContent = "The dashboard is unreachable. Please try again.";
      }
    }
  }
  try {
    const status=await api("/api/status");
    text($("#app-version"),status.version);
    serverVersion=status.version;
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
