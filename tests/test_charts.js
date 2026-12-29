"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const {TextEncoder} = require("node:util");

const context = vm.createContext({document:{addEventListener(){}}, TextEncoder, Intl});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/js/site.js"),"utf8"),context);
const run = code => vm.runInContext(code,context);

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

assert.equal(run("latencyX(10,10,20,48,782)"),48);
assert.equal(run("latencyX(20,10,20,48,782)"),782);
assert.equal(run("latencyX(10,10,10,48,782)"),415);
assert.equal(run("latencySamples([{at:1},{at:90000000},{at:80000000}],90000000).length"),2);
assert.equal(run("latencySamples([{at:90000000},{at:80000000}],90000000)[0].at"),80000000);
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
console.log("Chart logic tests passed");
