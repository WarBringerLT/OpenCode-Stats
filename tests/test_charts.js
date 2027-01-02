"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const {TextEncoder} = require("node:util");

const context = vm.createContext({document:{addEventListener(){}}, TextEncoder, Intl});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/js/site.js"),"utf8"),context);
const run = code => vm.runInContext(code,context);

assert.equal(run('suggestedCaOs("Mozilla/5.0 (Linux; Android 16)","Linux",5)'),"android");
assert.equal(run('suggestedCaOs("Mozilla/5.0 (iPhone; CPU iPhone OS)","iPhone",5)'),"ios");
assert.equal(run('suggestedCaOs("Mozilla/5.0 (Macintosh)","MacIntel",5)'),"ios");
assert.equal(run('suggestedCaOs("Mozilla/5.0 (Windows NT 10.0)","Win32",0)'),"windows");
assert.equal(run('suggestedCaOs("Mozilla/5.0 (X11; Linux x86_64)","Linux",0)'),"ubuntu");
assert.equal(run('suggestedCaOs("Unknown","Unknown",0)'),null);
assert.equal(run('showCaSetupOnLogin(true,"https:",true)'),false);
assert.equal(run('showCaSetupOnLogin(true,"https:",false)'),true);
assert.equal(run('showCaSetupOnLogin(true,"http:",true)'),true);
assert.equal(run('showCaSetupOnLogin(false,"https:",false)'),false);
assert.equal(run('agentStatusLabel({status:"approved",online:true})'),"Online");
assert.equal(run('agentStatusLabel({status:"approved",online:false})'),"Offline");
assert.equal(run('agentStatusLabel({status:"pending",online:false})'),"pending");
assert.equal(run('managedHostedOn({})'),"Hosted on: This Machine");
assert.equal(run('managedHostedOn({execution_target:"local"})'),"Hosted on: This Machine");
assert.equal(run('managedHostedOn({execution_target:"agent",hosted_on:"192.168.1.50"})'),"Hosted on: 192.168.1.50");
assert.equal(run('managedHostedOn({execution_target:null})'),"Hosted on: Unavailable agent");
assert.equal(run('managedIsLocal({execution_target:null})'),false);

assert.equal(run("compactGrowing(1000000000)"),"1.00000B");
assert.equal(run("compactGrowing(1000000000000)"),"1.00000T");
assert.equal(run("compactGrowing(999000000)"),"999M");
assert.equal(run("compactGrowing(0)"),"0");

// Tokens-processed stat: billions mode shows two decimals plus " Billion";
// millions mode shows two decimals plus only the "M" suffix.
assert.equal(run("formatProcessedTokens(12345678901)"),"12.35 Billion");
assert.equal(run("formatProcessedTokens(12345678901,'M')"),"12,345.68M");
assert.equal(run("formatProcessedTokens(999000000)"),"1.00 Billion");
assert.equal(run("formatProcessedTokens(999000000,'M')"),"999.00M");
assert.equal(run("formatProcessedTokens(0)"),"0.00 Billion");
assert.equal(run("formatProcessedTokens(0,'M')"),"0.00M");
assert.equal(JSON.stringify(run("processedTokensParts(12345678901)")),'{"amount":"12.35","unit":" Billion"}');
assert.equal(run('llmSpeedText("Prompt processing",442.09,{active_requests:1})'),
             "Prompt processing 442.1 tok/s");
assert.equal(run('llmSpeedText("Generation",0,{active_requests:1})'),
             "Generation · waiting for timing");
assert.equal(run('llmSpeedText("Generation",33.57,{active_requests:1})'),
             "Generation 33.6 tok/s");
assert.equal(run('latestLlmSpeed("managed-a","Prompt processing",170.3)'),170.3);
assert.equal(run('latestLlmSpeed("managed-a","Prompt processing",0)'),170.3);
assert.equal(run('latestLlmSpeed("managed-a","Prompt processing",undefined)'),170.3);
assert.equal(run('latestLlmSpeed("managed-b","Prompt processing",undefined)'),null);
const parsedLiveTiming=run(`parseManagedTiming([
  "125.06.745.338 I slot print_timing: id 0 | task 95981 | prompt processing, n_tokens = 12288, progress = 0.75, t = 69.82 s / 175.98 tokens per second",
  "125.06.746.100 I slot print_timing: id 0 | task 95981 | n_gen = 25, tg = 22.41 t/s, tg_3s = 22.41 t/s"
])`);
assert.equal(parsedLiveTiming.pp_tps,175.98);
assert.equal(parsedLiveTiming.tg_tps,22.41);
assert.equal(run('managedHasTiming({values:{pp_tps:175.98}})'),true);
run(`managedServers=[];
var liveTimingServer={id:"live-test",metrics:{values:{requests_processing:1}}};
updateManagedTiming(liveTimingServer,[
  "125.06.745.338 I slot print_timing: id 0 | task 95981 | prompt processing, n_tokens = 12288, progress = 0.75, t = 69.82 s / 175.98 tokens per second"
]);`);
assert.equal(run('liveTimingServer.metrics.values.pp_tps'),175.98);
run('updateManagedTiming(liveTimingServer,[])');
assert.equal(run('liveTimingServer.metrics.values.pp_tps'),175.98);
const finishLine="43.37.921.293 I slot release: id 0 | task 420198 | stop processing: n_tokens = 98357";
assert.equal(run(`parseManagedTiming([
  "125.06.745.338 I slot print_timing: prompt processing, n_tokens = 12288, progress = 0.75, t = 69.82 s / 175.98 tokens per second",
  "125.06.746.100 I slot print_timing: n_gen = 25, tg = 22.41 t/s",
  ${JSON.stringify(finishLine)}
]).finished`),true);
run(`updateManagedTiming(liveTimingServer,[${JSON.stringify(finishLine)}])`);
assert.equal(run('liveTimingServer.timing_finished'),true);
assert.equal(run('liveTimingServer.metrics.values.pp_tps'),undefined);
assert.equal(run('liveTimingServer.metrics.values.tg_tps'),undefined);
assert.equal(run('latestLlmSpeed("live-test","Prompt processing",undefined)'),null);
assert.equal(run(`parseManagedTiming([
  ${JSON.stringify(finishLine)},
  "43.37.922.293 I slot print_timing: n_gen = 25, tg = 22.41 t/s"
]).finished`),true);
run('updateManagedTiming(liveTimingServer,[])');
assert.equal(run('liveTimingServer.timing_finished'),true);
run(`updateManagedTiming(liveTimingServer,[
  ${JSON.stringify(finishLine)},
  "43.38.001.293 I slot launch_slot_: id 0 | task 420199",
  "43.38.002.293 I slot print_timing: n_gen = 25, tg = 33.41 t/s"
])`);
assert.equal(run('liveTimingServer.timing_finished'),false);
assert.equal(run('liveTimingServer.metrics.values.tg_tps'),33.41);
assert.equal(run('liveTimingServer.metrics.values.pp_tps'),undefined);
assert.equal(run('hasManagedOutputTargets()'),false);
run('managedServers=[{enabled:true,desired_running:true,status:"stopped"}]');
assert.equal(run('hasManagedOutputTargets()'),false);
run('managedServers=[{enabled:true,desired_running:true,status:"running"}]');
assert.equal(run('hasManagedOutputTargets()'),true);

// Unstacked log10 trend scale: ceiling is the next power of ten above the
// largest individual visible value; floor is the decade of the smallest
// positive value; decades is the number of gridline steps between them.
assert.equal(run("trendScale([{input:800000}],{input:true}).ceiling"),1000000);
assert.equal(run("trendScale([{input:800000}],{input:true}).floor"),100000);
assert.equal(run("trendScale([{input:800000}],{input:true}).decades"),1);
assert.equal(run("trendScale([{input:100000,output:800000,cache:100000}],{input:true,output:true,cache:true}).ceiling"),1000000);
assert.equal(run("trendScale([{input:100000,output:800000,cache:100000}],{input:false,output:true,cache:false}).ceiling"),1000000);
// Hidden series never influence the scale.
assert.equal(run("trendScale([{input:90000000,output:1,cache:1}],{input:false,output:true,cache:true}).ceiling"),10);
// Edge cases: empty data, all-zero days, exact powers of ten.
assert.equal(run("trendScale([],{input:true}).ceiling"),10);
assert.equal(run("trendScale([],{input:true}).floor"),1);
assert.equal(run("trendScale([{input:0,output:0,cache:0}],{input:true,output:true,cache:true}).decades"),1);
assert.equal(run("trendScale([{input:1000000}],{input:true}).ceiling"),10000000);
// Real 90-day data snapshot (2026-12-17): floor 1M decade, ceiling 100M.
assert.equal(run("trendScale([{input:2204855,output:1102915,cache:60123460}],{input:true,output:true,cache:true}).floor"),1000000);
assert.equal(run("trendScale([{input:2204855,output:1102915,cache:60123460}],{input:true,output:true,cache:true}).ceiling"),100000000);
assert.equal(run("trendScale([{input:2204855,output:1102915,cache:60123460}],{input:true,output:true,cache:true}).decades"),2);
// The ceiling is always strictly above the plotted maximum.
assert.ok(run("trendScale([{input:3916109,output:1680795,cache:104536655}],{input:true,output:true,cache:true}).ceiling") > 104536655);
assert.equal(run("toggleTrend('cache')"),true);
assert.equal(run("toggleTrend('input')"),true);
assert.equal(run("toggleTrend('output')"),false);
assert.equal(run("trendVisible.output"),true);
assert.equal(run("toggleTrend('cache')"),true);
assert.equal(run("trendVisible.cache"),true);

// Momentum window: the last 90 days normally; when the source holds fewer days
// it starts at the earliest available day so the chart width is never wasted.
const todayArg = 'new Date("2026-12-29T12:00:00Z")';
const trendDatesOf = daily => run(`trendDates(${JSON.stringify(daily)}, ${todayArg})`);
assert.equal(trendDatesOf([]).length, 90);
assert.equal(trendDatesOf([])[0], "2026-10-01");
assert.equal(trendDatesOf([])[89], "2026-12-29");
// Short history: the window starts at the first data point, not 90 days ago.
assert.equal(trendDatesOf([{day:"2026-12-25",input:1},{day:"2026-12-27",input:2}])[0], "2026-12-25");
assert.equal(trendDatesOf([{day:"2026-12-25",input:1},{day:"2026-12-27",input:2}]).length, 5);
// Unsorted input still anchors on the earliest day.
assert.equal(trendDatesOf([{day:"2026-12-28"},{day:"2026-12-20"}])[0], "2026-12-20");
// History older than 90 days keeps the standard window.
assert.equal(trendDatesOf([{day:"2026-01-05",input:1}])[0], "2026-10-01");
assert.equal(trendDatesOf([{day:"2026-01-05",input:1}]).length, 90);
// A single day is valid; invalid day strings are ignored.
assert.equal(trendDatesOf([{day:"2026-12-29",input:1}]).length, 1);
assert.equal(trendDatesOf([{day:"not-a-date"}])[0], "2026-10-01");
assert.equal(JSON.stringify(run("trendMarkers(90)")),"[18,36,53,71]");
assert.equal(JSON.stringify(run("trendMarkers(18)")),"[3,7,10,14]");
assert.equal(JSON.stringify(run("trendMarkers(1)")),"[]");
assert.equal(JSON.stringify(run("trendMarkers(5)")),"[1,2,3]");

assert.equal(run("latencyX(10,10,20,48,782)"),48);
assert.equal(run("latencyX(20,10,20,48,782)"),782);
assert.equal(run("latencyX(10,10,10,48,782)"),415);
assert.equal(run("latencySamples([{at:1},{at:90000000},{at:80000000}],90000000).length"),2);
assert.equal(run("latencySamples([{at:90000000},{at:80000000}],90000000)[0].at"),80000000);
assert.equal(run("latencyTime(new Date(2026,0,1,9,5).getTime())"),"09:05");
assert.equal(run("latencyTime(new Date(2026,0,1,23,59).getTime())"),"23:59");
assert.equal(run("latencyMobileTicks(0,0).length"),0);
assert.equal(JSON.stringify(run("latencyMobileTicks(0,8000).map(t=>t.fraction)")),
  "[0.125,0.25,0.375,0.625,0.75,0.875]");
assert.equal(run("latencyFollowLatest({dataset:{server:'a'},scrollLeft:700,scrollWidth:1000,clientWidth:300},'a')"),true);
assert.equal(run("latencyFollowLatest({dataset:{server:'a'},scrollLeft:450,scrollWidth:1000,clientWidth:300},'a')"),false);
assert.equal(run("latencyFollowLatest({dataset:{server:'a'},scrollLeft:450,scrollWidth:1000,clientWidth:300},'b')"),true);
// Missing responses hold the prior measured value; the next actual response resumes normally.
const latencyHistory=[
  {at:1,status:200,latency_ms:95},{at:2,status:null,latency_ms:2000},
  {at:3,status:null,latency_ms:2000},{at:4,status:200,latency_ms:110}
];
assert.equal(JSON.stringify(run(`latencyPlot(${JSON.stringify(latencyHistory)}).map(s=>s.plot_ms)`)),"[95,95,95,110]");
assert.equal(JSON.stringify(run("latencyPlot([{status:null,latency_ms:2000},{status:503,latency_ms:80}]).map(s=>s.plot_ms)")),"[80,80]");
assert.equal(JSON.stringify(run("latencyPlot([{status:null,latency_ms:2000},{status:null,latency_ms:2000}]).map(s=>s.plot_ms)")),"[0,0]");
assert.equal(run(`latencyScale(${JSON.stringify(latencyHistory)}).position(102.5)`),.5);
assert.equal(JSON.stringify(run(`latencyScale(${JSON.stringify(latencyHistory)}).ticks.map(t=>t.label)`)),
  '["90ms","103ms","115ms"]');
// Typical response times sit around the middle, while a rare spike still remains visible.
const centeredHistory=Array.from({length:40},(_,i)=>({status:200,latency_ms:95+i%11}));
centeredHistory.push({status:200,latency_ms:1500},{status:null,latency_ms:2000});
assert.equal(run(`latencyScale(${JSON.stringify(centeredHistory)}).position(${centeredHistory.slice(0,-2).reduce((sum,s)=>sum+s.latency_ms,1500)/41})`),.5);
assert.ok(run(`latencyScale(${JSON.stringify(centeredHistory)}).position(100)`) > .2);
assert.ok(run(`latencyScale(${JSON.stringify(centeredHistory)}).position(1500)`) < 1);
assert.ok(run(`latencyScale(${JSON.stringify(centeredHistory)}).position(1500)`) > .9);
assert.equal(JSON.stringify(run("latencyScale([{status:null,latency_ms:2000}]).ticks.map(t=>t.label)")),
  '["0ms","10ms","100ms"]');
// Nearest-sample lookup drives the latency chart's hover/pinned tooltip.
assert.equal(run("nearestSample([{at:10},{at:50},{at:90}],46).at"),50);
assert.equal(run("nearestSample([{at:10},{at:50},{at:90}],40).at"),50);
assert.equal(run("nearestSample([{at:10},{at:50},{at:90}],5).at"),10);
assert.equal(run("nearestSample([{at:10},{at:50},{at:90}],500).at"),90);
assert.equal(run("nearestSample([],5)"),null);
// Latency line/dot colors follow the health state, matching the legend swatches.
assert.equal(run("latencyColor('good')"),"var(--accent)");
assert.equal(run("latencyColor('warn')"),"#eab95d");
assert.equal(run("latencyColor('bad')"),"#f06b70");
assert.equal(run("serverResponseValue(null)"),"—");
assert.equal(run("serverResponseValue({status:null,latency_ms:2000,_timed_out:true})"),"Unavailable");
assert.equal(run("serverResponseValue({status:null,latency_ms:25,_timed_out:false})"),"Unavailable");
assert.equal(run("serverResponseValue({status:200,latency_ms:2000,_timed_out:true})"),"Unavailable");
assert.equal(run("serverResponseValue({status:200,latency_ms:104,_timed_out:false})"),"104 ms");
assert.equal(run("serverResponseValue({status:503,latency_ms:55,_timed_out:false})"),"55 ms");
assert.equal(run("changelogKind('Fix: handle empty release notes')"),"fixed");
assert.equal(run("changelogKind('feat: add weekly summary')"),"added");
assert.equal(run("changelogKind('Remove deprecated setting')"),"removed");
assert.equal(run("changelogKind('Improve dashboard spacing')"),"changed");

// DB read-liveness thresholds: good <= interval+3s, warn <= 3*interval+3s, bad beyond.
assert.equal(run("dbHealth(0,60)"),"good");
assert.equal(run("dbHealth(63000,60)"),"good");
assert.equal(run("dbHealth(63001,60)"),"warn");
assert.equal(run("dbHealth(183000,60)"),"warn");
assert.equal(run("dbHealth(183001,60)"),"bad");
assert.equal(run("dbHealth(18000,15)"),"good");
assert.equal(run("dbHealth(18001,15)"),"warn");
assert.equal(run("dbHealth(48001,15)"),"bad");

// Bare URLs in release notes (GitHub's "**Full Changelog**:" line) become
// clickable links; trailing sentence punctuation is trimmed, anything else is null.
assert.equal(run("releaseInlineUrl('https://github.com/a/b/compare/v1.2.6...v1.2.7')"),
  "https://github.com/a/b/compare/v1.2.6...v1.2.7");
assert.equal(run("releaseInlineUrl('https://example.com/page.')"),"https://example.com/page");
assert.equal(run("releaseInlineUrl('http://example.com/a,')"),"http://example.com/a");
assert.equal(run("releaseInlineUrl('**Full Changelog**:')"),null);
assert.equal(run("releaseInlineUrl('ftp://example.com')"),null);
assert.equal(run("releaseInlineUrl('see https://example.com for more')"),null);
assert.equal(run("releaseInlineUrl('')"),null);

// Feed cards hide GitHub's generated compare line and link from the selected
// older release to the newest published release, including across feed pages.
const oldNotes = "## What's Changed\n\n- Fix display\n\n**Full Changelog**: https://github.com/WarBringerLT/OpenCode-Stats/compare/v1.2.6...v1.2.7";
assert.equal(run(`changelogCardNotes(${JSON.stringify(oldNotes)}).notes`), "## What's Changed\n\n- Fix display");
assert.equal(run(`changelogCardCompare('v1.2.6', 'v1.3.0', changelogCardNotes(${JSON.stringify(oldNotes)}).originalCompare)`),
  "https://github.com/WarBringerLT/OpenCode-Stats/compare/v1.2.6...v1.3.0");
assert.equal(run("changelogCardCompare('v1.3.0', 'v1.3.0', 'https://github.com/WarBringerLT/OpenCode-Stats/compare/v1.2.9...v1.3.0')"),
  "https://github.com/WarBringerLT/OpenCode-Stats/compare/v1.2.9...v1.3.0");
assert.equal(run("changelogCardCompare('v1.2.5', 'v1.3.0', '')"),
  "https://github.com/WarBringerLT/OpenCode-Stats/compare/v1.2.5...v1.3.0");
assert.equal(run("changelogCardCompare('v1.2.5/evil', 'v1.3.0', '')"), "");
assert.equal(run(`changelogCardNotes(${JSON.stringify("**Full Changelog**: https://example.com/compare/a...b")}).notes`),
  "**Full Changelog**: https://example.com/compare/a...b");

// The rendered older card exposes the labelled cumulative compare link, not
// the raw GitHub-generated line from its notes.
context.document.createElement = tag => ({
  tag, children: [], append(...nodes) { this.children.push(...nodes); },
  setAttribute() {}, removeAttribute() {}
});
context.document.createDocumentFragment = () => ({
  children: [], append(...nodes) { this.children.push(...nodes); }
});
context.document.createTextNode = text => ({textContent:text});
run("changelogLatestTag = 'v1.3.0'");
const card = run(`changelogReleaseCard({
  tag:'v1.2.6', body:${JSON.stringify("Fixed display\n\n**Full Changelog**: https://github.com/WarBringerLT/OpenCode-Stats/compare/v1.2.5...v1.2.6")}
})`);
assert.equal(card.children[1].children[0].children[0].children[0].textContent, "Fixed display");
assert.equal(card.children[1].children[1].textContent, "View changes on GitHub");
assert.equal(card.children[1].children[1].href,
  "https://github.com/WarBringerLT/OpenCode-Stats/compare/v1.2.6...v1.3.0");

// Enrollment preview never enables a remote execution target. Untrusted names
// and IP metadata must remain text, never HTML.
const originalQuery=context.document.querySelector;
const originalCreate=context.document.createElement;
const agentSelect={children:[],append(node){this.children.push(node);},
  replaceChildren(...nodes){this.children=[...nodes];}};
context.document.createElement=tag=>({
  tag,children:[],append(...nodes){this.children.push(...nodes);},addEventListener(){},
  set innerHTML(_){throw Error("Agent metadata must not be parsed as HTML");}
});
context.document.querySelector=selector=>selector==="#llm-execution-target"?agentSelect:null;
run(`agentRecords=[
  {id:"approved",name:"<img src=x onerror=alert(1)>",ip:"192.168.1.50",status:"approved"},
  {id:"pending",name:"Pending",ip:"192.168.1.51",status:"pending"}
];refreshAgentTargets();`);
assert.equal(agentSelect.value,"local");
assert.equal(agentSelect.children.length,3);
assert.equal(agentSelect.children[0].textContent,"This Machine");
assert.equal(Boolean(agentSelect.children[0].disabled),false);
assert.equal(agentSelect.children[1].disabled,true);
assert.match(agentSelect.children[1].textContent,/<img src=x onerror=alert\(1\)>/);
assert.equal(agentSelect.children[2].textContent,"(+) Add agent in Agents dashboard");
assert.equal(agentSelect.children[2].disabled,true);
const agentCard=run(`renderAgentCard({
  id:"fingerprint",name:"<script>not HTML</script>",ip:"192.168.1.50",
  platform:"linux",version:"0.1.0",status:"pending",online:false
})`);
assert.equal(agentCard.children[1].textContent,"<script>not HTML</script>");
assert.equal(agentCard.children.at(-1).children.length,3);
const invitationInput={value:"one-use-code"};
const invitationBox={hidden:false};
const windowsCommand={};
const linuxCommand={};
const originalTimeout=context.clearTimeout;
context.clearTimeout=()=>{};
context.document.querySelector=selector=>selector==="#agent-invitation-code"?invitationInput:
  selector==="#agent-invitation"?invitationBox:
  selector==="#agent-command-windows"?windowsCommand:
  selector==="#agent-command-linux"?linuxCommand:null;
run('agentInvitationToken="os1.synthetic.token"');
run("clearAgentInvitation()");
assert.equal(invitationInput.value,"");
assert.equal(invitationBox.hidden,true);
// Clearing the invitation also removes the embedded token from the commands.
assert.equal(run("agentInvitationToken"),"");
assert.match(windowsCommand.textContent,/TOKEN_FROM_BELOW/);
assert.match(linuxCommand.textContent,/TOKEN_FROM_BELOW/);
assert.doesNotMatch(windowsCommand.textContent,/os1\.synthetic\.token/);
context.clearTimeout=originalTimeout;
context.document.querySelector=originalQuery;
context.document.createElement=originalCreate;
run("agentRecords=[]");

// Personalised 31-day recap: UTC window [today-30, today], inclusive.
const factsToday = 'new Date("2026-12-29T00:00:00Z")';
const factsOf = (daily, calendar) => run(`calendarFacts(${JSON.stringify(daily)}, ${JSON.stringify(calendar)}, ${factsToday})`);
const emptyFacts = factsOf([], []);
assert.equal(emptyFacts.input, 0);
assert.equal(emptyFacts.sessions, 0);
assert.equal(emptyFacts.days, 0);
assert.equal(emptyFacts.busiest, null);
const windowDaily = [
  {day:"2026-12-29",input:100,output:50,cache:7,messages:4},   // today
  {day:"2026-11-29",input:200,output:100,cache:3,messages:6},  // exactly 30 days back: inside
  {day:"2026-11-28",input:999,output:999,cache:999,messages:99}, // 31 days back: outside
];
const windowCalendar = [
  {date:"2026-12-29",count:2},
  {date:"2026-12-20",count:5},
  {date:"2026-11-29",count:1},
  {date:"2026-11-28",count:42},
];
const facts = factsOf(windowDaily, windowCalendar);
assert.equal(facts.input, 300);
assert.equal(facts.output, 150);
assert.equal(facts.cache, 10);
assert.equal(facts.messages, 10);
assert.equal(facts.sessions, 8);
assert.equal(facts.activeDays, 3);
assert.equal(facts.days, 3);
assert.equal(JSON.stringify(facts.busiest), JSON.stringify({date:"2026-12-20", count:5}));
// Configuration uses the same keyboard-ready tab contract as LLM servers.
const configTabs = ["data","connectivity","access","appearance","maintenance"].map(name=>({
  dataset:{configTab:name}, attributes:{},
  setAttribute(key,value){this.attributes[key]=value;}
}));
const configPanels = Object.fromEntries(configTabs.map(tab=>[
  "#config-panel-"+tab.dataset.configTab,
  {classList:{hidden:true,toggle(_,hidden){this.hidden=hidden;}}}
]));
context.document.querySelectorAll = () => configTabs;
const configActions={classList:{hidden:false,toggle(_,hidden){this.hidden=hidden;}}};
context.document.querySelector = selector => selector==="#config-general-actions"?configActions:configPanels[selector];
context.sessionStorage = {setItem(key,value){this[key]=value;}};
assert.ok(run('siteAccessAdvice("0.0.0.0")').includes("port forwarding"));
assert.ok(run('siteAccessAdvice("127.0.0.1")').includes("only this computer"));
run('configTab("connectivity")');
assert.equal(configTabs[1].attributes["aria-selected"],"true");
assert.equal(configTabs[1].tabIndex,0);
assert.equal(configTabs[0].tabIndex,-1);
assert.equal(configPanels["#config-panel-connectivity"].classList.hidden,false);
assert.equal(configPanels["#config-panel-data"].classList.hidden,true);
assert.equal(context.sessionStorage["stats.config-tab"],"connectivity");
run('configTab("access")');
assert.equal(configActions.classList.hidden,true);
run('configTab("appearance")');
assert.equal(configActions.classList.hidden,false);
run('configTab("unknown",false)');
assert.equal(configTabs[0].attributes["aria-selected"],"true");
assert.equal(context.sessionStorage["stats.config-tab"],"appearance");
// The tokens-processed click toggle flips the display scale; painting is a
// no-op when the stat element is absent.
run('processedTokensUnit="B"; lastProcessedTokens=0;');
run("toggleProcessedTokensUnit()");
assert.equal(run("processedTokensUnit"),"M");
run("toggleProcessedTokensUnit()");
assert.equal(run("processedTokensUnit"),"B");
// The managed console scrolls to the latest initial log and preserves a
// deliberate scroll-up position during later refreshes.
const consoleChildren=[];
const consoleMount={
  children:consoleChildren,
  clientHeight:60,
  scrollTop:0,
  get scrollHeight(){return consoleChildren.length*20;},
  get lastElementChild(){return consoleChildren.at(-1)||null;},
  append(fragment){consoleChildren.push(...fragment.children);}
};
const consoleDocument={
  addEventListener(){},
  querySelector(selector){return selector==="#console-lines"?consoleMount:null;},
  createElement(){return {
    dataset:{},children:[],append(...nodes){this.children.push(...nodes);},
    remove(){const index=consoleChildren.indexOf(this);if(index>=0)consoleChildren.splice(index,1);}
  };},
  createDocumentFragment(){return {children:[],append(node){this.children.push(node);}};}
};
const consoleContext=vm.createContext({
  document:consoleDocument,
  window:{opener:null,addEventListener(){},requestAnimationFrame(callback){callback();}},
  location:{search:"?server=test"},
  URLSearchParams,
  TextEncoder,
  Intl
});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/js/llm-console.js"),"utf8"),consoleContext);
assert.match(vm.runInContext('parseConsoleLine("54.57.858.138 I slot print_timing: id 0 | task 42019 | n_gen = 2181, tg = 24.59 t/s, tg_3s = 24.83 t/s").summary',consoleContext),
             /Generation · 24\.59 tok\/s · 3s avg 24\.83 · 2,181 tokens/);
assert.match(vm.runInContext('parseConsoleLine("43.37.918.599 I slot print_timing: id 0 | task 39472 | prompt eval time = 1438.35 ms / 53 tokens (27.14 ms per token, 36.85 tokens per second)").summary',consoleContext),
             /Prompt processing · 36\.85 tok\/s · 53 tokens · 1,438\.35 ms/);
vm.runInContext(`renderLogs(${JSON.stringify(Array.from({length:20},(_,index)=>`line ${index}`))})`,consoleContext);
assert.equal(consoleMount.scrollTop,consoleMount.scrollHeight);
consoleMount.scrollTop=0;
vm.runInContext('renderLogs([...priorLines,"latest line"])',consoleContext);
assert.equal(consoleMount.scrollTop,0);
console.log("Chart, console, and configuration logic tests passed");
