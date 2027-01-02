"use strict";
// The bearer token lives in this tab's JS heap; a copy is kept in this tab's
// sessionStorage so reloads and server restarts continue the same session.
// sessionStorage is per-tab, never sent to the server, and dies with the tab.
let token = null;
let setupMode = false;
let recoveryMode = false;
let stats = null;
let config = null;
let siteAccessState = null;
let pendingSiteAccess = null;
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
let changelogLatestTag = "";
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
let loadingStarted = 0;
function loadingStage(message, percent) {
  text($("#loading-message"), message);
  $("#loading-fill").style.width = `${percent}%`;
  $(".loading-track").setAttribute("aria-valuenow", String(percent));
}
function showLoading(message = "Loading interface…", percent = 12) {
  const screen = $("#loading-screen");
  screen.hidden = false;
  screen.classList.remove("loading-done");
  loadingStarted = performance.now();
  loadingStage(message, percent);
}
async function finishLoading({waitForPage = false, minimum = 550} = {}) {
  if (waitForPage && document.readyState !== "complete") {
    await new Promise(resolve => window.addEventListener("load", resolve, {once:true}));
  }
  await new Promise(resolve => setTimeout(resolve,
    Math.max(0, minimum - (performance.now() - loadingStarted)) + (waitForPage ? 300 : 200)));
  loadingStage("Interface ready", 100);
  await new Promise(resolve => setTimeout(resolve, 120));
  const screen = $("#loading-screen");
  screen.classList.add("loading-done");
  await new Promise(resolve => setTimeout(resolve, 300));
  screen.hidden = true;
}
const encoder = new TextEncoder();
const accents = {
  orange:"#fa8c52", lime:"#addd76", red:"#ed6868", blue:"#72aefa",
  purple:"#af92ff", cherry:"#ee79ab", "neon-lime":"#bcff4f", "neon-orange":"#ff9a3c"
};
const fmt = (n) => new Intl.NumberFormat().format(n || 0);
const compact = (n) => new Intl.NumberFormat("en", {notation:"compact", maximumFractionDigits:1}).format(n || 0);
const compactGrowing = (n) => Math.abs(Number(n)||0) >= 1_000_000_000
  ? new Intl.NumberFormat("en", {notation:"compact", minimumFractionDigits:5, maximumFractionDigits:5}).format(n || 0)
  : compact(n);
// "Tokens processed" supports two display scales, switched by clicking the stat:
// billions shows "12.35 Billion", millions shows only the "M" suffix.
let processedTokensUnit = "B";
let lastProcessedTokens = 0;
const processedTokensParts = (n) => {
  const value = Number(n) || 0;
  const fixed = new Intl.NumberFormat("en", {minimumFractionDigits:2, maximumFractionDigits:2}).format(processedTokensUnit === "B" ? value/1_000_000_000 : value/1_000_000);
  return {amount:fixed, unit: processedTokensUnit === "B" ? " Billion" : "M"};
};
const formatProcessedTokens = (n, unit=processedTokensUnit) => {
  const value = Number(n) || 0;
  const fixed = new Intl.NumberFormat("en", {minimumFractionDigits:2, maximumFractionDigits:2}).format(unit === "B" ? value/1_000_000_000 : value/1_000_000);
  return unit === "B" ? fixed + " Billion" : fixed + "M";
};
function paintProcessedTokens() {
  const node = $("#stat-input");
  if (!node) return;
  const parts = processedTokensParts(lastProcessedTokens);
  node.replaceChildren(parts.amount, make("span", "stat-unit", parts.unit));
  node.setAttribute("aria-label", `Tokens processed ${formatProcessedTokens(lastProcessedTokens)}. Activate to switch between billions and millions.`);
}
function toggleProcessedTokensUnit() {
  processedTokensUnit = processedTokensUnit === "B" ? "M" : "B";
  paintProcessedTokens();
}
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
  const message = inactivity
    ? "This session has been logged out for inactivity. Please sign in again to continue."
    : "This session has ended. Please sign in again to continue.";
  const dialog = $("#session-lost-dialog");
  if (!dialog || typeof dialog.showModal !== "function") {
    sessionLostDialogOpen = false;
    text($("#auth-error"), message);
    return;
  }
  sessionLostDialogOpen = true;
  const messageNode = $("#session-lost-message");
  if (messageNode) text(messageNode, message);
  if (!dialog.open) dialog.showModal();
}
function lockTab() {
  clearAgentInvitation();
  agentRecords=[];
  remoteExecutionAvailable=false;
  llmEditorEpoch++;
  llmFolderLocation=null;
  llmRuntimeState=null;
  llmRuntimeEpoch++;
  llmRuntimeLoadingFor="";
  agentResources.clear();
  agentModelSnapshots.clear();
  agentMessages.clear();
  agentBusy.clear();
  agentUiEpoch++;
  $("#agent-list")?.replaceChildren();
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
// A trusted-device credential is distinct from the per-tab bearer/session key.
// Keep it in IndexedDB, never in localStorage; the server enforces absolute expiry.
const TRUST_DB = "opencode-stats-trust";
async function trustStore(action, value) {
  if (!window.indexedDB) throw Error("This browser cannot save a trusted device.");
  const db = await new Promise((resolve, reject) => {
    const request = indexedDB.open(TRUST_DB, 1);
    request.onupgradeneeded = () => request.result.createObjectStore("credentials");
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  try {
    return await new Promise((resolve, reject) => {
      const transaction = db.transaction("credentials", action === "get" ? "readonly" : "readwrite");
      const store = transaction.objectStore("credentials");
      const request = action === "get" ? store.get("device") :
        action === "put" ? store.put(value, "device") : store.delete("device");
      let result;
      request.onsuccess = () => { result = request.result; };
      transaction.oncomplete = () => resolve(result);
      transaction.onerror = () => reject(transaction.error);
      transaction.onabort = () => reject(transaction.error);
    });
  } finally { db.close(); }
}
async function acceptSession(result, privateKey) {
  encPrivate = privateKey;
  token = result.token;
  const serverPoint = new Uint8Array(65);
  serverPoint[0] = 4;
  serverPoint.set(unbytes(result.enc_pub.x), 1);
  serverPoint.set(unbytes(result.enc_pub.y), 33);
  const derived = await sessionKeyFrom(serverPoint);
  sessionKey = derived.key;
  sessionKeyRaw = derived.raw;
  storeSession();
}
async function unlockDashboard() {
  $("#auth").classList.add("hidden");
  $("#app").classList.remove("hidden");
  await loadDashboard();
  await startRefreshLoop();
  startDbAgeTimer();
}
async function restoreTrustedDevice() {
  let trusted;
  try { trusted = await trustStore("get"); } catch (_) { return false; }
  if (typeof trusted !== "string") return false;
  try {
    const pair = await generateEcdhPair();
    const encKey = b64url(await crypto.subtle.exportKey("raw", pair.publicKey));
    const result = await api("/api/trust/login", {method:"POST",
      body:JSON.stringify({trusted_token:trusted, enc_key:encKey})});
    await acceptSession(result, pair.privateKey);
    await unlockDashboard();
    return true;
  } catch (error) {
    // Only drop the credential when the server explicitly rejects it (expired
    // or revoked); transient network errors keep it for the next page load.
    if (/trusted device expired/i.test(error.message || "")) {
      await trustStore("delete").catch(() => {});
    } else if (token) lockTab();
    return false;
  }
}
async function authenticate(event) {
  event.preventDefault();
  const submit = $("#auth-submit");
  submit.disabled = true;
  $("#auth-error").textContent = "";
  let loading = false;
  let authenticated = false;
  try {
    const username = $("#username").value.trim();
    const password = $("#password").value;
    if (password.length < 12) throw Error("Use at least 12 characters.");
    showLoading("Checking credentials…", 22);
    loading = true;
    const challenge = await api("/api/challenge", {method:"POST", body:"{}"});
    loadingStage("Establishing encrypted connection…", 48);
    const credentials = await makeCredentialProof(challenge, username, password);
    encPrivate = credentials.encPrivate;
    const body = credentials.body;
    if (challenge.setup) body.verifier = b64(credentials.verifier);
    if (challenge.recovery) body.recovery_code = $("#recovery-code").value.trim();
    if (!challenge.setup) body.trust_device = $("#trust-device").checked;
    const result = await api(challenge.setup ? "/api/setup" : "/api/login", {method:"POST", body:JSON.stringify(body)});
    await acceptSession(result, credentials.encPrivate);
    if (result.trusted_token) {
      try {
        const previous = await trustStore("get");
        if (previous && previous !== result.trusted_token)
          await api("/api/trust/revoke", {method:"POST", body:JSON.stringify({trusted_token:previous})});
        await trustStore("put", result.trusted_token);
      }
      catch (_) {
        await api("/api/trust/revoke", {method:"POST",
          body:JSON.stringify({trusted_token:result.trusted_token})}).catch(() => {});
        throw Error("This browser cannot save a trusted device. Untick the option to sign in normally.");
      }
    }
    $("#trust-device").checked = false;
    $("#password").value = "";
    $("#recovery-code").value = "";
    loadingStage("Loading workspace…", 76);
    await unlockDashboard();
    authenticated = true;
  } catch (error) {
    encPrivate = null; sessionKey = null; sessionKeyRaw = null;
    clearStoredSession();
    $("#auth-error").textContent = error.message === "Authentication failed." ? "Incorrect credentials. Please try again." : error.message;
  } finally {
    if (loading) await finishLoading({minimum:authenticated ? 550 : 0});
    submit.disabled = false;
  }
}
async function makeCredentialProof(challenge, username, password) {
  const hashInput = new Uint8Array([...bytes(challenge.username_salt), ...encoder.encode(username)]);
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", hashInput));
  const usernameHash = Array.from(digest, b => b.toString(16).padStart(2, "0")).join("");
  const baseKey = await crypto.subtle.importKey("raw", encoder.encode(password), "PBKDF2", false, ["deriveBits"]);
  const verifier = await crypto.subtle.deriveBits(
    {name:"PBKDF2", salt:bytes(challenge.password_salt), iterations:challenge.iterations, hash:"SHA-256"}, baseKey, 256
  );
  const pair = await crypto.subtle.generateKey({name:"ECDSA", namedCurve:"P-256"}, true, ["sign", "verify"]);
  const publicKey = b64(await crypto.subtle.exportKey("spki", pair.publicKey));
  const encPair = await generateEcdhPair();
  const encKey = b64(await crypto.subtle.exportKey("raw", encPair.publicKey));
  const message = encoder.encode(`${challenge.nonce}:${usernameHash}:${publicKey}:${encKey}`);
  const hmacKey = await crypto.subtle.importKey("raw", verifier, {name:"HMAC", hash:"SHA-256"}, false, ["sign"]);
  const proof = b64(await crypto.subtle.sign("HMAC", hmacKey, message));
  const signature = b64(await crypto.subtle.sign({name:"ECDSA", hash:"SHA-256"}, pair.privateKey, message));
  return {
    verifier,
    encPrivate:encPair.privateKey,
    body:{nonce:challenge.nonce,username_hash:usernameHash,public_key:publicKey,
      enc_key:encKey,proof,signature}
  };
}
async function submitPasswordChange(event) {
  event.preventDefault();
  const errorNode=$("#password-error"),button=$("#password-save");
  text(errorNode,"");
  const current=$("#password-current").value;
  const next=$("#password-new").value;
  if(next.length<12){text(errorNode,"Use at least 12 characters for the new password.");return;}
  if(next!==$("#password-confirm").value){text(errorNode,"The new passwords do not match.");return;}
  button.disabled=true;
  try{
    const username=$("#username").value.trim();
    const challenge=await api("/api/challenge",{method:"POST",body:"{}"});
    const proof=await makeCredentialProof(challenge,username,current);
    const salt=crypto.getRandomValues(new Uint8Array(16));
    const key=await crypto.subtle.importKey("raw",encoder.encode(next),"PBKDF2",false,["deriveBits"]);
    const verifier=await crypto.subtle.deriveBits(
      {name:"PBKDF2",salt,iterations:challenge.iterations,hash:"SHA-256"},key,256);
    await api("/api/password/change",{method:"POST",body:JSON.stringify({
      ...proof.body,new_password_salt:b64(salt),new_verifier:b64(verifier)
    })});
    $("#password-dialog").close();
    $("#password-form").reset();
    showToast("Password updated. Other signed-in tabs remain active.");
  }catch(error){text(errorNode,error.message||"Could not update password.");}
  finally{button.disabled=false;}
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
function trendMarkers(days) {
  if (days < 5) return [];
  return [1,2,3,4].map(section => Math.round((days-1)*section/5))
    .filter((index, position, markers) => index > 0 && index < days-1 && markers.indexOf(index)===position);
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
  const axisLabels=$("#trend-axis");
  axisLabels.querySelectorAll(".trend-tick").forEach(item=>item.remove());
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
  trendMarkers(dates.length).forEach(index=>{
    const xx=xAt(index);
    svg.append(svgElement("line",{x1:xx,x2:xx,y1:top,y2:bottom,
      stroke:"var(--line)","stroke-width":1,"stroke-dasharray":"3 5","vector-effect":"non-scaling-stroke"}));
    const tick=make("span","trend-tick",`${daysAgo-index}d ago`);
    tick.style.left=`calc(44px + (100% - 44px) * ${xx/720})`;
    axisLabels.append(tick);
  });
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
function tipRow(label, cls, value, unit="", overrideMessage="") {
  const row = make("span","tip-row");
  row.append(make("i","tip-dot " + cls), document.createTextNode(label));
  if (overrideMessage) {
    row.append(make("span","tip-val","",overrideMessage));
  } else {
    row.append(make("b","",fmt(value)+(unit?" "+unit:"")));
  }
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
  let trusted;
  try {
    trusted = await trustStore("get").catch(() => null);
    await api("/api/logout",{method:"POST",body:JSON.stringify({trusted_token:trusted})});
  } finally {
    await trustStore("delete").catch(() => {});
    lockTab();
  }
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
      ["PROMPT INPUT",compact(totalInput)],["OUTPUT",compact(totalOutput)]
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
  const books = (facts.input + facts.output) / 200000; // a 300-page book ≈ 200k tokens
  const lead = make("p", "calendar-facts-lead");
  lead.append(document.createTextNode(`In the ${span} you instructed it `));
  lead.append(make("b", "", fmt(facts.input)), document.createTextNode(" words!"));
  if (facts.output > 0) {
    lead.append(document.createTextNode(" It generated "));
    lead.append(make("b", "", fmt(facts.output)), document.createTextNode(" tokens responding back to you – Together, that's a total of "));
    if (books >= 0.05) {
      lead.append(document.createTextNode("about "));
      lead.append(make("b", "", (Math.round(books * 10) / 10).toFixed(1)));
      lead.append(document.createTextNode(" 300-page books worth of writing."));
    } else {
      lead.append(document.createTextNode("not quite one 300-page book worth of writing yet — keep going."));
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
  lastProcessedTokens = t.tokens_input + t.tokens_cache_read;
  paintProcessedTokens();
  text($("#stat-output"),compactGrowing(t.tokens_output));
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
    ["PROMPT INPUT",t.tokens_input],["CACHED CONTEXT",t.tokens_cache_read],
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
function changelogCardNotes(body) {
  let originalCompare = "";
  const notes = String(body || "").split(/\r?\n/).filter(line => {
    const match = line.trim().match(/^\*\*Full Changelog\*\*:\s*(https:\/\/github\.com\/WarBringerLT\/OpenCode-Stats\/compare\/v\d+\.\d+\.\d+\.\.\.v\d+\.\d+\.\d+)$/i);
    if (!match) return true;
    originalCompare = match[1];
    return false;
  }).join("\n").trim();
  return {notes, originalCompare};
}
function changelogCardCompare(tag, latestTag, originalCompare) {
  if (!/^v\d+\.\d+\.\d+$/.test(tag) || !/^v\d+\.\d+\.\d+$/.test(latestTag)) return "";
  return tag === latestTag ? originalCompare :
    `https://github.com/WarBringerLT/OpenCode-Stats/compare/${tag}...${latestTag}`;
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
  const {notes, originalCompare} = changelogCardNotes(release.body);
  if (notes) body.append(renderReleaseNotes(notes));
  else body.append(make("p", "release-description", "No release notes were published for this version."));
  const compareUrl = changelogCardCompare(release.tag, changelogLatestTag, originalCompare);
  if (compareUrl) {
    const link = make("a", "release-link", "View changes on GitHub");
    link.href = compareUrl;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    body.append(link);
  }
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
    if (!changelogLatestTag) changelogLatestTag = (data.releases || [])[0]?.tag || "";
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
  $("#update-check-status").textContent=config?.update_aggressive&&valid!=="never"?
    "Aggressive checks are set to every 3 minutes.":labels[valid];
}
function scheduleUpdateCheck() {
  clearTimeout(releaseCheckTimer);
  const frequency=config?.update_check||"12h";
  const hours=frequency==="12h"?12:frequency==="24h"?24:0;
  if(!token||!hours) return;
  const delay=config?.update_aggressive?3*60*1000:hours*60*60*1000;
  const waitForVisible=()=>{
    if(!token) return;
    if(document.visibilityState==="visible") checkForUpdates();
    else releaseCheckTimer=setTimeout(waitForVisible,60*1000);
  };
  releaseCheckTimer=setTimeout(waitForVisible,delay);
}
async function checkForUpdates({manual=false}={}) {
  if(!manual && config?.update_check==="never") {
    $("#update-check-status").textContent="Automatic update checks are off. Use Check Now to request one manually.";
    clearTimeout(releaseCheckTimer);
    return;
  }
  $("#update-check-status").textContent=manual?"Checking GitHub releases…":
    `Checking GitHub releases · ${config?.update_aggressive?"every 3 minutes":`every ${config?.update_check||"12h"}`}…`;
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
function setUpdateNowLabel(label,{spinner=false}={}) {
  $("#update-now-label").textContent=label;
  $("#update-now-spinner").classList.toggle("hidden",!spinner);
}
async function installUpdate() {
  if(!releaseInfo?.available||!releaseInfo.asset_url) {
    showToast(releaseInfo?.available?"This release does not have a downloadable ZIP yet.":"No downloadable update is available.");
    return;
  }
  const buttons=[$("#update-now"),$("#install-update")];
  buttons.forEach(button=>{button.disabled=true;});
  setUpdateNowLabel("Preparing update…");
  $("#install-update").textContent="Preparing update…";
  const progress=$("#update-progress");
  const downloadProgress=$("#update-download-progress");
  const progressBar=$("#update-progress-bar");
  const progressSize=$("#update-progress-size");
  progress.classList.remove("hidden");
  downloadProgress.classList.remove("hidden");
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
          setUpdateNowLabel("Installing update…",{spinner:true});
        }
      }
      if(requestError) throw requestError;
      try {
        const response=await fetch("/api/status",{cache:"no-store",credentials:"omit"});
        const status=await response.json();
        if(response.ok && status.version===releaseInfo.latest) {
          downloadProgress.classList.add("hidden");
          setUpdateNowLabel("✅ Updated! Restarting...");
          $("#update-check-status").textContent="✅ Updated! Restarting...";
          await new Promise(resolve=>setTimeout(resolve,900));
          location.reload();
          return;
        }
      } catch (_) { /* The dashboard is restarting. */ }
      if(requestAccepted && !$("#update-progress").classList.contains("hidden")) {
        downloadProgress.classList.add("hidden");
        setUpdateNowLabel("Installing update…",{spinner:true});
      }
      await new Promise(resolve=>setTimeout(resolve,350));
    }
    throw Error("The update did not come back online. Restart the dashboard manually.");
  } catch(error) {
    buttons.forEach(button=>{button.disabled=false;});
    setUpdateNowLabel("Update Now");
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
  const dot = $("#db-health"), age = $("#db-check-age"), next = $("#db-next-check");
  if (!dot || !age || !next) return; // a cached template may predate the indicator
  if (!dbLastCheckAt) {
    text(age, "Awaiting first .db check…");
    dot.className = "live-dot";
    age.className = "";
    next.classList.add("hidden");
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
  // Countdown to the next scheduled poll; the number uses the accent colour.
  const remaining = Math.max(0, interval - seconds);
  next.classList.remove("hidden");
  next.replaceChildren(
    "Next check in: ",
    make("span", "accent-text", String(remaining)),
    remaining === 1 ? " second" : " seconds"
  );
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
  $("#update-aggressive").checked=settings.update_aggressive===true;
  $("#autostart-enabled").checked=Boolean(settings.autostart);
  $("#autostart-enabled").disabled=settings.autostart_supported===false;
  text($("#autostart-status"),settings.autostart_supported===false
    ?"Windows scheduled auto-start is only available on Windows."
    :"A per-user Windows scheduled task checks every five minutes after sign-in.");
  const manager=settings.llm_manager||{max_active:1,mode:"native",idle_seconds:60};
  $("#llm-max-active").value=manager.max_active||1;
  $("#llm-manager-mode").value=manager.mode||"native";
  $("#llm-manager-idle-seconds").value=manager.idle_seconds||60;
  updateLlmManagerHelp();
  $("#server-fields").replaceChildren();
  settings.servers.forEach(s=>serverField(s.name,s.url));
}
function siteAccessAdvice(host) {
   return host==="127.0.0.1"
     ?"Safest: only this computer can open the site. Other devices cannot connect."
     :host==="0.0.0.0"
       ?"All interfaces: LAN and VPN devices may connect; port forwarding or a public route could also expose it remotely. Check your firewall."
       :"One interface: any device with a route to this IP may connect, including remote devices if this address is public. Check VPN, routing and firewall rules.";
}
async function loadSiteAccess(){
   try {
     const state=await api("/api/site-access");
     siteAccessState=state;
     const select=$("#site-access-host");
     select.replaceChildren(...state.addresses.map(item=>{
       const option=make("option","",item.label);option.value=item.host;return option;
     }));
     select.value=state.saved.host;
     $("#site-access-port").value=state.saved.port;
     text($("#site-access-advice"),siteAccessAdvice(select.value));
     text($("#site-access-current"),`Running: https://${state.active.host}:${state.active.port} · Saved: https://${state.saved.host}:${state.saved.port}`);
     text($("#site-access-status"),select.value
       ?state.overridden?"Environment overrides (OPENCODE_STATS_HOST/OPENCODE_STATS_PORT) control this server. Remove them and restart to edit Site access."
         :state.saved.host!==state.active.host||state.saved.port!==state.active.port
           ?"Saved changes are waiting for a restart.":""
       :"Saved address is no longer available on this computer. Choose a current interface.");
     select.disabled=state.overridden;
     $("#site-access-port").disabled=state.overridden;
     $("#site-access-save").disabled=state.overridden;
   }catch(error){text($("#site-access-status"),error.message);}
}
function reviewSiteAccess(){
   if(!siteAccessState) return;
   const host=$("#site-access-host").value;
   const port=Number($("#site-access-port").value);
   const status=$("#site-access-status");
   if(!host||!Number.isInteger(port)||port<1||port>65535){
     text(status,"Choose an available interface and a port between 1 and 65535.");
     return;
   }
   if(host===siteAccessState.saved.host&&port===siteAccessState.saved.port){
     text(status,"This address and port are already saved.");
     return;
   }
   pendingSiteAccess={host,port};
   text($("#site-access-summary"),`Change from ${siteAccessState.saved.host}:${siteAccessState.saved.port} to ${host}:${port}?`);
   $("#site-access-confirm").showModal();
}
async function confirmSiteAccess(){
   const selected=pendingSiteAccess;
   if(!selected) return;
   const button=$("#site-access-confirm-save");
   button.disabled=true;
   try{
     const result=await api("/api/site-access",{method:"PUT",body:JSON.stringify(selected)});
     $("#site-access-confirm").close();
     siteAccessState.saved=result.saved;
     text($("#site-access-current"),`Running: https://${siteAccessState.active.host}:${siteAccessState.active.port} · Saved: https://${selected.host}:${selected.port}`);
     if(result.restart_required){
       text($("#site-access-restart-summary"),`Saved ${selected.host}:${selected.port}. Restart now to use this address and port?`);
       text($("#site-access-status"),"Saved; the running address has not changed yet.");
       $("#site-access-restart").showModal();
     }else{
       text($("#site-access-status"),"Saved. The running address and port already match.");
     }
   }catch(error){
     $("#site-access-confirm").close();
     text($("#site-access-status"),error.message);
   }finally{button.disabled=false;pendingSiteAccess=null;}
}
async function restartAfterSiteAccess(){
   $("#site-access-restart").close();
   const status=$("#site-access-status");
   const saved=siteAccessState.saved;
   const hostname=saved.host==="0.0.0.0"?window.location.hostname:saved.host;
   const destination=`https://${hostname}:${saved.port}/`;
   const remoteToLoopback=saved.host==="127.0.0.1"&&!["localhost","127.0.0.1"].includes(window.location.hostname);
   text(status,`Restarting. ${remoteToLoopback
     ?`This device cannot access loopback on the server; open https://127.0.0.1:${saved.port}/ on the server itself.`
     :`After restart, open ${destination} if this page does not reconnect.`}`);
   try{
     await api("/api/service/restart",{method:"POST",body:"{}"});
     if(!remoteToLoopback) window.setTimeout(()=>{window.location.assign(destination);},4000);
   }catch(error){text(status,error.message);}
}
async function saveConfig() {
  const servers=[...$("#server-fields").children].map(row=>({
    name:row.children[0].value.trim(),url:row.children[1].value.trim()
  }));
  try {
    const selectedUpdateCheck=document.querySelector("[data-update-frequency][aria-pressed=true]")?.dataset.updateFrequency||"12h";
    await api("/api/config",{method:"PUT",body:JSON.stringify({
      database:$("#db-path").value.trim(),servers,
      refresh_interval:Number($("#refresh-interval").value),update_check:selectedUpdateCheck,
      update_aggressive:$("#update-aggressive").checked,
      autostart:$("#autostart-enabled").checked
    })});
    $("#settings-message").textContent="Configuration saved securely.";
    config.update_aggressive=$("#update-aggressive").checked;
    config.update_check=selectedUpdateCheck;
    scheduleUpdateCheck();
    await loadDashboard();
  } catch (error) { $("#settings-message").textContent=error.message; }
}
async function saveLlmManager() {
  const status=$("#llm-manager-status");
  const max=Number($("#llm-max-active").value);
  const idle=Number($("#llm-manager-idle-seconds").value);
  if(!Number.isInteger(max)||max<1||max>32){text(status,"Choose a maximum from 1–32.");return;}
  if(!Number.isInteger(idle)||idle<5||idle>3600){text(status,"Sleep delay must be 5–3600 seconds.");return;}
  const button=$("#save-llm-manager");button.disabled=true;text(status,"Saving…");
  try{
    const result=await api("/api/llm-manager",{method:"PUT",body:JSON.stringify({
      max_active:max,mode:$("#llm-manager-mode").value,idle_seconds:idle
    })});
    text(status,$("#llm-manager-mode").value==="native"
      ?"Saved. Native sleep starts all enabled servers; confirmed-idle excess awake servers are restarted with a short sleep delay. Busy or unverified models are not interrupted."
      :"Saved. The ready-model cap applies now; idle native-sleep settings apply when servers next start.");
    if(config) config.llm_manager=result.manager;
    await loadManagedServers();
  }catch(error){text(status,error.message);}
  finally{button.disabled=false;}
}
function updateLlmManagerHelp(){
  const native=$("#llm-manager-mode").value==="native";
  text($("#llm-max-active-label"),native?"MAX AWAKE MODELS":"READY MODELS");
  text($("#llm-max-active-help"),native
    ?"Native sleep starts every enabled server; confirmed-idle awake models above this limit are restarted with a short sleep delay. Busy or unverified models are not interrupted."
    :"Maximum simultaneously ready managed model processes; idle processes can be stopped before another starts.");
}
function healthState(sample) {
  return !sample ? "unknown" : sample.healthy ? "good" : sample.status === null ? "bad" : "warn";
}
function healthLabel(sample) {
  return !sample ? "Awaiting first check" : sample.healthy ? "Healthy" :
    sample.status === null ? "No response" : `HTTP ${sample.status}`;
}
function serverResponseValue(sample) {
  return !sample ? "—" : sample.status === null || sample._timed_out ?
    "Unavailable" : `${fmt(sample.latency_ms)} ms`;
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
function latencyTime(at) {
  const date=new Date(at);
  return `${String(date.getHours()).padStart(2,"0")}:${String(date.getMinutes()).padStart(2,"0")}`;
}
function latencyMobileTicks(start,end) {
  return end===start ? [] : [1,2,3,5,6,7].map(step=>({
    fraction:step/8,label:latencyTime(start+(end-start)*step/8)
  }));
}
function latencyFollowLatest(scroller,url) {
  return scroller.dataset.server!==url ||
    scroller.scrollLeft>=scroller.scrollWidth-scroller.clientWidth-12;
}
function latencyPlot(samples) {
  // A failed probe has no measured response time. Keep its red segment level
  // with the last actual response (or the first following one for leading failures).
  let last=samples.find(sample=>sample.status!==null && Number.isFinite(sample.latency_ms))?.latency_ms ?? 0;
  return samples.map(sample=>{
    if(sample.status!==null && Number.isFinite(sample.latency_ms)) last=sample.latency_ms;
    return {...sample,plot_ms:last};
  });
}
function latencyScale(samples) {
  const values=samples.filter(sample=>sample.status!==null && Number.isFinite(sample.latency_ms) &&
    sample.latency_ms>=0).map(sample=>sample.latency_ms).sort((a,b)=>a-b);
  if(!values.length) return {
    ticks:[0,10,100].map(value=>({value,label:`${value}ms`})),
    position:(ms)=>Math.log1p(Math.max(0,ms||0))/Math.log1p(100)
  };
  const average=values.reduce((sum,value)=>sum+value,0)/values.length;
  const low=values[Math.floor((values.length-1)*.1)];
  const high=values[Math.ceil((values.length-1)*.9)];
  const spread=Math.max(5,average*.12,average-low,high-average);
  return {
    ticks:[
      {value:Math.max(0,average-spread),label:`${Math.round(Math.max(0,average-spread))}ms`},
      {value:average,label:`${Math.round(average)}ms`,average:true},
      {value:average+spread,label:`${Math.round(average+spread)}ms`}
    ].filter((tick,index)=>index!==0 || tick.value!==average),
    // Center the measured average; softly compress distant outliers without
    // changing their actual value in the hover tooltip.
    position:(ms)=>{
      const deviation=Math.max(0,ms||0)-average;
      return .5+.5*deviation/(Math.abs(deviation)+spread);
    }
  };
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
  $(".latency-scroll-hint").hidden=!samples.length;
  const latest=server?.latest;
  const meta=$("#server-detail-meta"); meta.replaceChildren();
  const cards=[
    ["LAST RESPONSE",latest ? (latest._timed_out ? "Timed Out" : `${fmt(latest.latency_ms)} ms`) : "—"],
    ["UPTIME / 24H",samples.length ? `${Math.round(samples.filter(s=>s.healthy).length/samples.length*100)}%` : "—"],
    ["CHECKS",fmt(samples.length)],
    ["LAST CHECK",latest ? new Date(latest.at).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"}) : "—"]
  ];
  cards.forEach(([label,value])=>{
    const item=make("div","detail-metric");
    item.append(make("small","",label),make("strong","",value));meta.append(item);
  });
  const scroller=$(".latency-chart-wrap");
  const scrollLeft=scroller.scrollLeft;
  const followLatest=latencyFollowLatest(scroller,server?.url);
  const axis=$("#latency-time-axis");
  axis.querySelectorAll(".latency-mobile-tick").forEach(tick=>tick.remove());
  const mount=$("#latency-chart");mount.replaceChildren();
  if (!samples.length) {
    ["#latency-start","#latency-middle","#latency-end"].forEach(selector=>text($(selector),"—"));
    mount.append(make("div","latency-empty","No samples yet · ping the server to start its 24-hour history."));
    scroller.dataset.server=server?.url||"";
    return;
  }
  const width=720,height=220,left=3,right=717,top=12,bottom=20;
  const plotted=latencyPlot(samples);
  const scale=latencyScale(samples);
  const start=samples[0].at, end=samples[samples.length-1].at;
  const x=(at)=>latencyX(at,start,end,left,right);
  text($("#latency-start"),latencyTime(start));
  text($("#latency-middle"),end===start?"":latencyTime((start+end)/2));
  text($("#latency-end"),end===start?"":latencyTime(end));
  latencyMobileTicks(start,end).forEach(tick=>{
    const label=make("span","latency-mobile-tick",tick.label);
    label.style.left=`${tick.fraction*100}%`;
    axis.append(label);
  });
  const y=(ms)=>height-bottom-scale.position(ms)*(height-top-bottom);
  // The y-axis lives in HTML, not inside the stretched SVG: preserveAspectRatio="none"
  // would squeeze SVG text on narrow screens.
  const body=make("div","latency-chart-body");
  const yAxis=make("div","latency-y-axis");
  yAxis.setAttribute("aria-hidden","true");
  const svg=svgElement("svg",{viewBox:`0 0 ${width} ${height}`,preserveAspectRatio:"none",role:"img",
    "aria-label":`${server.name}: ${samples.length} health checks and latency in milliseconds in the last 24 hours; average centered, outliers compressed`});
  for(const tick of scale.ticks){
    const yy=y(tick.value);
    svg.append(svgElement("line",{x1:left,x2:right,y1:yy,y2:yy,stroke:"var(--line)","stroke-dasharray":"3 6"}));
    const label=make("span",tick.average?"latency-average":"",tick.label);
    label.style.top=(yy/height*100)+"%";
    yAxis.append(label);
  }
  for(const fraction of [0,.5,1]){
    const xx=left+(right-left)*fraction;
    svg.append(svgElement("line",{x1:xx,x2:xx,y1:top,y2:height-bottom,stroke:"var(--line)","stroke-dasharray":"2 8"}));
  }
  // One continuous colored line; per-sample bubbles were removed because dense
  // check intervals clustered them into an unreadable band.
  plotted.forEach((sample,index)=>{
    if(index===0) return;
    const before=plotted[index-1];
    const state=healthState(sample);
    svg.append(svgElement("line",{x1:x(before.at),y1:y(before.plot_ms),x2:x(sample.at),y2:y(sample.plot_ms),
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
    const sample=nearestSample(plotted,at);
    if(!sample) return;
    const xx=x(sample.at);
    guide.setAttribute("x1",xx);guide.setAttribute("x2",xx);guide.setAttribute("opacity",1);
    const state=healthState(sample);
    dot.setAttribute("cx",xx);
    dot.setAttribute("cy",y(sample.plot_ms));
    dot.setAttribute("fill",latencyColor(state));
    dot.setAttribute("opacity",1);
    showTip([
      make("strong","",new Date(sample.at).toLocaleString()),
      tipRow("Ping","tip-"+state,sample.latency_ms,"ms",
        sample.status===null ? (sample._timed_out ? "Timed Out (2s)" : "No response") :
          sample._timed_out ? "Timed Out (2s)" : undefined),
      make("small","",healthLabel(sample))
    ],event);
  };
  svg.addEventListener("pointermove",event=>{if(!latencyPinned && event.pointerType!=="touch") showLatency(event);});
  svg.addEventListener("click",event=>{latencyPinned=true;showLatency(event);});
  svg.addEventListener("pointerleave",()=>{if(!latencyPinned) hideLatencyTip();});
  svg.addEventListener("pointerdown",()=>{latencyPinned=false;});
  body.append(yAxis,svg);
  mount.append(body);
  scroller.dataset.server=server.url;
  scroller.scrollLeft=followLatest ? scroller.scrollWidth-scroller.clientWidth : scrollLeft;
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
    right.append(make("strong","",serverResponseValue(current)),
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
function llmTab(name, remember=true) {
  const valid=["managed","settings","monitoring"];
  if(!valid.includes(name)) name="managed";
  document.querySelectorAll("[data-llm-tab]").forEach(button=>{
    const selected=button.dataset.llmTab===name;
    button.setAttribute("aria-selected",String(selected));
    button.tabIndex=selected?0:-1;
  });
  valid.forEach(tab=>$("#llm-panel-"+tab).classList.toggle("hidden",tab!==name));
  if(remember) sessionStorage.setItem("stats.llm-tab",name);
  if(name==="managed") loadManagedServers();
  if(name==="monitoring") loadServers();
}
function configTab(name, remember=true) {
   const valid=["data","connectivity","access","appearance","maintenance"];
   if(!valid.includes(name)) name="data";
   document.querySelectorAll("[data-config-tab]").forEach(button=>{
     const active=button.dataset.configTab===name;
     button.setAttribute("aria-selected",String(active));
     button.tabIndex=active?0:-1;
   });
   valid.forEach(tab=>$("#config-panel-"+tab).classList.toggle("hidden",tab!==name));
   $("#config-general-actions").classList.toggle("hidden",name==="access");
   if(name==="access"&&token&&!siteAccessState) loadSiteAccess();
   if(remember) sessionStorage.setItem("stats.config-tab",name);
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

/* ---- Managed llama-server instances ---- */
const CTX_STOPS=[8192,16384,32768,65536,131072,262144,524288,1048576];
// Keys owned by dedicated form controls; the free-form argument editor rejects them.
const LLM_ADVANCED_FIELDS={
  "cors-origins":"llm-cors","load-mode":"llm-load-mode","lazy-mode":"llm-lazy-mode",
  "override-tensor":"llm-override-tensor","n-cpu-moe":"llm-n-cpu-moe",
  "flash-attn":"llm-flash-attn","cache-type-k":"llm-cache-k","cache-type-v":"llm-cache-v",
  "min-p":"llm-min-p","sleep-idle-seconds":"llm-sleep-idle"
};
const LLM_MANAGED_ARGS=new Set(["ctx-size","port","parallel","temp","top-k","top-p","reasoning-effort","reasoning-budget","n-gpu-layers","no-mmproj-offload","mmproj","metrics",...Object.keys(LLM_ADVANCED_FIELDS)]);
const LLM_ARG_NAME=/^[a-z][a-z0-9-]{0,63}$/;
const LLM_ENV_NAME=/^[A-Za-z_][A-Za-z0-9_]{0,63}$/;
const LLM_STATUS={
  running:{label:"Active, Idle",cls:"running"},
  processing:{label:"Processing",cls:"processing"},
  standby:{label:"Active, Sleeping",cls:"standby"},
  standby_pending:{label:"Going to sleep",cls:"standby_pending"},
  starting:{label:"Starting",cls:"starting"},
  stopped:{label:"Stopped",cls:"stopped"},
  suspended:{label:"Waiting for slot",cls:"suspended"},
  failed:{label:"Failed",cls:"failed"},
  disabled:{label:"Disabled",cls:"disabled"}
};
let managedServers=[];
const managedSpeedRates=new Map();
let llmMetricsRefreshing=false;
let editingServerId=null;
let suggestedLlmExecutable="";
let suggestedModelDirectory="";
let availableModels=[];
let selectedModelPath="";
let llamaOptionCatalog=[];
let llamaOptionExecutable="";
let llamaOptionTarget="";
let llmEditorEpoch=0;
let llmFolderEpoch=0;
let llmModelEpoch=0;
let llmOptionEpoch=0;
let llmFolderLocation=null;
let llmRuntimeEpoch=0;
let llmRuntimeLoadingFor="";
let llmRuntimeLoadingEpoch=-1;
let llmRuntimeState=null;
let llmManagerSettings={max_active:1,mode:"native",idle_seconds:60};
function editorTarget(){return $("#llm-execution-target").value;}
function editorCurrent(epoch,target){
  return $("#llm-server-dialog").open&&epoch===llmEditorEpoch&&editorTarget()===target;
}
function editorAgent(target){
  if(!remoteExecutionAvailable) return null;
  return agentRecords.find(agent=>agent.id===target&&agentCanOperate(agent));
}
function editorHostLabel(target=editorTarget()){
  if(target==="local") return "This Machine — dashboard host";
  const agent=agentRecords.find(item=>item.id===target);
  return agent?`${agent.name} (${agent.ip})`:"Saved agent — unavailable";
}
function editorUsesApprovedRuntime(target=editorTarget()){
  return target!=="local"&&agentRecords.some(item=>item.id===target&&item.platform==="linux");
}
function approvedRuntimePaths(policy){
  if(!Array.isArray(policy?.executables)||policy.executables.length>8) return [];
  return [...new Set(policy.executables.filter(path=>typeof path==="string"&&!remoteEditorPathProblem(path)))];
}
function renderLlmRuntime(policy){
  const paths=approvedRuntimePaths(policy),input=$("#llm-executable"),select=$("#llm-runtime-select");
  llmRuntimeState={target:editorTarget(),paths};
  if(!input.value&&paths.length===1) input.value=paths[0];
  select.replaceChildren(llmOption("Select an approved runtime…"));
  for(const path of paths) select.append(llmOption(path.replace(/\\/g,"/").split("/").pop()+" · "+path,path));
  if(input.value&&!paths.includes(input.value)){
    const unavailable=llmOption("Saved runtime is no longer approved",input.value);
    unavailable.disabled=true;
    select.append(unavailable);
  }
  select.value=input.value;
  const ready=paths.includes(input.value);
  select.hidden=paths.length===1&&ready;
  select.disabled=!paths.length;
  text($("#llm-runtime-status"),!paths.length
    ?"No approved runtime is available. Configure llama-server on this agent locally, then refresh."
    :ready?`Agent runtime ready · ${input.value.replace(/\\/g,"/").split("/").pop()} · ${editorHostLabel()}`
    :"Choose one of this agent's locally approved runtimes."+
      (input.value?" The saved executable has not been changed.":""));
  return ready;
}
async function prepareLlmHostRuntime(force=false){
  const target=editorTarget(),epoch=llmEditorEpoch,linux=editorUsesApprovedRuntime(target);
  text($("#llm-library-host"),`Storage: ${editorHostLabel(target)}. Paths are on that host, not this browser. No NAS is required.`);
  $("#llm-executable-field").hidden=linux;
  $("#llm-runtime-field").hidden=!linux;
  if(!linux){
    llmRuntimeEpoch++;
    llmRuntimeLoadingFor="";
    llmRuntimeState=null;
    return;
  }
  if(llmRuntimeLoadingFor===target&&llmRuntimeLoadingEpoch===epoch&&!force) return;
  if(llamaOptionTarget!==target){
    llamaOptionCatalog=[];
    llamaOptionExecutable="";
    $("#llm-option-list").replaceChildren();
  }
  const request=++llmRuntimeEpoch;
  const active=()=>editorCurrent(epoch,target)&&request===llmRuntimeEpoch;
  llmRuntimeState=null;
  $("#llm-runtime-select").hidden=true;
  text($("#llm-runtime-status"),"Loading this agent's approved LLM runtime…");
  llmRuntimeLoadingFor=target;
  llmRuntimeLoadingEpoch=epoch;
  $("#llm-runtime-refresh").disabled=true;
  try{
    const policy=!force&&agentResources.has(target)?agentResources.get(target)
      :await editorOperation(target,"describe",{},active);
    if(!active()||policy===null) return;
    agentResources.set(target,policy);
    if(renderLlmRuntime(policy)&&
       (llamaOptionTarget!==target||llamaOptionExecutable!==$("#llm-executable").value.trim()))
      discoverLlmOptions();
  }catch(error){
    if(active()) text($("#llm-runtime-status"),`${error.message} No local executable fallback was used.`);
  }finally{
    if(request===llmRuntimeEpoch){
      llmRuntimeLoadingFor="";
      $("#llm-runtime-refresh").disabled=false;
    }
  }
}
async function editorOperation(target,name,payload,active){
  if(!editorAgent(target)) throw Error("Agent is offline, unavailable, or not approved for operations.");
  return requestAgentOperation(target,name,payload,active);
}

function ctxStopLabel(value){
  if(value>=1048576) return "1024K";
  if(value>=1024) return (value/1024)+"K";
  return String(value);
}
function reasoningBudgetLabel(value){
  const budget=Number(value);
  if(value==null||value===""||!Number.isFinite(budget)) return "—";
  if(budget===-1) return "Unlimited";
  return `${Math.round(budget/1024)}K tokens`;
}
function managedStatus(server){
  if(typeof server==="object"&&server&&!managedIsLocal(server)){
    if(server.sync?.state==="pending") return {label:"Queued",cls:"starting"};
    if(server.sync?.state==="failed") return LLM_STATUS.failed;
    if(server.sync?.state==="unknown") return {label:"Outcome uncertain",cls:"failed"};
    if(server.enabled===false) return {label:"Desired: disabled",cls:"disabled"};
    return {label:"State unverified",cls:"stopped"};
  }
  const rawStatus=typeof server==="string"?server:server?.status;
  if(rawStatus==="disabled"||server?.enabled===false) return LLM_STATUS.disabled;
  const metrics=server?.metrics||{};
  if(Number(metrics.active_requests)>0) return LLM_STATUS.processing;
  if(server?.standby_pending) return LLM_STATUS.standby_pending;
  if(metrics.sleeping===true) return LLM_STATUS.standby;
  return LLM_STATUS[rawStatus]||{label:rawStatus||"unknown",cls:"stopped"};
}
function managedActivityNote(server){
  if(!managedIsLocal(server)){
    const state=server.sync?.state||"untracked";
    const delivery={pending:"Delivery pending; not yet applied.",applied:"Definition applied; process state is not live.",
      failed:"Delivery failed; definition may not be applied.",unknown:"Outcome uncertain; inspect the agent before another change.",
      untracked:"Delivery state unavailable; process state is not live."}[state]||"Delivery state unavailable.";
    const agent=agentRecords.find(item=>item.id===server.execution_target);
    return `${agentCanOperate(agent||{})?"Agent online":"Agent offline or unavailable"} · ${delivery}${server.sync?.error?` ${server.sync.error}`:""}`;
  }
  const metrics=server?.metrics||{};
  const active=Number(metrics.active_requests);
  if(Number.isFinite(active)&&active>0){
    return `Processing · ${active} active request slot${active===1?"":"s"}.`;
  }
  if(server?.standby_error){
    return server.standby_error;
  }
  if(server?.standby_pending){
    return "Standby requested · restarted with a short native sleep delay; waiting for sleep confirmation.";
  }
  if(metrics.sleeping===true){
    return "Standby · model memory released; the next request wakes this server.";
  }
  if(metrics.slots_available===true&&active===0){
    return "Idle · request slots are clear; native sleep will release model memory after the configured delay.";
  }
  if(server?.status==="running"){
    if((llmManagerSettings.mode||"native")==="native"){
      return "Native sleep is active · slot polling pauses at or below the awake limit so idle timers can expire.";
    }
    return "Request activity is not yet verified by this server build.";
  }
  return "";
}
function updateManagedSummary(){
  const activeCount=server=>{
    const raw=server.metrics?.active_requests??server.metrics?.values?.requests_processing;
    const count=Number(raw);
    return Number.isFinite(count)?count:null;
  };
  const processing=managedServers.filter(server=>(activeCount(server)??0)>0).length;
  const activityUnknown=managedServers.some(server=>
    ["running","starting"].includes(server.status)&&server.metrics?.sleeping!==true
    &&activeCount(server)===null
  );
  const awake=managedServers.filter(server=>
    ["running","starting"].includes(server.status)&&server.metrics?.sleeping!==true
  ).length;
  const target=Math.max(1,Number(llmManagerSettings.max_active)||1);
  const mode=llmManagerSettings.mode||"native";
  const unverified=managedServers.filter(server=>
    server.status==="running"&&server.metrics?.sleeping!==true&&server.metrics?.slots_available!==true
  ).length;
  const showUnverified=mode==="switch"||awake>target;
  let summary=mode==="native"
    ?`${processing} processing${activityUnknown?" observed":""} · ${awake} awake · ${managedServers.length} configured · target ${target}`
    :`${managedServers.filter(server=>server.status==="running").length} ready · ${managedServers.length} configured · cap ${target}`;
  if(mode==="native"&&awake>target) summary+=` · standby transition`;
  if(showUnverified&&unverified) summary+=` · ${unverified} unverified`;
  text($("#llm-managed-summary"),summary);
}
function updateManagedCardActivity(card,server){
  const badge=card.querySelector(".llm-status");
  if(badge){
    const display=managedStatus(server);
    card.dataset.state=display.cls;
    badge.className="llm-status "+display.cls;
    badge.title=server.status||"unknown";
    badge.replaceChildren(make("i",""),document.createTextNode(display.label));
  }
  let note=card.querySelector(".llm-state-note");
  const message=managedActivityNote(server);
  if(!message){
    note?.remove();
    return;
  }
  if(!note){
    note=make("small","llm-metrics-note llm-state-note");
    const before=card.querySelector(".llm-actions");
    card.insertBefore(note,before||null);
  }
  text(note,message);
}
async function loadManagedServers(){
  const mount=$("#managed-servers");
  if(!mount.childElementCount) mount.replaceChildren(make("p","llm-note","Loading managed servers…"));
  try{
    const result=await api("/api/llm-servers");
    managedServers=Array.isArray(result?.servers)?result.servers:[];
    if(result?.manager) llmManagerSettings=result.manager;
    suggestedLlmExecutable=result?.suggested_executable||"";
    suggestedModelDirectory=result?.model_directory||"";
    if($("#llm-server-dialog").open&&editorTarget()==="local"&&!$("#llm-model-directory").value){
      $("#llm-model-directory").value=suggestedModelDirectory;
      scanLocalModels();
    }
    renderManagedServers();
  }catch(error){
    mount.replaceChildren(make("p","llm-note llm-note-error",error.message));
  }
}
function renderManagedServers(){
  const mount=$("#managed-servers");
  mount.replaceChildren();
  text($("#llm-tab-count"),String(managedServers.length));
  updateManagedSummary();
  if(!managedServers.length){
    mount.append(make("p","llm-note","No managed servers yet. Create a server to configure its model and launch settings, or import a JSON array of definitions."));
    return;
  }
  managedServers.forEach(server=>mount.append(renderManagedCard(server)));
}
function parseManagedTiming(logs){
  const rates={};
  for(const line of Array.isArray(logs)?logs:[]){
    const raw=String(line);
    if(/\btask\s+\d+\s*\|\s*stop processing:/i.test(raw)){
      delete rates.pp_tps;
      delete rates.tg_tps;
      rates.finished=true;
      continue;
    }
    if(/\blaunch_slot_:/i.test(raw)) rates.finished=false;
    if(rates.finished===true) continue;
    const livePrompt=raw.match(/\bprompt processing,\s*n_tokens\s*=\s*(\d+).*?\bt\s*=\s*([\d.]+)\s*s\s*\/\s*([\d.]+)\s*tokens per second\b/i);
    const promptEval=raw.match(/\bprompt eval time\s*=\s*([\d.]+)\s*ms\s*\/\s*(\d+)\s*tokens.*?([\d.]+)\s*tokens per second\b/i);
    const generation=raw.match(/\btg\s*=\s*([\d.]+)\s*t\/s\b/i);
    if(livePrompt){rates.pp_tps=Number(livePrompt[3]);rates.finished=false;}
    else if(promptEval){rates.pp_tps=Number(promptEval[3]);rates.finished=false;}
    if(generation){rates.tg_tps=Number(generation[1]);rates.finished=false;}
  }
  return rates;
}
function updateManagedTiming(server,logs){
  const values={...(server.metrics?.values||{})};
  delete values.pp_tps;
  delete values.tg_tps;
  const parsed=parseManagedTiming(logs);
  if(parsed.finished===true){
    managedSpeedRates.delete(`${server.id}:Prompt processing`);
    managedSpeedRates.delete(`${server.id}:Generation`);
    server.timing_finished=true;
  }else if(parsed.finished===false){
    server.timing_finished=false;
  }
  const prompt=server.timing_finished?null:latestLlmSpeed(server.id,"Prompt processing",parsed.pp_tps);
  const generation=server.timing_finished?null:latestLlmSpeed(server.id,"Generation",parsed.tg_tps);
  if(prompt!==null) values.pp_tps=prompt;
  if(generation!==null) values.tg_tps=generation;
  server.metrics={...(server.metrics||{}),values};
  return server;
}
function renderManagedCard(server){
  const card=make("article","llm-card");
  card.dataset.serverId=server.id;
  const status=managedStatus(server);
  card.dataset.state=status.cls;
  const top=make("div","llm-card-top");
  top.append(make("strong","llm-card-name",server.name||"Unnamed server"));
  const badge=make("span","llm-status "+status.cls);
  badge.append(make("i",""),document.createTextNode(status.label));
  badge.title=server.status||"unknown";
  top.append(badge);
  card.append(top);
  const meta=make("dl","llm-meta");
  const modelName=String(server.model_path??"").replace(/[\\/]+$/,"").split(/[\\/]/).pop();
  const args=server.args||{};
  const lazyMode=String(args["lazy-mode"]??"").toLowerCase();
  const lazyLabel=["1","true","on","yes"].includes(lazyMode)?"On":["0","false","off","no"].includes(lazyMode)?"Off":args["lazy-mode"]??"—";
  const rows=[
    ["Model",modelName],
    ["Endpoint",`http://${server.host||"—"}:${server.args?.port??"?"}`],
    ["Reasoning",args["reasoning-effort"]??"—"],
    ["Parallel slots",args.parallel??"—"],
    ["Lazy tensors",lazyLabel],
    ["Sleep idle",args["sleep-idle-seconds"]!=null?`${args["sleep-idle-seconds"]} sec`:"—"]
  ];
  rows.forEach(([label,value])=>meta.append(make("dt","",label),make("dd","",value??"—")));
  const contextValue=make("dd");
  contextValue.append(document.createTextNode(`${ctxStopLabel(Number(args["ctx-size"])||0)} ctx · `));
  contextValue.append(make("span","llm-meta-reasoning",`REASONING ${reasoningBudgetLabel(args["reasoning-budget"])}`));
  meta.append(make("dt","","Context"),contextValue);
  card.append(meta);
  card.append(make("small","llm-hosted-on",managedHostedOn(server)));
  if(server.metrics?.enabled||["running","starting"].includes(server.status)){
    const metrics=server.metrics||{};
    const values=metrics.values||{};
    const speed=make("div","llm-speed");
    speed.hidden=server.timing_finished||(status.cls!=="processing"&&!managedHasTiming(metrics));
    const prompt=make("span","");
    const generation=make("span","");
    prompt.dataset.metric="pp";
    generation.dataset.metric="tg";
    setLlmSpeed(prompt,"Prompt processing",values.pp_tps,metrics,server.id);
    setLlmSpeed(generation,"Generation",values.tg_tps,metrics,server.id);
    speed.append(prompt,generation);
    const sampled=Number(metrics.sampled_at);
    speed.title=sampled
      ?`Latest llama-server timing · ${new Date(sampled).toLocaleTimeString()}`
      :"Rates come from live llama-server timing lines; endpoint averages update after requests.";
    card.append(speed);
  }
  const activityNote=managedActivityNote(server);
  if(activityNote) card.append(make("small","llm-metrics-note llm-state-note",activityNote));
  if(server.pid) card.append(make("small","llm-pid",`Process ID ${server.pid}`));
  if(server.error) card.append(make("p","llm-error",server.error));
  const enabled=server.enabled!==false;
  const remote=!managedIsLocal(server);
  const actions=make("div","llm-actions");
  const controls=make("div","llm-actions-row");
  const details=make("div","llm-actions-row");
  const addButton=(row,label,action,cls,disabled)=>{
    const button=make("button","llm-btn"+(cls?" "+cls:""),label);
    button.type="button";
    button.disabled=Boolean(disabled);
    button.addEventListener("click",()=>managedAction(server,action,button));
    row.append(button);
  };
  const eligible=!remote||Boolean(editorAgent(server.execution_target));
  addButton(controls,"▶ Start","start","llm-btn-accent",!eligible||(remote?enabled&&server.desired_running!==false:!enabled||!["stopped","failed","suspended"].includes(server.status)));
  addButton(controls,"■ Stop","stop","",!eligible||(remote?!server.desired_running:!["running","starting"].includes(server.status)));
  addButton(controls,"↻ Restart","restart","",!eligible||!enabled||(remote?server.desired_running===false:!["running","starting","failed"].includes(server.status)));
  addButton(controls,enabled?"Disable":"Enable",enabled?"disable":"enable","",!eligible);
  addButton(details,"Edit","edit","",false);
  addButton(details,"Open Console","console","",false);
  addButton(details,"Delete","delete","llm-btn-danger",!eligible);
  actions.append(controls,details);
  card.append(actions);
  const monitoring=make("div","llm-card-monitor");
  const link=make("button","llm-monitor-link","View Uptime & Response (ms)");
  link.type="button";
  link.disabled=remote;
  link.addEventListener("click",()=>{
    selectedServer=`http://127.0.0.1:${server.args?.port}`;
    llmTab("monitoring");
  });
  monitoring.append(link);
  card.append(monitoring);
  return card;
}
function managedIsLocal(server){
  return !Object.hasOwn(server,"execution_target")||server.execution_target==="local";
}
function managedHostedOn(server){
  return `Hosted on: ${managedIsLocal(server)?"This Machine":server.hosted_on||"Unavailable agent"}`;
}
function latestLlmSpeed(serverId,label,value){
  const key=`${serverId}:${label}`;
  const rate=Number(value);
  if(Number.isFinite(rate)&&rate>0) managedSpeedRates.set(key,rate);
  return managedSpeedRates.get(key)??null;
}
function setLlmSpeed(element,label,value,metrics={},serverId=""){
  const rate=Number(value);
  const active=Number(metrics.active_requests??metrics.values?.requests_processing);
  const waiting=Number.isFinite(active)&&active>0&&
    (value==null||(Number.isFinite(rate)&&rate===0));
  const latest=latestLlmSpeed(serverId,label,value);
  let heading=element.querySelector(".llm-speed-label");
  let figure=element.querySelector(".llm-speed-value");
  if(!heading||!figure){
    heading=make("span","llm-speed-label",label);
    figure=make("strong","llm-speed-value");
    element.replaceChildren(heading,figure);
  }
  figure.classList.toggle("llm-speed-waiting",latest===null&&waiting);
  if(latest!==null){
    figure.replaceChildren(document.createTextNode(latest.toFixed(1)),make("small","llm-speed-unit"," tok/s"));
  }else if(waiting){
    text(figure,"Waiting for timing");
  }else{
    text(figure,"—");
  }
}
function managedHasTiming(metrics={}){
  const values=metrics.values||{};
  return ["pp_tps","tg_tps"].some(key=>{
    const rate=Number(values[key]);
    return Number.isFinite(rate)&&rate>0;
  });
}
function llmSpeedText(label,value,metrics={}){
  const rate=Number(value);
  const active=Number(metrics.active_requests??metrics.values?.requests_processing);
  if(Number.isFinite(active)&&active>0&&Number.isFinite(rate)&&rate===0){
    return `${label} · waiting for timing`;
  }
  return `${label} ${Number.isFinite(rate)?rate.toFixed(1):"—"} tok/s`;
}
async function loadLlmMetrics(){
  if(llmMetricsRefreshing||!hasManagedOutputTargets()) return;
  llmMetricsRefreshing=true;
  try{
    const result=await api("/api/llm-servers/live-output");
    (result.servers||[]).forEach(server=>{
      const managed=managedServers.find(item=>item.id===server.id);
      if(managed){
        managed.status=server.status;
        managed.metrics={...(managed.metrics||{}),...(server.metrics||{})};
        managed.standby_pending=server.standby_pending;
        managed.standby_error=server.standby_error||"";
      }
      updateManagedTiming(managed||server,server.logs);
      if(managed){
        server.metrics=managed.metrics;
      }
      const card=document.querySelector(`.llm-card[data-server-id="${CSS.escape(server.id)}"]`);
      const values=(managed||server).metrics?.values||{};
      if(!card) return;
      updateManagedCardActivity(card,server);
      const prompt=card.querySelector('[data-metric="pp"]');
      const generation=card.querySelector('[data-metric="tg"]');
      const speed=card.querySelector(".llm-speed");
      const processing=managedStatus(server).cls==="processing";
      if(speed) speed.hidden=(managed||server).timing_finished||
        (!processing&&!managedHasTiming((managed||server).metrics));
      if(prompt) setLlmSpeed(prompt,"Prompt processing",values.pp_tps,(managed||server).metrics,server.id);
      if(generation) setLlmSpeed(generation,"Generation",values.tg_tps,(managed||server).metrics,server.id);
      if(speed&&server.metrics?.sampled_at) speed.title=`Latest server metrics · ${new Date(server.metrics.sampled_at).toLocaleTimeString()}`;
    });
    updateManagedSummary();
  }catch(_){/* A temporarily stopped server has no live metrics. */}
  finally{llmMetricsRefreshing=false;}
}
function hasManagedOutputTargets(){
  return managedServers.some(server=>server.enabled===true&&server.desired_running===true&&
    ["running","starting"].includes(server.status));
}
async function managedAction(server,action,button){
  if(action==="edit"){openLlmServerDialog(server);return;}
  if(action==="console"){
    const url=`/llm-console?server=${encodeURIComponent(server.id)}`;
    const popup=window.open("about:blank","_blank","popup,width=1120,height=780,resizable=yes,scrollbars=yes");
    if(!popup) showToast("The console window was blocked. Allow popups for this site and try again.","error");
    else{
      popup.location.href=url;
      popup.focus();
    }
    return;
  }
  if(action==="delete"&&!window.confirm(`Delete "${server.name}"? Its ${managedIsLocal(server)?"process will be stopped and its":"agent-hosted"} definition will be removed. Model files are never deleted.`)) return;
  const card=button.closest(".llm-card");
  card.querySelectorAll(".llm-actions button").forEach(item=>{item.disabled=true;});
  let message;
  try{
    const id=encodeURIComponent(server.id);
    if(!managedIsLocal(server)&&!editorAgent(server.execution_target))
      throw Error("Agent is offline or unavailable. No action was queued.");
    if(action==="delete"){
      await api(`/api/llm-servers/${id}`,{method:"DELETE"});
      message=managedIsLocal(server)?`Deleted "${server.name}".`:`Removed "${server.name}" locally; agent reconciliation queued. Check delivery state.`;
    }else if(!managedIsLocal(server)&&action==="restart"){
      const requestToken=token;
      await requestAgentOperation(server.execution_target,"restart",{server_id:server.id},
        ()=>Boolean(token)&&token===requestToken);
      message=`Restart acknowledged for "${server.name}". Inspect agent state before another action.`;
    }else if(!managedIsLocal(server)){
      const {id:_id,status:_status,pid:_pid,logs:_logs,error:_error,metrics:_metrics,
        sync:_sync,hosted_on:_hosted,...definition}=server;
      const desired={...definition,enabled:action==="disable"?false:true,
        desired_running:action==="disable"||action==="stop"?false:true};
      await api(`/api/llm-servers/${id}`,{method:"PUT",body:JSON.stringify(desired)});
      message=`"${server.name}": desired state saved for agent reconciliation. Queued is not applied.`;
    }else{
      await api(`/api/llm-servers/${id}/${action}`,{method:"POST",body:"{}"});
      message=`"${server.name}": ${action} requested.`;
    }
  }catch(error){
    showToast(error.message,"error");
    await loadManagedServers();
    return;
  }
  showToast(message);
  await loadManagedServers();
}

function openKillAllLlamaDialog(){
  const dialog=$("#llm-kill-all-dialog");
  if(!dialog) return;
  const acknowledgement=$("#llm-kill-ack");
  const confirmButton=$("#llm-kill-confirm");
  acknowledgement.checked=false;
  confirmButton.disabled=true;
  text($("#llm-kill-feedback"),"");
  dialog.showModal();
}

async function confirmKillAllLlamaServers(){
  const acknowledgement=$("#llm-kill-ack");
  const confirmButton=$("#llm-kill-confirm");
  if(!acknowledgement.checked||confirmButton.disabled) return;
  confirmButton.disabled=true;
  confirmButton.textContent="Stopping servers…";
  text($("#llm-kill-feedback"),"");
  try{
    const result=await api("/api/llm-servers/kill-all",{
      method:"POST",body:JSON.stringify({confirm:true})
    });
    $("#llm-kill-all-dialog").close();
    showToast(`All llama-server.exe processes stopped. ${result.managed_servers_disabled} managed definitions disabled; use Enable to intentionally resume one.`);
    await loadManagedServers();
  }catch(error){
    text($("#llm-kill-feedback"),error.message||"Could not complete the kill request.");
    confirmButton.disabled=!acknowledgement.checked;
  }finally{
    confirmButton.textContent="Kill all processes";
  }
}

/* ---- Create/edit dialog ---- */
function setLlmModelSource(){
  const remote=editorTarget()!=="local";
  $("#llm-model-source").disabled=false;
  $("#llm-add-env").disabled=remote;
  $("#llm-env-vars").hidden=remote;
  const local=$("#llm-model-source").value==="local";
  $("#llm-local-choice").classList.toggle("hidden",!local);
  $("#llm-projector-choice").classList.toggle("hidden",!local);
  $("#llm-download-choice").classList.toggle("hidden",local);
  $("#llm-model").placeholder=local?"Select a GGUF above or enter its absolute path":"org/repo:quant (downloads only when allowed)";
  if(local) scanLocalModels();
}
function llmOption(label,value=""){
  const option=document.createElement("option");
  option.value=value;
  option.textContent=label;
  return option;
}
function populateProjectors(model){
  const select=$("#llm-mmproj"),previous=select.value;
  select.replaceChildren(llmOption("None"));
  (model?.projectors||[]).forEach(projector=>{
    const option=document.createElement("option");
    option.value=projector.path;
    option.textContent=projector.label;
    select.append(option);
  });
  const saved=select.dataset.savedPath;
  if(saved&&![...select.options].some(item=>item.value===saved)) select.append(llmOption(saved,saved));
  if(saved||previous&&[...select.options].some(item=>item.value===previous)) select.value=saved||previous;
  delete select.dataset.savedPath;
}
async function scanLocalModels(){
  if($("#llm-model-source").value!=="local") return;
  const status=$("#llm-model-status"),directory=$("#llm-model-directory").value.trim();
  const epoch=llmEditorEpoch,request=++llmModelEpoch,target=editorTarget();
  const active=()=>editorCurrent(epoch,target)&&request===llmModelEpoch&&
    $("#llm-model-source").value==="local"&&directory===$("#llm-model-directory").value.trim();
  status.classList.remove("llm-model-warning");
  text(status,"Checking local GGUF files…");
  availableModels=[];
  $("#llm-model-select").replaceChildren(llmOption("Checking local GGUF files…"));
  try{
    const result=target==="local"
      ?await api(`/api/llm-models?directory=${encodeURIComponent(directory)}`)
      :await editorOperation(target,"list_models",directory?{directory}:{},active);
    if(!active()||result===null) return;
    availableModels=result.models||[];
    const select=$("#llm-model-select");
    select.replaceChildren(llmOption("Choose a downloaded GGUF…"));
    availableModels.forEach(model=>{
      const option=document.createElement("option");
      option.value=model.path;
      option.textContent=model.label;
      select.append(option);
    });
    const current=$("#llm-model").value.trim();
    if(availableModels.some(item=>item.path===current)) select.value=current;
    const model=availableModels.find(item=>item.path===select.value);
    populateProjectors(model);
    text(status,result.missing?(target==="local"?"This folder does not exist yet. Switch to Hugging Face and opt in if you want to download here.":"This folder is unavailable on the selected agent."):
      `${availableModels.length} local model${availableModels.length===1?"":"s"} found${result.incomplete?` · ${result.incomplete} incomplete split model(s) hidden`:""}${result.truncated?" · scan limit reached":""}.`);
    status.classList.toggle("llm-model-warning",Boolean(result.missing||result.incomplete||result.truncated));
  }catch(error){
    if(!active()) return;
    availableModels=[];
    $("#llm-model-select").replaceChildren(llmOption("No models available"));
    populateProjectors(null);
    text(status,error.message);
    status.classList.add("llm-model-warning");
  }
}
function validatedFolderListing(result){
  if(!result||typeof result.path!=="string"||typeof result.parent!=="string"||
     result.path.length>2048||result.parent.length>2048||!Array.isArray(result.folders)||
     result.folders.length>200||result.folders.some(folder=>!folder||
       typeof folder.name!=="string"||folder.name.length>256||
       typeof folder.path!=="string"||!folder.path||folder.path.length>2048))
    throw Error("The selected host returned an invalid folder listing.");
  return {path:result.path,parent:result.parent,folders:result.folders,truncated:result.truncated===true};
}
function folderParentLocation(listing,target){
  return listing.parent||(target!=="local"&&listing.path?"":null);
}
function folderLocationCurrent(){
  return llmFolderLocation&&editorCurrent(llmFolderLocation.epoch,llmFolderLocation.target)&&
    llmFolderLocation.request===llmFolderEpoch&&$("#llm-folder-dialog").open;
}
function renderLlmFolders(){
  if(!folderLocationCurrent()) return;
  const {listing,target}=llmFolderLocation,list=$("#llm-folder-list");
  const filter=$("#llm-folder-filter").value.trim().toLocaleLowerCase();
  const folders=listing.folders.filter(folder=>folder.name.toLocaleLowerCase().includes(filter));
  list.replaceChildren();
  const parent=folderParentLocation(listing,target);
  const up=make("button","llm-folder-up","↑  Go up a folder");
  up.type="button";
  up.disabled=parent===null;
  up.title=parent===null?"Already at the top of browsable storage":"Open the parent folder";
  up.addEventListener("click",()=>parent!==null?loadLlmFolder(parent):null);
  list.append(up);
  for(const folder of folders){
    const button=make("button","llm-folder-row");
    button.type="button";
    button.append(make("span","llm-folder-icon","▰"),make("span","llm-folder-name",folder.name),
      make("span","llm-folder-arrow","›"));
    button.title=folder.path;
    button.addEventListener("click",()=>loadLlmFolder(folder.path));
    list.append(button);
  }
  if(!folders.length) list.append(make("p","llm-folder-empty",filter?"No folders match this filter.":
    !listing.path?"No approved model roots are available.":"No subfolders here. You can use this folder."));
  text($("#llm-folder-status"),`${folders.length}${filter?` of ${listing.folders.length}`:""} ${target!=="local"&&!listing.path?"approved model roots":"subfolders"}${listing.truncated?" · listing limit reached":""}. ${target==="local"?"Folders are on the dashboard host.":"Only this agent's approved storage is visible; its own disk works without a NAS."}`);
}
function invalidateLlmFolderSelection(){
  $("#llm-folder-use").disabled=!folderLocationCurrent()||
    !llmFolderLocation.listing.path||$("#llm-folder-path").value.trim()!==llmFolderLocation.listing.path;
}
async function loadLlmFolder(path){
  const status=$("#llm-folder-status"),list=$("#llm-folder-list");
  const epoch=llmEditorEpoch,request=++llmFolderEpoch,target=editorTarget();
  const active=()=>editorCurrent(epoch,target)&&request===llmFolderEpoch&&$("#llm-folder-dialog").open;
  llmFolderLocation=null;
  $("#llm-folder-use").disabled=true;
  $("#llm-folder-filter").value="";
  $("#llm-folder-filter").disabled=true;
  $("#llm-folder-path").value=path||"";
  $("#llm-folder-roots").hidden=target==="local";
  text($("#llm-folder-host"),`Browsing: ${editorHostLabel(target)}. No files are uploaded or copied.`);
  list.setAttribute("aria-busy","true");
  list.replaceChildren(make("p","llm-folder-empty","Loading host folders…"));
  status.classList.remove("llm-model-warning");
  text(status,"Loading folders…");
  try{
    const result=target==="local"
      ?await api(`/api/llm-folders${path?`?path=${encodeURIComponent(path)}`:""}`)
      :await editorOperation(target,"list_folders",path?{path}:{},active);
    if(!active()||result===null) return null;
    const listing=validatedFolderListing(result);
    $("#llm-folder-path").value=listing.path;
    llmFolderLocation={listing,target,epoch,request};
    $("#llm-folder-filter").disabled=false;
    renderLlmFolders();
    invalidateLlmFolderSelection();
    return true;
  }catch(error){
    if(!active()) return null;
    list.replaceChildren(make("p","llm-folder-empty","Folder unavailable. Open a valid path or refresh to try again."));
    text(status,error.message);
    status.classList.add("llm-model-warning");
    return false;
  }finally{
    if(active()) list.setAttribute("aria-busy","false");
  }
}
async function openLlmFolderBrowser(){
  $("#llm-folder-dialog").showModal();
  const path=$("#llm-model-directory").value.trim(),epoch=llmEditorEpoch,target=editorTarget();
  const result=await loadLlmFolder(path);
  if(result===false&&path&&editorCurrent(epoch,target)&&$("#llm-folder-dialog").open) await loadLlmFolder("");
}
function chooseLlmFolder(){
  if(!folderLocationCurrent()) return;
  const path=llmFolderLocation.listing.path;
  if(!path||$("#llm-folder-path").value.trim()!==path) return;
  if($("#llm-model-directory").value.trim()!==path){
    $("#llm-model").value="";
    $("#llm-mmproj").replaceChildren(llmOption("None"));
    delete $("#llm-mmproj").dataset.savedPath;
    availableModels=[];
  }
  $("#llm-model-directory").value=path;
  selectedModelPath="";
  $("#llm-folder-dialog").close();
  scanLocalModels();
}
function setLlmAdvanced(open){
  $("#llm-advanced").classList.toggle("hidden",!open);
  const toggle=$("#llm-advanced-toggle");
  toggle.setAttribute("aria-expanded",String(open));
  toggle.textContent=open?"▾  Hide advanced settings":"▸  Show advanced settings";
}
function updateLlmCtxLabel(){
  const exactInput=$("#llm-ctx-exact");
  const sliderIndex=Number($("#llm-ctx-slider")?.value);
  const fallback=Number.isInteger(sliderIndex)?CTX_STOPS[sliderIndex]:CTX_STOPS[3];
  const exact=Number(exactInput?.value??fallback);
  text($("#llm-ctx-value"),Number.isInteger(exact)&&exact>=0?ctxStopLabel(exact):"—");
}
function syncLlmCtxFromSlider(){
  const value=CTX_STOPS[Number($("#llm-ctx-slider").value)];
  const exactInput=$("#llm-ctx-exact");
  if(exactInput) exactInput.value=String(value);
  updateLlmCtxLabel();
}
function syncLlmCtxFromExact(){
  const exactInput=$("#llm-ctx-exact");
  if(!exactInput) return updateLlmCtxLabel();
  const exact=Number(exactInput.value);
  if(!Number.isInteger(exact)||exact<0) return updateLlmCtxLabel();
  let closest=0;
  CTX_STOPS.forEach((value,index)=>{
    if(Math.abs(value-exact)<Math.abs(CTX_STOPS[closest]-exact)) closest=index;
  });
  $("#llm-ctx-slider").value=String(closest);
  updateLlmCtxLabel();
}
function updateLlmBudget(fromSlider=false){
  const input=$("#llm-budget"),slider=$("#llm-budget-slider");
  if(fromSlider) input.value=slider.value;
  const budget=Number(input.value);
  if(Number.isInteger(budget)&&budget>=-1){
    slider.max=String(Math.max(131072,Math.ceil(Math.max(0,budget)/1024)*1024));
    slider.value=String(Math.max(0,budget));
    text($("#llm-budget-value"),budget===-1?"Unlimited":ctxStopLabel(budget));
  }else text($("#llm-budget-value"),"—");
}
function addLlmPairRow(container,key="",value="",kind="arg",metadata=null){
  const row=make("div","llm-pair-row");
  row.dataset.kind=kind;
  const keyInput=make("input");
  keyInput.type="text";keyInput.value=key;keyInput.spellcheck=false;keyInput.autocomplete="off";keyInput.maxLength=64;
  keyInput.placeholder=kind==="arg"?"argument name, e.g. n-cpu-moe":"variable name, e.g. LLAMA_CACHE";
  const valueInput=metadata?.choices?.length?make("select"):make("input");
  if(valueInput.tagName==="SELECT"){
    valueInput.append(llmOption("Choose a value…"));
    metadata.choices.forEach(choice=>valueInput.append(llmOption(choice,choice)));
    if(value&&!metadata.choices.includes(String(value)))
      valueInput.append(llmOption(String(value),String(value)));
  }else{
    valueInput.type=metadata?.risk==="sensitive"?"password":"text";
    valueInput.value=Array.isArray(value)?JSON.stringify(value):value;
    valueInput.spellcheck=false;valueInput.autocomplete="off";valueInput.maxLength=2048;
  }
  if(valueInput.tagName==="SELECT") valueInput.value=value||"";
  valueInput.placeholder=kind==="arg"?(metadata?.takes_value?metadata.syntax||"value":"true / false"):"value";
  valueInput.title=metadata?.description||"";
  const remove=make("button","llm-pair-remove","×");
  remove.type="button";
  remove.title="Remove "+(kind==="arg"?"argument":"variable");
  remove.setAttribute("aria-label",remove.title);
  remove.addEventListener("click",()=>row.remove());
  row.append(keyInput,valueInput,remove);
  container.append(row);
  return row;
}
function llmOptionIsDedicated(name){
  return LLM_MANAGED_ARGS.has(name)||name in LLM_ADVANCED_FIELDS||
    ["host","model","hf","hf-repo"].includes(name);
}
function renderLlmOptionBrowser(){
  const mount=$("#llm-option-list");
  if(!mount) return;
  mount.replaceChildren();
  const query=$("#llm-option-filter").value.trim().toLowerCase();
  const options=llamaOptionCatalog.filter(option=>!llmOptionIsDedicated(option.name)&&
    (!query||`${option.name} ${option.aliases.join(" ")} ${option.syntax} ${option.description} ${option.category}`
      .toLowerCase().includes(query)));
  if(!options.length){
    mount.append(make("p","llm-note",llamaOptionCatalog.length?
      "No matching options. You can still add a custom argument below.":
      "Discover this executable's options to browse its available flags."));
    return;
  }
  const groups=new Map();
  options.forEach(option=>{
    if(!groups.has(option.category)) groups.set(option.category,[]);
    groups.get(option.category).push(option);
  });
  groups.forEach((items,category)=>{
    const group=make("details","llm-option-group");
    group.open=Boolean(query);
    group.append(make("summary","",`${category} · ${items.length} options`));
    const entries=make("div","llm-option-entries");
    items.forEach(option=>{
      const item=make("div","llm-option-entry");
      const add=make("button","llm-option-add");
      add.type="button";
      add.append(make("code","",`--${option.name}${option.syntax?` ${option.syntax}`:""}`));
      if(option.risk==="high") add.append(make("span","llm-option-risk","Review risk"));
      else if(option.risk==="sensitive") add.append(make("span","llm-option-sensitive","Sensitive"));
      else if(option.risk==="oneshot") add.append(make("span","llm-option-risk","One-shot"));
      add.title=`${option.aliases.join(", ")}\n${option.description}`;
      add.addEventListener("click",()=>{
        if(option.risk==="high"&&!window.confirm(
          `This option can expose powerful tools, private-network access, or service capabilities:\n\n`+
          `--${option.name}\n${option.description.slice(0,500)}\n\nAdd it anyway?`)) return;
        if(option.name==="api-key"&&!window.confirm(
          "This secret is stored encrypted, but passing it as --api-key may expose it in local process listings. Prefer LLAMA_API_KEY or --api-key-file. Add the CLI argument anyway?")) return;
        if(option.risk==="oneshot"&&!window.confirm(
          `--${option.name} is intended for a one-shot command and may prevent the server from starting. Add it anyway?`)) return;
        const exists=[...$("#llm-extra-args").children].some(row=>
          row.children[0].value.trim()===option.name);
        if(exists){showToast(`--${option.name} is already configured.`,"error");return;}
        const row=addLlmPairRow($("#llm-extra-args"),option.name,
          option.takes_value?"":"true","arg",option);
        row.children[1].focus();
      });
      item.append(add);
      if(option.description) item.append(make("small","",option.description));
      if(option.aliases.length>1) item.append(make("small","llm-option-aliases",
        `Aliases: ${option.aliases.join(", ")}`));
      if(option.name==="api-key") item.append(make("small","llm-option-aliases",
        "Prefer LLAMA_API_KEY or --api-key-file to avoid exposing the secret in process arguments."));
      entries.append(item);
    });
    group.append(entries);
    mount.append(group);
  });
}
async function discoverLlmOptions(force=false){
  const executable=$("#llm-executable").value.trim();
  const epoch=llmEditorEpoch,request=++llmOptionEpoch,target=editorTarget();
  const active=()=>editorCurrent(epoch,target)&&request===llmOptionEpoch&&executable===$("#llm-executable").value.trim();
  const status=$("#llm-option-status"),button=$("#llm-discover-options");
  if(!status||!button||!$("#llm-option-list")) return;
  if(!executable){text(status,"Choose the llama-server executable first.");return;}
  if(!force&&llamaOptionTarget===target&&llamaOptionExecutable===executable&&llamaOptionCatalog.length){
    renderLlmOptionBrowser();return;
  }
  button.disabled=true;
  text(status,"Running this executable's --version and --help (bounded to 15 seconds each)…");
  try{
    const result=target==="local"
      ?await api(`/api/llm-server-options?executable=${encodeURIComponent(executable)}`)
      :await editorOperation(target,"inspect_executable",{executable},active);
    if(!active()||result===null) return;
    llamaOptionTarget=target;
    llamaOptionExecutable=executable;
    llamaOptionCatalog=Array.isArray(result.options)?result.options:[];
    text(status,`${result.count} options discovered · ${result.version||"version unavailable"}`);
    renderLlmOptionBrowser();
  }catch(error){
    if(!active()) return;
    llamaOptionExecutable="";
    llamaOptionCatalog=[];
    text(status,error.message);
    renderLlmOptionBrowser();
  }finally{if(active()) button.disabled=false;}
}
function collectLlmPairs(container){
  const errors=[];
  const result={};
  [...container.children].forEach(row=>{
    const kind=row.dataset.kind;
    const[keyInput,valueInput]=row.children;
    const key=keyInput.value.trim();
    const value=valueInput.value.trim();
    if(!key&&!value) return; // Blank rows are ignored.
    const reject=message=>{errors.push(message);keyInput.setAttribute("aria-invalid","true");};
    if(kind==="arg"){
      if(!LLM_ARG_NAME.test(key)) return reject(`Argument names use lowercase letters, digits and dashes (got "${key||"blank"}").`);
      if(LLM_MANAGED_ARGS.has(key)||["host","model","hf","hf-repo"].includes(key)) return reject(`Argument "${key}" already has its own control in this form.`);
      if(Object.hasOwn(result,key)) return reject(`Duplicate argument "${key}".`);
      if(value.startsWith("[")){
        let parsed;
        try{parsed=JSON.parse(value);}catch(_){return reject(`Argument "${key}" must use valid JSON array syntax for multiple values.`);}
        if(!Array.isArray(parsed)) return reject(`Argument "${key}" multi-values must be a JSON array.`);
        result[key]=parsed;
      }else{
        // Literal true/false keeps flag-only switches round-trippable.
        result[key]=value==="true"?true:value==="false"?false:
          value!==""&&Number.isFinite(Number(value))?Number(value):value;
      }
    }else{
      if(!LLM_ENV_NAME.test(key)) return reject(`Environment variable names must start with a letter or underscore and contain only letters, digits and underscores (got "${key||"blank"}").`);
      if(Object.hasOwn(result,key)) return reject(`Duplicate environment variable "${key}".`);
      result[key]=value; // Env values stay strings; empty is allowed.
    }
  });
  return{result,errors};
}
function clearLlmFormErrors(){
  text($("#llm-form-error"),"");
  $("#llm-server-form").querySelectorAll("[aria-invalid]").forEach(input=>input.removeAttribute("aria-invalid"));
}
function remoteEditorPathProblem(path,gguf=false){
  if(path.length>2048||/[\x00-\x1f\x7f]/.test(path)) return "Path is too long or contains control characters.";
  if(path.startsWith("~")||path.startsWith("//")||path.startsWith("\\\\")||
     !(/^\//.test(path)||/^[A-Za-z]:[\\/]/.test(path)))
    return "Enter an absolute agent-local path (/... or C:\\...), not a network share.";
  if(gguf&&!/\.gguf$/i.test(path)) return "Choose an agent-local .gguf file.";
  return "";
}
function collectLlmServerForm(){
  const problems=[];
  const invalid=[];
  const fail=(input,message)=>{problems.push(message);invalid.push(input);};
  const name=$("#llm-name").value.trim();
  const executionTarget=$("#llm-execution-target").value;
  const remote=executionTarget!=="local";
  const executable=$("#llm-executable").value.trim();
  const modelPath=$("#llm-model").value.trim();
  const directory=$("#llm-model-directory").value.trim();
  const source=$("#llm-model-source").value;
  const host=$("#llm-host").value.trim();
  if(!name||name.length>64) fail($("#llm-name"),"Enter a server name (1–64 characters).");
  if(remote&&!editorAgent(executionTarget)) fail($("#llm-execution-target"),"The selected agent must be approved, online and support operations.");
  if(editorUsesApprovedRuntime(executionTarget)&&
     (llmRuntimeState?.target!==executionTarget||!llmRuntimeState.paths.includes(executable)))
    fail($("#llm-runtime-select"),"Select an agent-approved runtime, or wait for runtime discovery to finish.");
  if(!executable) fail($("#llm-executable"),editorUsesApprovedRuntime(executionTarget)
    ?"Agent runtime is not ready. Refresh runtimes or configure llama-server locally on the agent."
    :"Choose the llama-server executable path.");
  if(!modelPath) fail($("#llm-model"),"Enter a model file path or Hugging Face model identifier.");
  if(!remote&&source==="local"&&modelPath&&!/\.(gguf|bin)$/i.test(modelPath))
    fail($("#llm-model"),"Choose a local GGUF from the list or enter a local GGUF path.");
  if(remote){
    for(const [input,path,gguf] of [
      [$("#llm-executable"),executable,false],
      ...(source==="local"?[[$("#llm-model"),modelPath,true]]:[]),
      ...(directory||source==="huggingface"?[[$("#llm-model-directory"),directory,false]]:[]),
      ...($("#llm-mmproj").value?[[$("#llm-mmproj"),$("#llm-mmproj").value,true]]:[])
    ]){
      if(path){const problem=remoteEditorPathProblem(path,gguf);if(problem) fail(input,problem);}
    }
    if(source==="huggingface"){
      if(!/^[A-Za-z0-9][A-Za-z0-9._-]*\/[A-Za-z0-9][A-Za-z0-9._-]*(?::[A-Za-z0-9._-]+)?$/.test(modelPath))
        fail($("#llm-model"),"Enter a Hugging Face org/repo:quant identifier.");
      if(!directory) fail($("#llm-model-directory"),"Choose an agent-approved local cache folder.");
      if(!$("#llm-download-model").checked) fail($("#llm-download-model"),"Allow this agent to download into its approved local cache.");
    }
  }else if(!directory) fail($("#llm-model-directory"),"Choose a model folder on the dashboard computer.");
  if(source==="huggingface"&&!$("#llm-download-model").checked&&$("#llm-enabled").checked&&$("#llm-desired").checked)
    fail($("#llm-download-model"),"Allow the download into the selected folder, or disable automatic startup.");
  if(!host) fail($("#llm-host"),"Enter a host, e.g. 127.0.0.1.");
  const portValue=$("#llm-port").value.trim();
  const port=Number(portValue);
  if(!portValue||!Number.isInteger(port)||port<(remote?1024:1)||port>65535) fail($("#llm-port"),`Port must be an integer from ${remote?1024:1} to 65535.`);
  const parallelValue=$("#llm-parallel").value.trim();
  const parallel=Number(parallelValue);
  if(!parallelValue||!Number.isInteger(parallel)||parallel<1||parallel>1024) fail($("#llm-parallel"),"Parallel slots must be an integer from 1 to 1024.");
  const exactContext=$("#llm-ctx-exact");
  const contextValue=(exactContext?.value??String(CTX_STOPS[Number($("#llm-ctx-slider").value)])).trim();
  const context=Number(contextValue);
  if(!contextValue||!Number.isInteger(context)||context<0||context>2147483647)
    fail(exactContext||$("#llm-ctx-slider"),"Context size must be a whole number from 0 to 2147483647.");
  const budgetValue=$("#llm-budget").value.trim();
  const budget=Number(budgetValue);
  if(!budgetValue||!Number.isInteger(budget)||budget< -1) fail($("#llm-budget"),"Reasoning budget must be -1 (unlimited) or a non-negative whole number.");
  const tempValue=$("#llm-temp").value.trim();
  const temp=Number(tempValue);
  if(tempValue&&(!Number.isFinite(temp)||temp<0||temp>2)) fail($("#llm-temp"),"Temperature must be a number between 0 and 2.");
  const topKValue=$("#llm-top-k").value.trim();
  const topK=Number(topKValue);
  if(topKValue&&(!Number.isInteger(topK)||topK<0)) fail($("#llm-top-k"),"Top-k must be a whole number of 0 or more.");
  const topPValue=$("#llm-top-p").value.trim();
  const topP=Number(topPValue);
  if(topPValue&&(!Number.isFinite(topP)||topP<0||topP>1)) fail($("#llm-top-p"),"Top-p must be a number between 0 and 1.");
  const nGpuValue=$("#llm-n-gpu").value.trim();
  const nGpu=Number(nGpuValue);
  if(nGpuValue&&!/^(?:auto|all|\d+)$/i.test(nGpuValue))
    fail($("#llm-n-gpu"),"GPU layers must be a non-negative whole number, auto, or all.");
  const advanced={};
  for(const [key,id] of Object.entries(LLM_ADVANCED_FIELDS)){
    const input=$("#"+id),value=input.value.trim();
    if(!value) continue;
    if(["n-cpu-moe","sleep-idle-seconds"].includes(key)){
      if(!Number.isInteger(Number(value))||Number(value)<(key==="sleep-idle-seconds"?-1:0)) fail(input,`${key} must be a whole number${key==="sleep-idle-seconds"?" of at least -1":" of 0 or more"}.`);
      else advanced[key]=Number(value);
    }else if(key==="min-p"){
      if(!Number.isFinite(Number(value))||Number(value)<0||Number(value)>1) fail(input,"Min-p must be between 0 and 1.");
      else advanced[key]=Number(value);
    }else advanced[key]=value;
  }
  const args={
    "ctx-size":context,
    port,parallel,
    "reasoning-effort":$("#llm-effort").value,
    "reasoning-budget":budget
  };
  if(tempValue) args.temp=temp;
  if(topKValue) args["top-k"]=topK;
  if(topPValue) args["top-p"]=topP;
  if(nGpuValue) args["n-gpu-layers"]=/^\d+$/.test(nGpuValue)?nGpu:nGpuValue.toLowerCase();
  args.metrics=$("#llm-metrics").checked;
  Object.assign(args,advanced);
  if($("#llm-no-mmproj-offload").checked) args["no-mmproj-offload"]=true;
  else if(editingServerId&&managedServers.find(server=>server.id===editingServerId)?.args?.["no-mmproj-offload"]===false) args["no-mmproj-offload"]=false;
  const extra=collectLlmPairs($("#llm-extra-args"));
  const env=collectLlmPairs($("#llm-env-vars"));
  problems.push(...extra.errors,...env.errors);
  if(remote&&Object.keys(env.result).length) fail($("#llm-add-env"),"Agent-hosted definitions cannot include environment variables.");
  if(problems.length){
    invalid.forEach(input=>input.setAttribute("aria-invalid","true"));
    throw Error(problems.join("\n"));
  }
  const bindHosts=host.split(",").map(value=>value.trim().toLowerCase()).filter(Boolean);
  if(bindHosts.some(value=>!["127.0.0.1","localhost","::1","[::1]"].includes(value))&&
     !window.confirm("This llama-server will listen beyond loopback. Other devices may reach its inference API, depending on your firewall and network. Continue with this host binding?"))
    throw Error("Server creation cancelled because the selected host is not loopback-only.");
  return{name,executable,execution_target:executionTarget,model_path:modelPath,model_source:source,model_directory:directory,
    download_model:source==="huggingface"&&$("#llm-download-model").checked,
    mmproj_path:source==="local"?$("#llm-mmproj").value:"",host,args:{...args,...extra.result},env:remote?{}:env.result,
    enabled:$("#llm-enabled").checked,desired_running:$("#llm-desired").checked};
}
function switchLlmTarget(){
  llmEditorEpoch++;
  llmFolderEpoch++;
  llmModelEpoch++;
  llmOptionEpoch++;
  llmFolderLocation=null;
  $("#llm-folder-dialog").close();
  $("#llm-executable").value="";
  $("#llm-model").value="";
  $("#llm-model-directory").value="";
  $("#llm-mmproj").replaceChildren(llmOption("None"));
  delete $("#llm-mmproj").dataset.savedPath;
  $("#llm-model-select").replaceChildren(llmOption("Choose a downloaded GGUF…"));
  $("#llm-option-list").replaceChildren();
  $("#llm-option-status").textContent="";
  $("#llm-discover-options").disabled=false;
  availableModels=[];
  selectedModelPath="";
  llamaOptionCatalog=[];
  llamaOptionExecutable="";
  llamaOptionTarget="";
  $("#llm-env-vars").replaceChildren();
  prepareLlmHostRuntime();
  setLlmModelSource();
  text($("#llm-dialog-subtitle"),editorTarget()==="local"
    ?"The dashboard launches this process and supervises it locally."
    :"The selected agent applies saved definitions asynchronously; queued does not mean running.");
}
function openLlmServerDialog(server=null){
  llmEditorEpoch++;
  editingServerId=server?.id||null;
  const form=$("#llm-server-form");
  form.reset();
  refreshAgentTargets(server?.execution_target||"local");
  loadAgents();
  clearLlmFormErrors();
  $("#llm-extra-args").replaceChildren();
  $("#llm-env-vars").replaceChildren();
  const optionFilter=$("#llm-option-filter");
  if(optionFilter) optionFilter.value="";
  text($("#llm-dialog-title"),server?`Edit "${server.name}"`:"Create a new LLM Server");
  text($("#llm-dialog-subtitle"),server&&!managedIsLocal(server)?
    "Agent-hosted changes are queued for reconciliation; inspect sync state before assuming they applied.":server?
    "Changes apply when the server is next started or restarted.":
    "The dashboard launches this process and supervises it locally.");
  const args=server?.args||{};
  $("#llm-name").value=server?.name||"";
  $("#llm-executable").value=server?.executable||(editorTarget()==="local"?(suggestedLlmExecutable||managedServers.find(item=>managedIsLocal(item)&&item.executable)?.executable):"")||"";
  $("#llm-model").value=server?.model_path||"";
  $("#llm-model-directory").value=server?.model_directory||(editorTarget()==="local"?suggestedModelDirectory:"")||"";
  $("#llm-model-source").value=server?.model_source||(server?.model_path&&!server.model_path.toLowerCase().endsWith(".gguf")&&/^[^\\/]+\/[^\\/]+/.test(server.model_path)?"huggingface":"local");
  $("#llm-download-model").checked=server?.download_model===true;
  $("#llm-mmproj").dataset.savedPath=server?.mmproj_path||server?.args?.mmproj||"";
  $("#llm-mmproj").replaceChildren(llmOption("None"));
  selectedModelPath="";
  $("#llm-host").value=server?.host||"127.0.0.1";
  const ctxValue=Number(args["ctx-size"]??65536);
  let ctxIndex=CTX_STOPS.indexOf(ctxValue);
  if(ctxIndex<0){
    ctxIndex=3; // Default 64K when the stored value is not a slider stop.
    CTX_STOPS.forEach((stop,index)=>{if(Math.abs(stop-ctxValue)<Math.abs(CTX_STOPS[ctxIndex]-ctxValue)) ctxIndex=index;});
  }
  $("#llm-ctx-slider").value=String(ctxIndex);
  const exactContext=$("#llm-ctx-exact");
  if(exactContext) exactContext.value=String(Number.isInteger(ctxValue)&&ctxValue>=0?ctxValue:65536);
  updateLlmCtxLabel();
  const effort=String(args["reasoning-effort"]??"").toLowerCase();
  const effortOptions=["default","auto","minimal","low","medium","high","xhigh","max"];
  $("#llm-effort").replaceChildren(...effortOptions.map(value=>
    llmOption(value==="default"?"Default (model-defined)":value[0].toUpperCase()+value.slice(1),value)));
  $("#llm-effort").value=server?(effortOptions.includes(effort)?effort:"default"):"low";
  $("#llm-budget").value=args["reasoning-budget"]??16384;
  updateLlmBudget();
  $("#llm-port").value=args.port??8080;
  $("#llm-parallel").value=args.parallel??1;
  $("#llm-temp").value=args.temp??0.8;
  $("#llm-top-k").value=args["top-k"]??40;
  $("#llm-top-p").value=args["top-p"]??0.95;
  $("#llm-n-gpu").value=args["n-gpu-layers"]??"";
  $("#llm-metrics").checked=server?args.metrics===true:true;
  for(const [key,id] of Object.entries(LLM_ADVANCED_FIELDS)){
    const input=$("#"+id),value=args[key]??"";
    if(input.tagName==="SELECT"&&value&&!Array.from(input.options).some(option=>option.value===String(value))){
      const option=document.createElement("option");
      option.value=String(value);
      option.textContent=String(value);
      input.append(option);
    }
    input.value=String(value);
  }
  $("#llm-no-mmproj-offload").checked=args["no-mmproj-offload"]===true;
  $("#llm-enabled").checked=server?server.enabled!==false:true;
  $("#llm-desired").checked=server?server.desired_running!==false:true;
  Object.entries(args).forEach(([key,value])=>{
    if(!LLM_MANAGED_ARGS.has(key))
      addLlmPairRow($("#llm-extra-args"),key,Array.isArray(value)?JSON.stringify(value):String(value),"arg",
        llamaOptionCatalog.find(option=>option.name===key)||null);
  });
  Object.entries(server?.env||{}).forEach(([key,value])=>addLlmPairRow($("#llm-env-vars"),key,String(value ?? ""),"env"));
  setLlmAdvanced(Object.keys(args).some(key=>!LLM_MANAGED_ARGS.has(key)||key in LLM_ADVANCED_FIELDS||key==="no-mmproj-offload"||key==="n-gpu-layers")||Object.keys(server?.env||{}).length>0);
  $("#llm-server-dialog").showModal();
  prepareLlmHostRuntime();
  setLlmModelSource();
  if(!editorUsesApprovedRuntime()&&
     (llamaOptionTarget!==editorTarget()||llamaOptionExecutable!==$("#llm-executable").value.trim()||!llamaOptionCatalog.length))
    discoverLlmOptions();
  else if(llamaOptionTarget===editorTarget()) renderLlmOptionBrowser();
  $("#llm-name").focus();
}
async function submitLlmServerForm(event){
  event.preventDefault();
  clearLlmFormErrors();
  let payload;
  try{
    payload=collectLlmServerForm();
  }catch(error){
    text($("#llm-form-error"),error.message);
    return;
  }
  const submit=$("#llm-save");
  submit.disabled=true;
  try{
    const editing=Boolean(editingServerId);
    const result=await api(editing?`/api/llm-servers/${encodeURIComponent(editingServerId)}`:"/api/llm-servers",
      {method:editing?"PUT":"POST",body:JSON.stringify(payload)});
    const name=result?.server?.name||payload.name;
    $("#llm-server-dialog").close();
    llmEditorEpoch++;
    showToast(payload.execution_target==="local"?(editing?`Saved "${name}".`:`Created "${name}".`):
      `Saved "${name}" for agent reconciliation. Check delivery state; queued is not applied.`);
    await loadManagedServers();
  }catch(error){
    text($("#llm-form-error"),error.message);
  }finally{
    submit.disabled=false;
  }
}

/* ---- One-time JSON import (converter output) ---- */
async function importServerJson(file){
  const status=$("#import-json-status");
  const button=$("#import-json-button");
  if(!file) return;
  status.classList.remove("llm-import-error");
  let definitions;
  try{
    definitions=JSON.parse(await file.text());
  }catch(_){
    status.classList.add("llm-import-error");
    text(status,`Could not read ${file.name}: the file is not valid JSON.`);
    return;
  }
  if(!Array.isArray(definitions)){
    status.classList.add("llm-import-error");
    text(status,`${file.name}: expected a JSON array of server definitions.`);
    return;
  }
  if(!definitions.length){
    text(status,`${file.name} is empty — nothing to import.`);
    return;
  }
  button.disabled=true;
  const failures=[];
  let imported=0;
  for(let index=0;index<definitions.length;index++){
    const entry=definitions[index];
    const label=entry&&typeof entry==="object"&&!Array.isArray(entry)&&entry.name?`"${entry.name}"`:`entry ${index+1}`;
    text(status,`Importing ${label} (${index+1}/${definitions.length})…`);
    if(!entry||typeof entry!=="object"||Array.isArray(entry)){
      failures.push(`${label}: not a JSON object`);
      continue;
    }
    try{
      // Only runtime fields are stripped. enabled/desired_running/env pass through
      // unchanged, so imported memory-heavy servers stay disabled until started
      // individually and their environment (e.g. $env:LLAMA_CACHE) is preserved.
      const{id,status:_status,pid:_pid,logs:_logs,error:_error,...definition}=entry;
      await api("/api/llm-servers",{method:"POST",body:JSON.stringify(definition)});
      imported++;
      text(status,`Imported ${label} (${imported}/${definitions.length})`);
    }catch(error){
      failures.push(`${label}: ${error.message}`);
    }
  }
  button.disabled=false;
  if(failures.length){
    status.classList.add("llm-import-error");
    text(status,`Imported ${imported} of ${definitions.length}. Failed — ${failures.join(" · ")}`);
  }else{
    status.classList.remove("llm-import-error");
    text(status,`Imported ${imported} of ${definitions.length} server definition${definitions.length===1?"":"s"} from ${file.name}.`);
  }
  await loadManagedServers();
}

let agentRecords=[];
let remoteExecutionAvailable=false;
const agentResources=new Map();
const agentModelSnapshots=new Map();
const agentMessages=new Map();
const agentBusy=new Set();
let agentUiEpoch=0;
let agentLoading=false;
let agentInvitationTimer=null;
// The live one-use enrollment token and the listener address are rendered into
// the setup commands; both clear together with the invitation display.
let agentInvitationToken="";
let agentCommandHost="MAIN_PRIVATE_IP";
let agentCommandPort=48761;
let agentComposeCache=null;
let agentComposeLoading=false;
// The Portainer/Docker tab shows the agent repository's compose.yaml verbatim.
// It is fetched once per page through the dashboard's read-only GitHub proxy
// (the browser never calls GitHub directly); a failed load retries on the next
// tab click. Content is inserted as text only, never HTML.
async function loadAgentCompose(){
  if(agentComposeCache!==null||agentComposeLoading) return;
  agentComposeLoading=true;
  const status=$("#agent-compose-status");
  const box=$("#agent-compose-box");
  if(status) text(status,"Loading compose.yaml from the agent repository…");
  if(box) box.hidden=true;
  try{
    const result=await api("/api/agents/docker-compose");
    if(!token) return;
    agentComposeCache=String(result?.compose??"");
    text($("#agent-command-docker"),agentComposeCache);
    if(status) text(status,"");
    if(box) box.hidden=false;
  }catch(error){
    if(status) text(status,`Could not load compose.yaml (${error.message}). Open it on GitHub via the link above, or click the tab again to retry.`);
  }finally{agentComposeLoading=false;}
}
function renderAgentCommands(){
  const enrollment=agentInvitationToken||"TOKEN_FROM_BELOW";
  text($("#agent-command-windows"),`py -m venv .venv\n.\\.venv\\Scripts\\python.exe -m pip install -r agent\\requirements.txt\n.\\.venv\\Scripts\\python.exe agent\\client.py setup --host ${agentCommandHost} --port ${agentCommandPort} --enrollment-token ${enrollment} --name GPU-PC`);
  text($("#agent-command-linux"),`python3 -m venv .venv\n.venv/bin/python -m pip install -r agent/requirements.txt\n.venv/bin/python agent/client.py setup --host ${agentCommandHost} --port ${agentCommandPort} --enrollment-token ${enrollment} --name HomeVault`);
}
function clearAgentInvitation(){
  clearTimeout(agentInvitationTimer);
  agentInvitationTimer=null;
  agentInvitationToken="";
  const code=$("#agent-invitation-code");
  if(code) code.value="";
  const container=$("#agent-invitation");
  if(container) container.hidden=true;
  renderAgentCommands();
}
function agentStatusLabel(agent){
  return agent.status==="approved"?(agent.online?"Online":"Offline"):agent.status;
}
function refreshAgentTargets(preferred=$("#llm-execution-target")?.value||"local"){
  const select=$("#llm-execution-target");
  if(!select) return;
  select.replaceChildren(llmOption("This Machine","local"));
  for(const agent of agentRecords.filter(item=>item.status==="approved")){
    const eligible=Boolean(editorAgent(agent.id));
    const option=llmOption(`${agent.name} (${agent.ip})${eligible?"":" — unavailable"}`,agent.id);
    option.disabled=!eligible&&agent.id!==preferred;
    select.append(option);
  }
  if(preferred!=="local"&&![...select.options].some(option=>option.value===preferred))
    select.append(llmOption("Saved agent unavailable ("+preferred.slice(0,12)+"…) ",preferred));
  const add=llmOption("(+) Add agent in Agents dashboard","add-agent");
  add.disabled=true;
  select.append(add);
  select.value=preferred;
}
async function agentAction(agent,action,button){
  const approval=action==="approve";
  const question=approval
    ?`Approve this pending agent?\n\n${agent.name} (${agent.ip})\nFingerprint: ${agent.id}\n\nIf you can, compare the fingerprint with the agent's logs. Approve only the machine you intended to enroll; anyone holding the one-use token can request approval.`
    :`${action==="deny"?"Deny":action==="block"?"Block":"Revoke"} access for ${agent.name} (${agent.ip})? This does not guarantee any running models stop.`;
  if(!window.confirm(question)) return;
  button.disabled=true;
  try{
    await api(`/api/agents/${encodeURIComponent(agent.id)}/${action}`,{
      method:"POST",body:JSON.stringify(approval?{fingerprint:agent.id}:{})
    });
    agentResources.delete(agent.id);
    agentModelSnapshots.delete(agent.id);
    agentMessages.delete(agent.id);
    await loadAgents();
  }catch(error){text($("#agents-feedback"),error.message);}
  finally{button.disabled=false;}
}
function agentCanOperate(agent){
  return agent.status==="approved"&&agent.online&&agent.capabilities?.includes("operations_v1");
}
function agentUiCurrent(epoch){
  return Boolean(token)&&epoch===agentUiEpoch&&!$("#view-agents").classList.contains("hidden");
}
async function requestAgentOperation(agentId,name,payload,active){
  if(!active()) return null;
  const base=`/api/agents/${encodeURIComponent(agentId)}/operations`;
  const send=async(url,options)=>{
    try{return await api(url,options);}
    catch(error){
      throw Error(`${error.message} Operation outcome may be uncertain. No automatic retry was issued; inspect model state before another action.`);
    }
  };
  // Submit ONCE. A failed/lost reply is not permission to retry a side effect.
  const operation=await send(base,{method:"POST",body:JSON.stringify({name,payload})});
  for(let attempt=0;attempt<65;attempt++){
    if(!active()) return null;
    const state=await send(`${base}/${encodeURIComponent(operation.id)}`);
    if(!active()) return null;
    if(["succeeded","failed","unknown","expired"].includes(state.status)){
      if(state.status!=="succeeded")
        throw Error(`${state.error||`Agent operation ${state.status}.`} No automatic retry was issued; inspect model state before another action.`);
      return state.result;
    }
    await new Promise(resolve=>setTimeout(resolve,1000));
  }
  throw Error("Agent operation did not finish before its deadline. No automatic retry was issued; inspect connection and model state.");
}
async function inspectAgent(agent,kind,button){
  if(!agentCanOperate(agent)||agentBusy.has(agent.id)) return;
  const epoch=agentUiEpoch;
  const active=()=>agentUiCurrent(epoch);
  agentBusy.add(agent.id);
  button.disabled=true;
  agentMessages.set(agent.id,kind==="snapshot"?"Requesting model state…":"Requesting local resource policy…");
  try{
    const result=await requestAgentOperation(agent.id,kind,{},active);
    if(!active()||result===null) return;
    if(kind==="snapshot"){
      if(!Array.isArray(result?.servers)||result.servers.length>32) throw Error("Invalid model snapshot from agent.");
      agentModelSnapshots.set(agent.id,{servers:result.servers,at:Date.now()});
      agentMessages.set(agent.id,"Model snapshot received. This is not live state; refresh before making another decision.");
    }else{
      agentResources.set(agent.id,result);
      agentMessages.set(agent.id,"Agent-local policy received. The main server cannot expand these permissions.");
    }
  }catch(error){
    if(active()) agentMessages.set(agent.id,error.message);
  }finally{
    if(epoch===agentUiEpoch) agentBusy.delete(agent.id);
    button.disabled=false;
    if(active()) await loadAgents();
  }
}
async function agentModelAction(agent,server,action,button){
  if(!agentCanOperate(agent)||agentBusy.has(agent.id)) return;
  if(!agentModelSnapshots.get(agent.id)?.servers.some(item=>item?.id===server.id)) return;
  if(!["start","stop","restart","disable","remove"].includes(action)) return;
  const suffix=action==="remove"?" Only the definition is removed; model files are never deleted.":"";
  if(!window.confirm(`${action[0].toUpperCase()+action.slice(1)} "${server.name||server.id}" on ${agent.name} (${agent.ip})?${suffix}`)) return;
  const epoch=agentUiEpoch;
  const active=()=>agentUiCurrent(epoch);
  agentBusy.add(agent.id);
  agentModelSnapshots.delete(agent.id);
  agentMessages.set(agent.id,`${action} requested. Waiting for the agent; no automatic retry will be issued.`);
  button.disabled=true;
  try{
    // Never infer ownership from an old tab snapshot: fetch current saved
    // definitions before deciding whether an action needs reconciliation.
    const listing=await api("/api/llm-servers");
    if(!Array.isArray(listing?.servers)) throw Error("Cannot verify the saved model host.");
    const saved=listing.servers.find(item=>item.id===server.id);
    if(saved&&saved.execution_target!==agent.id)
      throw Error("This model's saved host changed. Refresh models before another action.");
    const owned=saved;
    if(owned&&action!=="restart"){
      const id=encodeURIComponent(server.id);
      if(action==="remove") await api(`/api/llm-servers/${id}`,{method:"DELETE"});
      else{
        const {id:_id,status:_status,pid:_pid,logs:_logs,error:_error,
          metrics:_metrics,sync:_sync,hosted_on:_hosted,...definition}=owned;
        await api(`/api/llm-servers/${id}`,{method:"PUT",body:JSON.stringify({
          ...definition,enabled:action!=="disable",desired_running:action==="start"
        })});
      }
      if(active()) await loadManagedServers();
    }else await requestAgentOperation(agent.id,action,{server_id:server.id},active);
    if(!active()) return;
    agentMessages.set(agent.id,owned&&action!=="restart"
      ?`${action} saved for reconciliation. Delivery is not proof of application; refresh models to inspect current state.`
      :`${action} acknowledged by agent. Refresh models to inspect the current state.`);
  }catch(error){
    if(active()) agentMessages.set(agent.id,error.message);
  }finally{
    if(epoch===agentUiEpoch) agentBusy.delete(agent.id);
    button.disabled=false;
    if(active()) await loadAgents();
  }
}
function renderAgentModel(agent,server){
  const model=make("section","agent-model");
  model.append(make("h4","",server.name||server.id||"Unnamed model"));
  model.append(make("p","",`Hosted on: ${agent.ip} · Snapshot state: ${server.status||"unknown"} · ${server.health_verified===true?"HTTP health verified":"HTTP health not verified"}`));
  const filename=String(server.model_path||"").replace(/\\/g,"/").split("/").pop();
  model.append(make("p","",filename||"No model path reported"));
  if(server.error) model.append(make("p","llm-error",server.error));
  const logs=Array.isArray(server.logs)?server.logs.filter(line=>typeof line==="string")
    .slice(-10).map(line=>line.slice(0,2000)):[];
  if(logs.length){
    const details=make("details","agent-console-snapshot");
    details.append(make("summary","","Recent console output · sampled snapshot"),
      make("pre","agent-console-lines",logs.join("\n")));
    model.append(details);
  }
  const actions=make("div","agent-actions");
  for(const [label,action] of [["Start","start"],["Stop","stop"],["Restart","restart"],["Disable","disable"],["Remove definition","remove"]]){
    const button=make("button","secondary",label);
    button.type="button";
    button.disabled=!agentCanOperate(agent)||agentBusy.has(agent.id)||
      typeof server.id!=="string"||!/^[A-Za-z0-9_-]{1,64}$/.test(server.id);
    button.addEventListener("click",()=>agentModelAction(agent,server,action,button));
    actions.append(button);
  }
  model.append(actions);
  return model;
}
function renderAgentCard(agent){
  const card=make("article","panel agent-card");
  card.append(make("span","agent-status",agentStatusLabel(agent)),make("h3","",agent.name));
  card.append(make("p","",`${agent.ip} · ${agent.platform} · agent ${agent.version}`));
  card.append(make("code","agent-fingerprint",agent.id));
  card.append(make("p","",agent.last_seen?`Last seen: ${new Date(agent.last_seen*1000).toLocaleString()}`:"No approved heartbeat received yet."));
  const actions=make("div","agent-actions");
  const choices=agent.status==="pending"?[["Approve","approve"],["Deny","deny"],["Block","block"]]:
    agent.status==="approved"?[["Revoke","revoke"],["Block","block"]]:
    ["denied","expired","revoked"].includes(agent.status)?[["Block","block"]]:[];
  for(const [label,action] of choices){
    const button=make("button",action==="approve"?"primary":"secondary",label);
    button.type="button";
    button.addEventListener("click",()=>agentAction(agent,action,button));
    actions.append(button);
  }
  if(agentCanOperate(agent)){
    const inspect=make("button","secondary","Inspect resources");
    inspect.type="button";
    inspect.disabled=agentBusy.has(agent.id);
    inspect.addEventListener("click",()=>inspectAgent(agent,"describe",inspect));
    actions.append(inspect);
    const models=make("button","secondary","Refresh models");
    models.type="button";
    models.disabled=agentBusy.has(agent.id);
    models.addEventListener("click",()=>inspectAgent(agent,"snapshot",models));
    actions.append(models);
  }
  card.append(actions);
  if(agentMessages.has(agent.id)) card.append(make("p","agent-operation-message",agentMessages.get(agent.id)));
  if(agent.status==="approved"&&agentResources.has(agent.id)){
    const details=make("pre","agent-resource-info");
    details.textContent=JSON.stringify(agentResources.get(agent.id),null,2);
    card.append(details);
  }
  if(agent.status==="approved"&&agentModelSnapshots.has(agent.id)){
    const snapshot=agentModelSnapshots.get(agent.id);
    card.append(make("p","",`Model snapshot: ${new Date(snapshot.at).toLocaleString()}. Connection loss/revocation does not guarantee models stop.`));
    if(!snapshot.servers.length) card.append(make("p","","No model definitions are owned by this agent."));
    for(const server of snapshot.servers){
      if(server&&typeof server==="object"&&!Array.isArray(server)) card.append(renderAgentModel(agent,server));
    }
  }
  return card;
}
async function loadAgents(){
  if(agentLoading) return;
  agentLoading=true;
  const requestToken=token;
  try{
    const result=await api("/api/agents");
    if(!token||token!==requestToken) return;
    text($("#agents-feedback"),"");
    remoteExecutionAvailable=result.remote_execution===true;
    agentRecords=result.agents||[];
    const list=$("#agent-list");
    list.replaceChildren(...agentRecords.map(renderAgentCard));
    if(!agentRecords.length) list.append(make("p","panel-description","No agents yet. Get the client from the companion repository and create an invitation to get started."));
    const online=agentRecords.filter(item=>item.status==="approved"&&item.online).length;
    const approved=agentRecords.filter(item=>item.status==="approved").length;
    const pending=agentRecords.filter(item=>item.status==="pending").length;
    text($("#agents-summary"),`${online} online · ${approved-online} offline · ${pending} awaiting approval`);
    const bind=result.listener;
    text($("#agents-listener"),bind?`Listener: ${bind.host}:${bind.port} (HTTPS)`:"Agent listener is disabled. Set its environment variables on the main server, then restart.");
    $("#agents-invite").disabled=!bind;
    agentCommandHost=bind&&!["0.0.0.0","127.0.0.1"].includes(bind.host)?bind.host:"MAIN_PRIVATE_IP";
    agentCommandPort=bind?.port||48761;
    renderAgentCommands();
    refreshAgentTargets();
    if($("#llm-server-dialog").open&&editorUsesApprovedRuntime()&&
       llmRuntimeState?.target!==editorTarget()&&!llmRuntimeLoadingFor) prepareLlmHostRuntime();
    if(!$("#view-servers").classList.contains("hidden")&&
       !$("#llm-panel-managed").classList.contains("hidden")) renderManagedServers();
  }catch(error){if(token&&token===requestToken) text($("#agents-feedback"),error.message);}
  finally{agentLoading=false;}
}
function initAgents(){
  $("#agents-refresh").addEventListener("click",loadAgents);
  $("#agents-invite").addEventListener("click",async event=>{
    const button=event.currentTarget;
    button.disabled=true;
    clearAgentInvitation();
    try{
      const invitation=await api("/api/agents/invitations",{method:"POST",body:"{}"});
      if(!token) return;
      $("#agent-invitation-code").value=invitation.enrollment_token||invitation.code;
      $("#agent-invitation").hidden=false;
      if(invitation.enrollment_token){
        agentInvitationToken=invitation.enrollment_token;
        renderAgentCommands();
      }else{
        text($("#agents-feedback"),"Automatic trust is unavailable for this TLS setup. Use the legacy --server and --ca arguments, then enter the displayed invitation at the prompt.");
        text($("#agent-command-windows"),".\\.venv\\Scripts\\python.exe agent\\client.py setup --server https://MAIN_PRIVATE_IP:48761 --ca C:\\path\\to\\trusted-ca.crt --name GPU-PC");
        text($("#agent-command-linux"),".venv/bin/python agent/client.py setup --server https://MAIN_PRIVATE_IP:48761 --ca /path/to/trusted-ca.crt --name HomeVault");
      }
      text($("#agent-invitation-expiry"),`${invitation.enrollment_token?"Includes server trust fingerprint · ":"Manual CA trust required for custom certificates · "}one use · expires ${new Date(invitation.expires_at*1000).toLocaleTimeString()}. ${invitation.enrollment_token?"Filled into the commands above. ":""}Leaving this page hides the token.`);
      agentInvitationTimer=setTimeout(clearAgentInvitation,Math.max(0,invitation.expires_at*1000-Date.now()));
    }catch(error){text($("#agents-feedback"),error.message);}
    finally{button.disabled=false;}
  });
  const tabs=[...document.querySelectorAll("[data-agent-os]")];
  const select=selected=>{
    for(const tab of tabs){
      const active=tab===selected;
      tab.setAttribute("aria-selected",String(active));
      tab.tabIndex=active?0:-1;
      $("#agent-guide-"+tab.dataset.agentOs).hidden=!active;
    }
    if(selected.dataset.agentOs==="docker") loadAgentCompose();
  };
  tabs.forEach((tab,index)=>{
    tab.addEventListener("click",()=>select(tab));
    tab.addEventListener("keydown",event=>{
      if(!["ArrowLeft","ArrowRight","Home","End"].includes(event.key)) return;
      event.preventDefault();
      const target=event.key==="Home"?tabs[0]:event.key==="End"?tabs[tabs.length-1]:
        tabs[(index+(event.key==="ArrowRight"?1:tabs.length-1))%tabs.length];
      select(target);target.focus();
    });
  });
  $("#llm-open-agents").addEventListener("click",()=>$("#llm-server-dialog").close());
  setInterval(()=>{
    if(token&&!document.hidden&&
      (!$("#view-agents").classList.contains("hidden")||
       !$("#view-servers").classList.contains("hidden"))) loadAgents();
  },15000);
}
function view(name) {
  if(name!=="agents"){
    clearAgentInvitation();
    agentUiEpoch++;
    agentBusy.clear();
  }
  document.querySelectorAll(".view").forEach(item=>item.classList.toggle("hidden",item.id !== "view-"+name));
  document.querySelectorAll(".nav-item[data-view]").forEach(item=>item.classList.toggle("active",item.dataset.view===name));
  const labels={dashboard:"Overview",projects:"Projects & sessions",models:"Models & tokens",servers:"LLM servers",agents:"Agents",config:"Configuration",changelog:"Changelog"};
  text($("#breadcrumb"),labels[name]||name);
  closeSidebar();
  if(name==="config") configTab(sessionStorage.getItem("stats.config-tab")||"data",false);
  if(name==="servers"){
    const tab=sessionStorage.getItem("stats.llm-tab")||"managed";
    llmTab(tab,false);
    loadManagedServers();
    loadAgents();
    loadServers();
  }
  if(name==="changelog") ensureChangelogFeed();
  if(name==="agents") loadAgents();
  if(name==="dashboard") syncCalendarScroll();
  window.scrollTo({top:0,behavior:"smooth"});
}
function appearance() {
  const root=document.documentElement;
  const savedTheme=localStorage.getItem("stats.theme");
  const savedAccent=localStorage.getItem("stats.accent");
  const snowEnabled=localStorage.getItem("stats.snow")!=="false";
  const theme=["dark","light","amoled"].includes(savedTheme)?savedTheme:"amoled";
  const accent=Object.hasOwn(accents,savedAccent)?savedAccent:"neon-lime";
  root.dataset.theme=theme; root.dataset.accent=accent;
  $("#theme-choice").value=theme;
  $("#snow-effects-enabled").checked=snowEnabled;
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
function suggestedCaOs(agent,platform,touchPoints){
  if (/iPad|iPhone|iPod/i.test(agent) || (platform==="MacIntel" && touchPoints>1)) return "ios";
  if (/Android/i.test(agent)) return "android";
  if (/Windows/i.test(agent)) return "windows";
  if (/Linux/i.test(agent)) return "ubuntu";
  return null; // Only a suggestion: the user can always select any device.
}
function showCaSetupOnLogin(caAvailable,protocol,secureContext){
  return Boolean(caAvailable) && !(protocol==="https:" && secureContext);
}
function initCaOnboarding(){
  const dialog=$("#ca-dialog");
  const tabs=[...dialog.querySelectorAll("[data-ca-os]")];
  const guides=[...dialog.querySelectorAll("[data-ca-guide]")];
  const select=os=>{
    for(const tab of tabs) tab.setAttribute("aria-pressed",String(tab.dataset.caOs===os));
    for(const guide of guides) guide.hidden=guide.dataset.caGuide!==os;
  };
  for(const tab of tabs) tab.addEventListener("click",()=>select(tab.dataset.caOs));
  select(suggestedCaOs(navigator.userAgent,navigator.platform,navigator.maxTouchPoints));
  $("#ca-open").addEventListener("click",()=>dialog.showModal());
  $("#config-ca-open").addEventListener("click",()=>dialog.showModal());
  $("#ca-close").addEventListener("click",()=>dialog.close());
}
document.addEventListener("DOMContentLoaded",async()=>{
  showLoading("Loading interface…", 22);
  ensureChartControls();
  if(window.isSecureContext&&"serviceWorker" in navigator){
    navigator.serviceWorker.register("/static/service-worker.js",{scope:"/"}).catch(()=>{});
  }
  appearance();
  $("#theme-choice").addEventListener("change",event=>{
    document.documentElement.dataset.theme=event.target.value;
    localStorage.setItem("stats.theme",event.target.value);
  });
  $("#snow-effects-enabled").addEventListener("change",event=>{
    const enabled=event.target.checked;
    localStorage.setItem("stats.snow",String(enabled));
    window.dispatchEvent(new CustomEvent("stats:snow-setting",{detail:{enabled}}));
  });
  $("#auth-form").addEventListener("submit",authenticate);
  initCaOnboarding();
  initAgents();
  const trustHelp = $("#trust-help");
  const setTrustHelp = open => {
    trustHelp.setAttribute("aria-expanded",String(open));
    $("#trust-option").classList.toggle("help-open",open);
  };
  trustHelp.addEventListener("click",event=>{
    event.stopPropagation();
    setTrustHelp(trustHelp.getAttribute("aria-expanded") !== "true");
  });
  trustHelp.addEventListener("pointerenter",event=>{if(event.pointerType==="mouse") setTrustHelp(true);});
  $("#trust-option").addEventListener("pointerleave",event=>{if(event.pointerType==="mouse") setTrustHelp(false);});
  document.addEventListener("click",event=>{if(!$("#trust-option").contains(event.target)) setTrustHelp(false);});
  document.addEventListener("keydown",event=>{if(event.key==="Escape") setTrustHelp(false);});
  $("#reveal").addEventListener("click",()=>{
    const input=$("#password");
    input.type=input.type==="password"?"text":"password";
  });
  document.querySelectorAll("[data-view]").forEach(button=>button.addEventListener("click",()=>{
    view(button.dataset.view);
    if(button.dataset.configTarget) configTab(button.dataset.configTarget);
  }));
  // Dashboard stat cards: the tokens value toggles billions/millions; other
  // cards either scroll to a panel or open another dashboard view.
  $("#stat-input").addEventListener("click",toggleProcessedTokensUnit);
  $("#stat-input").addEventListener("keydown",event=>{
    if(event.key==="Enter"||event.key===" "){event.preventDefault();toggleProcessedTokensUnit();}
  });
  document.querySelectorAll(".stat-card[data-scroll-to]").forEach(card=>{
    card.addEventListener("click",()=>{
      const target=$(card.dataset.scrollTo);
      if(target) target.scrollIntoView({behavior:"smooth",block:"start"});
    });
  });
  document.querySelectorAll('.stat-card[role="button"]').forEach(card=>card.addEventListener("keydown",event=>{
    if(event.key==="Enter"||event.key===" "){event.preventDefault();card.click();}
  }));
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
  $("#account-change-password").addEventListener("click",()=>{
    closeAccountPanel();
    $("#password-form").reset();
    text($("#password-error"),"");
    $("#password-dialog").showModal();
    $("#password-current").focus();
  });
  $("#account-signout").addEventListener("click",signOut);
  $("#password-form").addEventListener("submit",submitPasswordChange);
  $("#password-close").addEventListener("click",()=>$("#password-dialog").close());
  $("#password-cancel").addEventListener("click",()=>$("#password-dialog").close());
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
  // Managed llama-server dialog and JSON import.
  $("#create-llm-server").addEventListener("click",()=>openLlmServerDialog());
  $("#llm-server-form").addEventListener("submit",submitLlmServerForm);
  $("#llm-cancel").addEventListener("click",()=>$("#llm-server-dialog").close());
  $("#llm-dialog-close").addEventListener("click",()=>$("#llm-server-dialog").close());
  $("#llm-server-dialog").addEventListener("click",event=>{
    if(event.target===event.currentTarget) event.currentTarget.close();
  });
  $("#llm-advanced-toggle").addEventListener("click",()=>setLlmAdvanced($("#llm-advanced").classList.contains("hidden")));
  $("#llm-model-source").addEventListener("change",setLlmModelSource);
  $("#llm-execution-target").addEventListener("change",switchLlmTarget);
  $("#llm-scan-models").addEventListener("click",scanLocalModels);
  $("#llm-model-directory").addEventListener("change",()=>{
    if(selectedModelPath&&$("#llm-model").value===selectedModelPath) $("#llm-model").value="";
    selectedModelPath="";
    scanLocalModels();
  });
  $("#llm-model-select").addEventListener("change",event=>{
    const model=availableModels.find(item=>item.path===event.target.value);
    if(model){
      selectedModelPath=model.path;
      $("#llm-model").value=model.path;
    }
    populateProjectors(model);
  });
  $("#llm-model").addEventListener("input",()=>{
    selectedModelPath="";
    const model=availableModels.find(item=>item.path===$("#llm-model").value.trim());
    $("#llm-model-select").value=model?.path||"";
    populateProjectors(model);
  });
  $("#llm-browse-model-folder").addEventListener("click",openLlmFolderBrowser);
  $("#llm-folder-close").addEventListener("click",()=>$("#llm-folder-dialog").close());
  $("#llm-folder-cancel").addEventListener("click",()=>$("#llm-folder-dialog").close());
  $("#llm-folder-use").addEventListener("click",chooseLlmFolder);
  $("#llm-folder-open").addEventListener("click",()=>loadLlmFolder($("#llm-folder-path").value.trim()));
  $("#llm-folder-refresh").addEventListener("click",()=>loadLlmFolder($("#llm-folder-path").value.trim()));
  $("#llm-folder-roots").addEventListener("click",()=>loadLlmFolder(""));
  $("#llm-folder-filter").addEventListener("input",renderLlmFolders);
  $("#llm-folder-path").addEventListener("input",invalidateLlmFolderSelection);
  $("#llm-folder-path").addEventListener("keydown",event=>{
    if(event.key==="Enter"){event.preventDefault();loadLlmFolder(event.currentTarget.value.trim());}
  });
  $("#llm-ctx-slider").addEventListener("input",syncLlmCtxFromSlider);
  $("#llm-ctx-exact")?.addEventListener("input",syncLlmCtxFromExact);
  $("#llm-budget-slider").addEventListener("input",()=>updateLlmBudget(true));
  $("#llm-budget").addEventListener("input",()=>updateLlmBudget());
  $("#llm-discover-options")?.addEventListener("click",()=>discoverLlmOptions(true));
  $("#llm-runtime-refresh").addEventListener("click",()=>prepareLlmHostRuntime(true));
  $("#llm-runtime-select").addEventListener("change",()=>{
    const path=$("#llm-runtime-select").value;
    if(llmRuntimeState?.target!==editorTarget()||!llmRuntimeState.paths.includes(path)) return;
    $("#llm-executable").value=path;
    renderLlmRuntime({executables:llmRuntimeState.paths});
    discoverLlmOptions();
  });
  $("#llm-executable").addEventListener("input",()=>{
    llmOptionEpoch++;
    llamaOptionExecutable="";
    llamaOptionCatalog=[];
    $("#llm-discover-options").disabled=false;
    text($("#llm-option-status"),"Executable changed; inspect it again to refresh options.");
    renderLlmOptionBrowser();
  });
  $("#llm-option-filter")?.addEventListener("input",renderLlmOptionBrowser);
  $("#llm-server-form").addEventListener("click",event=>{
    const help=event.target.closest(".llm-help");
    const open=help&&!help.classList.contains("llm-help-open");
    $("#llm-server-form").querySelectorAll(".llm-help-open").forEach(item=>{
      item.classList.remove("llm-help-open");
      item.setAttribute("aria-expanded","false");
    });
    if(help){
      help.classList.toggle("llm-help-open",open);
      help.setAttribute("aria-expanded",String(Boolean(open)));
    }
  });
  $("#llm-add-arg").addEventListener("click",()=>addLlmPairRow($("#llm-extra-args")));
  $("#llm-add-env").addEventListener("click",()=>addLlmPairRow($("#llm-env-vars")));
  $("#import-json-button").addEventListener("click",()=>$("#import-json-file").click());
  $("#llm-kill-all")?.addEventListener("click",openKillAllLlamaDialog);
  const killAllDialog=$("#llm-kill-all-dialog");
  if(killAllDialog){
    $("#llm-kill-ack").addEventListener("change",event=>{
      $("#llm-kill-confirm").disabled=!event.target.checked;
    });
    $("#llm-kill-confirm").addEventListener("click",confirmKillAllLlamaServers);
    $("#llm-kill-cancel").addEventListener("click",()=>killAllDialog.close());
    $("#llm-kill-close").addEventListener("click",()=>killAllDialog.close());
    killAllDialog.addEventListener("click",event=>{
      if(event.target===killAllDialog) killAllDialog.close();
    });
  }
  $("#import-json-file").addEventListener("change",async event=>{
    const file=event.target.files?.[0];
    try { await importServerJson(file); }
    finally { event.target.value=""; } // Allow re-selecting the same file.
  });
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
  if(sessionLostDialog) {
    sessionLostDialog.addEventListener("cancel",event=>event.preventDefault());
    const sessionLostOk=$("#session-lost-ok");
    if(sessionLostOk) sessionLostOk.addEventListener("click",()=>sessionLostDialog.close());
    sessionLostDialog.addEventListener("close",()=>{sessionLostDialogOpen=false;});
  }
  $("#update-now").addEventListener("click",installUpdate);
  $("#install-update").addEventListener("click",installUpdate);
  $("#check-updates-now").addEventListener("click",()=>checkForUpdates({manual:true}));
  $("#service-restart").addEventListener("click",()=>serviceControl("restart"));
  $("#service-shutdown").addEventListener("click",()=>serviceControl("shutdown"));
  document.querySelectorAll("[data-llm-tab]").forEach(button=>{
    button.addEventListener("click",()=>llmTab(button.dataset.llmTab));
    button.addEventListener("keydown",event=>{
      if(!["ArrowLeft","ArrowRight","Home","End"].includes(event.key)) return;
      event.preventDefault();
      const tabs=[...document.querySelectorAll("[data-llm-tab]")];
      const index=tabs.indexOf(button);
      const next=event.key==="Home"?0:event.key==="End"?tabs.length-1:
        (index+(event.key==="ArrowRight"?1:tabs.length-1))%tabs.length;
      tabs[next].focus();
      llmTab(tabs[next].dataset.llmTab);
    });
  });
  document.querySelectorAll("[data-config-tab]").forEach(button=>{
    button.addEventListener("click",()=>configTab(button.dataset.configTab));
    button.addEventListener("keydown",event=>{
      if(!["ArrowLeft","ArrowRight","Home","End"].includes(event.key)) return;
      event.preventDefault();
      const tabs=[...document.querySelectorAll("[data-config-tab]")];
      const index=tabs.indexOf(button);
      const next=event.key==="Home"?0:event.key==="End"?tabs.length-1:
        (index+(event.key==="ArrowRight"?1:tabs.length-1))%tabs.length;
      tabs[next].focus();
      configTab(tabs[next].dataset.configTab);
    });
  });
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
    if(token && !$("#view-servers").classList.contains("hidden")){
      if(!$("#llm-panel-monitoring").classList.contains("hidden")&&!checkingServers) loadServers();
      if(!$("#llm-panel-managed").classList.contains("hidden")) loadManagedServers();
    }
  },60_000);
  window.setInterval(()=>{if(token) loadLlmMetrics();},1_000);
  $("#add-server").addEventListener("click",()=>serverField());
  $("#save-config").addEventListener("click",saveConfig);
  $("#site-access-host").addEventListener("change",event=>
    text($("#site-access-advice"),siteAccessAdvice(event.target.value)));
  $("#site-access-refresh").addEventListener("click",loadSiteAccess);
  $("#site-access-save").addEventListener("click",reviewSiteAccess);
  $("#site-access-cancel").addEventListener("click",()=>$("#site-access-confirm").close());
  $("#site-access-confirm-save").addEventListener("click",confirmSiteAccess);
  $("#site-access-later").addEventListener("click",()=>{
    $("#site-access-restart").close();
    text($("#site-access-status"),"Saved. It will take effect the next time the server starts.");
  });
  $("#site-access-restart-now").addEventListener("click",restartAfterSiteAccess);
  $("#save-llm-manager").addEventListener("click",saveLlmManager);
  $("#llm-manager-mode").addEventListener("change",updateLlmManagerHelp);
  $("#logout").addEventListener("click",signOut);
  // Continue a stored per-tab session so a reload — or a server update or
  // restart — never forces a sign-in. Anything the server rejects (expired,
  // reset, unknown) is reported by expireSession(); network errors fall back
  // to the sign-in page.
  if (await restoreStoredSession()) {
    loadingStage("Restoring encrypted session…", 48);
    try {
      loadingStage("Loading workspace…", 72);
      await unlockDashboard();
    } catch (_) {
      if (token) {
        lockTab();
        $("#auth-error").textContent = "The dashboard is unreachable. Please try again.";
      }
    }
  }
  loadingStage("Checking workspace status…", 90);
  try {
    const status=await api("/api/status");
    text($("#app-version"),status.version);
    const supervisorVersionNode=$("#supervisor-version");
    if(supervisorVersionNode) text(supervisorVersionNode,status.supervisor_version||"unknown");
    serverVersion=status.version;
    setupMode=!status.setup;
    recoveryMode=Boolean(status.recovery);
    $("#ca-open").classList.toggle("hidden",
      !showCaSetupOnLogin(status.ca_available,window.location.protocol,window.isSecureContext));
    $("#config-ca-open").classList.toggle("hidden",!status.ca_available);
    $("#config-ca-unavailable").classList.toggle("hidden",Boolean(status.ca_available));
    text($("#ca-fingerprint"),status.ca_fingerprint?
      status.ca_fingerprint.match(/.{2}/g).join(":").toUpperCase():"Unavailable");
    $("#trust-option").classList.toggle("hidden",setupMode || recoveryMode);
    $("#recovery-group").classList.toggle("hidden",!recoveryMode);
    $("#recovery-code").required=recoveryMode;
    $("#auth-title").textContent=recoveryMode?"Restore access.":setupMode?"Make it yours.":"Welcome back.";
    $("#auth-subtitle").textContent=recoveryMode?
      "Choose a new username and password. Enter the one-time code from the local recovery file to preserve your settings.":
      setupMode?"Create the owner account for this private workspace. Use a long, unique password.":
      "Sign in to your private dashboard. This tab is a fresh session.";
    $("#auth-submit").firstElementChild.textContent=recoveryMode?"Restore workspace":setupMode?"Create workspace":"Unlock dashboard";
    if (!token && !setupMode && !recoveryMode) await restoreTrustedDevice();
  } catch (error) { $("#auth-error").textContent=error.message; }
  await finishLoading({waitForPage:true});
});
