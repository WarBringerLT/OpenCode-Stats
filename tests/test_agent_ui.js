"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const {TextEncoder}=require("node:util");

function element(tag){
  return {tag,children:[],append(...nodes){this.children.push(...nodes);},
    addEventListener(){},classList:{contains(){return false;}},
    set innerHTML(_){throw Error("Agent metadata must never become HTML");}};
}
const view=element("section");
const context=vm.createContext({
  document:{addEventListener(){},querySelector(){return view;},createElement:element},
  TextEncoder,Intl,setTimeout(resolve){resolve();},window:{confirm(){return true;}}
});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/js/site.js"),"utf8"),context);
const run=code=>vm.runInContext(code,context);
const agent={id:"a".repeat(64),name:"GPU PC",ip:"192.168.1.50",status:"approved",
  online:true,capabilities:["operations_v1"]};
const server={id:"owned-model",name:"Model <script>not HTML</script>",status:"running",
  model_path:"/models/example.gguf"};
context.agent=agent;
context.server=server;

async function main(){
  let calls=[];
  context.mockApi=async(url,options)=>{
    calls.push({url,options});
    return options?{id:"operation"}:{status:"succeeded",result:{servers:[]}};
  };
  run("api=(...args)=>mockApi(...args)");
  const result=await run('requestAgentOperation("agent","snapshot",{},()=>true)');
  assert.deepEqual(result,{servers:[]});
  assert.equal(calls.length,2);
  assert.equal(calls[0].url,"/api/agents/agent/operations");
  assert.deepEqual(JSON.parse(calls[0].options.body),{name:"snapshot",payload:{}});
  assert.equal(calls[1].url,"/api/agents/agent/operations/operation");

  // Failure/unknown/expiry and transport trouble never resubmit a mutation.
  for(const status of ["failed","unknown","expired"]){
    calls=[];
    context.mockApi=async(url,options)=>{
      calls.push({url,options});
      return options?{id:"operation"}:{status,error:"Synthetic outcome"};
    };
    await assert.rejects(run('requestAgentOperation("agent","restart",{server_id:"owned-model"},()=>true)'),
      /No automatic retry.*inspect model state/);
    assert.equal(calls.filter(call=>call.options).length,1);
  }
  calls=[];
  context.mockApi=async(url,options)=>{
    calls.push({url,options});
    throw Error("Lost transport reply");
  };
  await assert.rejects(run('requestAgentOperation("agent","start",{},()=>true)'),/Lost transport reply/);
  assert.equal(calls.length,1);

  // No new work before cancellation; no polling after navigation/session change.
  calls=[];
  assert.equal(await run('requestAgentOperation("agent","stop",{},()=>false)'),null);
  assert.equal(calls.length,0);
  context.active=true;
  context.mockApi=async(url,options)=>{
    calls.push({url,options});
    context.active=false;
    return {id:"operation"};
  };
  assert.equal(await run('requestAgentOperation("agent","stop",{},()=>active)'),null);
  assert.equal(calls.length,1);

  // Queue polling has a bound and still submits only once.
  calls=[];
  context.mockApi=async(url,options)=>{
    calls.push({url,options});
    return options?{id:"operation"}:{status:"dispatched"};
  };
  await assert.rejects(run('requestAgentOperation("agent","restart",{},()=>true)'),/deadline.*No automatic retry/);
  assert.equal(calls.length,66);
  assert.equal(calls.filter(call=>call.options).length,1);

  assert.equal(run("agentCanOperate(agent)"),true);
  for(const change of [{online:false},{status:"revoked"},{capabilities:[]}]){
    context.changed={...agent,...change};
    assert.ok(!run("agentCanOperate(changed)"));
  }
  const card=run("renderAgentModel(agent,server)");
  assert.equal(card.children[0].textContent,server.name);
  assert.match(card.children[1].textContent,/Hosted on: 192\.168\.1\.50/);
  assert.equal(card.children.at(-1).children.length,5);
  assert.ok(card.children.at(-1).children.every(button=>!button.disabled));
  context.offline={...agent,online:false};
  assert.ok(run("renderAgentModel(offline,server)").children.at(-1).children.every(button=>button.disabled));
  context.badServer={...server,id:"../not-an-owned-id"};
  assert.ok(run("renderAgentModel(agent,badServer)").children.at(-1).children.every(button=>button.disabled));

  // An acknowledged action clears stale snapshots and needs an explicit refresh.
  run('token="synthetic-session";loadAgents=async()=>{};agentModelSnapshots.set(agent.id,{servers:[server]})');
  calls=[];
  context.mockApi=async(url,options)=>{
    calls.push({url,options});
    return options?{id:"operation"}:{status:"succeeded",result:{server_id:server.id,action:"stop"}};
  };
  context.button={disabled:false};
  await run('agentModelAction(agent,server,"stop",button)');
  assert.equal(run("agentModelSnapshots.has(agent.id)"),false);
  assert.match(run("agentMessages.get(agent.id)"),/acknowledged.*Refresh models/);
  assert.equal(run("agentBusy.has(agent.id)"),false);
  assert.deepEqual(JSON.parse(calls[0].options.body),{name:"stop",payload:{server_id:"owned-model"}});
  assert.equal(calls.filter(call=>call.options).length,1);

  calls=[];
  await run('agentModelAction(agent,server,"stop",button)');
  assert.equal(calls.length,0,"A cleared snapshot cannot authorize another action");
  run("agentModelSnapshots.set(agent.id,{servers:[server]})");
  context.window.confirm=()=>false;
  calls=[];
  await run('agentModelAction(agent,server,"remove",button)');
  assert.equal(calls.length,0);
  context.window.confirm=()=>true;
  context.mockApi=async(url,options)=>{
    calls.push({url,options});
    return options?{id:"operation"}:{status:"unknown",error:"Lost supervisor reply"};
  };
  await run('agentModelAction(agent,server,"restart",button)');
  assert.match(run("agentMessages.get(agent.id)"),/No automatic retry/);
  assert.equal(calls.filter(call=>call.options).length,1);

  // A signed-out/navigation generation cannot repopulate resource caches.
  context.mockApi=async(_url,options)=>{
    if(options) return {id:"operation"};
    run("token=null;agentUiEpoch++;agentResources.clear();agentModelSnapshots.clear();agentMessages.clear();agentBusy.clear()");
    return {status:"succeeded",result:{model_roots:["/synthetic/private-root"]}};
  };
  await run('inspectAgent(agent,"describe",button)');
  assert.equal(run("agentResources.size"),0);
  assert.equal(run("agentMessages.size"),0);
  assert.equal(run("agentBusy.size"),0);

  console.log("Agent operation and model-control UI tests passed");
}
main().catch(error=>{console.error(error);process.exitCode=1;});
