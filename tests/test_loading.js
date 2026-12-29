"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {TextEncoder} = require("node:util");

const message = {textContent:""};
const fill = {style:{width:""}};
const track = {value:null,setAttribute(name,value){this.value=value;}};
const classes = new Set();
const screen = {hidden:false,classList:{
  add(value){classes.add(value);},
  remove(value){classes.delete(value);}
}};
const nodes = {"#loading-message":message,"#loading-fill":fill,
  ".loading-track":track,"#loading-screen":screen};
const timers = [];
let onLoad;
let now = 100;
const document = {
  readyState:"loading",
  querySelector(selector){return nodes[selector];},
  addEventListener(){}
};
const context = vm.createContext({
  document, TextEncoder, Intl, performance:{now:()=>now},
  window:{addEventListener(name,callback){if(name==="load") onLoad=callback;}},
  setTimeout(callback,delay){timers.push({callback,delay});}
});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/js/site.js"),"utf8"),context);
const run = code => vm.runInContext(code,context);
const tick = async () => {
  const timer = timers.shift();
  assert.ok(timer,"expected a pending timer");
  now += timer.delay;
  timer.callback();
  await Promise.resolve();
  return timer.delay;
};

(async()=>{
  run('showLoading("Loading interface…",22)');
  assert.equal(message.textContent,"Loading interface…");
  assert.equal(fill.style.width,"22%");
  assert.equal(track.value,"22");
  const initial = run("finishLoading({waitForPage:true})");
  assert.equal(timers.length,0,"the screen waits for the window load event");
  document.readyState="complete";
  onLoad();
  await Promise.resolve();
  assert.equal(await tick(),850,"minimum display plus post-load hold");
  assert.equal(message.textContent,"Interface ready");
  assert.equal(track.value,"100");
  assert.equal(await tick(),120);
  assert.ok(classes.has("loading-done"));
  assert.equal(screen.hidden,false);
  assert.equal(await tick(),300,"fade duration");
  await initial;
  assert.equal(screen.hidden,true);

  run('showLoading("Establishing encrypted connection…",48)');
  assert.equal(screen.hidden,false);
  assert.ok(!classes.has("loading-done"));
  const handshake = run("finishLoading({minimum:0})");
  assert.equal(await tick(),200);
  assert.equal(await tick(),120);
  assert.equal(await tick(),300);
  await handshake;
  assert.equal(screen.hidden,true);
  console.log("Loading screen timing checks passed.");
})().catch(error=>{console.error(error);process.exitCode=1;});
