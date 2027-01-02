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
  assert.match(card.children[1].textContent,/HTTP health not verified/);
  context.healthy={...server,health_verified:true};
  assert.match(run("renderAgentModel(agent,healthy)").children[1].textContent,/HTTP health verified/);
  context.withLogs={...server,logs:["starting <script>alert(1)</script>","listening on 127.0.0.1"]};
  const logged=run("renderAgentModel(agent,withLogs)");
  const details=logged.children.at(-2);
  assert.equal(details.tag,"details");
  assert.match(details.children[1].textContent,/starting <script>alert\(1\)<\/script>/);
  assert.equal(details.children[1].innerHTML,undefined);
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
    if(url==="/api/llm-servers") return {servers:[]};
    return options?{id:"operation"}:{status:"succeeded",result:{server_id:server.id,action:"stop"}};
  };
  context.button={disabled:false};
  await run('agentModelAction(agent,server,"stop",button)');
  assert.equal(run("agentModelSnapshots.has(agent.id)"),false);
  assert.match(run("agentMessages.get(agent.id)"),/acknowledged.*Refresh models/);
  assert.equal(run("agentBusy.has(agent.id)"),false);
  assert.deepEqual(JSON.parse(calls.find(call=>call.options).options.body),{name:"stop",payload:{server_id:"owned-model"}});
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
    if(url==="/api/llm-servers") return {servers:[]};
    return options?{id:"operation"}:{status:"unknown",error:"Lost supervisor reply"};
  };
  await run('agentModelAction(agent,server,"restart",button)');
  assert.match(run("agentMessages.get(agent.id)"),/No automatic retry/);
  assert.equal(calls.filter(call=>call.options).length,1);

  // A signed-out/navigation generation cannot repopulate resource caches.
  context.mockApi=async(_url,options)=>{
    if(_url==="/api/llm-servers") return {servers:[]};
    if(options) return {id:"operation"};
    run("token=null;agentUiEpoch++;agentResources.clear();agentModelSnapshots.clear();agentMessages.clear();agentBusy.clear()");
    return {status:"succeeded",result:{model_roots:["/synthetic/private-root"]}};
  };
  await run('inspectAgent(agent,"describe",button)');
  assert.equal(run("agentResources.size"),0);
  assert.equal(run("agentMessages.size"),0);
  assert.equal(run("agentBusy.size"),0);

  // Normal editor: eligible agents can be selected; a saved offline target
  // remains visible so it cannot be silently converted to local.
  const nodes=new Map();
  const getNode=id=>{
    if(!nodes.has(id)) nodes.set(id,{
      value:"",open:true,disabled:false,dataset:{},children:[],classList:{remove(){},add(){},toggle(){},contains(){return false;}},
      replaceChildren(...children){this.children=children;},append(child){this.children.push(child);},
      addEventListener(type,fn){if(type==="click") this.onclick=fn;},
      get options(){return this.children;},
    });
    return nodes.get(id);
  };
  context.document.querySelector=selector=>selector.startsWith("#")?getNode(selector):view;
  run("remoteExecutionAvailable=true;agentRecords=[agent]");
  run("refreshAgentTargets(agent.id)");
  assert.equal(getNode("#llm-execution-target").value,agent.id);
  assert.equal(getNode("#llm-execution-target").children[1].disabled,false);
  run('agentRecords=[];refreshAgentTargets(agent.id)');
  assert.equal(getNode("#llm-execution-target").value,agent.id);
  assert.match(getNode("#llm-execution-target").children[1].textContent,/Saved agent unavailable/);
  assert.equal(run('remoteEditorPathProblem("/home/model.gguf",true)'),"");
  assert.match(run('remoteEditorPathProblem("models/relative.gguf",true)'),/absolute/);
  assert.match(run('remoteEditorPathProblem("//share/model.gguf",true)'),/network share/);

  // Target changes cancel asynchronous discovery results rather than injecting
  // the old host's model list into the new editor.
  run("agentRecords=[agent];token='synthetic-session';llmEditorEpoch=0");
  getNode("#llm-execution-target").value=agent.id;
  getNode("#llm-model-source").value="local";
  getNode("#llm-model-directory").value="/models";
  let reply;
  context.mockApi=async(url,options)=>{
    calls.push({url,options});
    if(options) return {id:"operation"};
    if(url.includes("/operation")) return new Promise(resolve=>{reply=resolve;});
    return {models:[]};
  };
  const pending=run("scanLocalModels()");
  await new Promise(resolve=>setImmediate(resolve));
  assert.ok(reply,`Remote model discovery submitted and is awaiting its result: ${JSON.stringify(calls.map(call=>call.url))}`);
  run('llmEditorEpoch++;document.querySelector("#llm-execution-target").value="local"');
  reply({status:"succeeded",result:{models:[{path:"/models/old.gguf",label:"old"}]}});
  await pending;
  assert.equal(run("availableModels.length"),0);

  // Managed card actions change persisted desired state instead of issuing an
  // isolated agent stop that a later full-host reconcile would undo.
  context.owned={id:"owned-model",name:"Remote model",execution_target:agent.id,
    executable:"/bin/llama-server",model_path:"/models/m.gguf",
    model_source:"local",host:"127.0.0.1",args:{port:9001},
    enabled:true,desired_running:true,status:"unavailable"};
  run("managedServers=[owned];agentRecords=[agent];loadManagedServers=async()=>{};showToast=()=>{}");
  const actions={querySelectorAll(){return [{disabled:false}]}};
  context.card={querySelectorAll(){return actions.querySelectorAll();}};
  context.actionButton={closest(){return context.card;}};
  calls=[];
  context.mockApi=async(url,options)=>{
    calls.push({url,options});
    return {server:context.owned};
  };
  await run('managedAction(owned,"stop",actionButton)');
  assert.equal(calls.length,1);
  assert.equal(calls[0].url,"/api/llm-servers/owned-model");
  assert.equal(calls[0].options.method,"PUT");
  assert.equal(JSON.parse(calls[0].options.body).desired_running,false);
  assert.equal(JSON.parse(calls[0].options.body).enabled,true);
  assert.equal(JSON.parse(calls[0].options.body).execution_target,agent.id);

  // Agents-view controls also reconcile dashboard-owned definitions, even if
  // the managed-server tab has never been loaded in this browser session.
  run("agentModelSnapshots.set(agent.id,{servers:[server]})");
  calls=[];
  context.mockApi=async(url,options)=>{
    calls.push({url,options});
    if(url==="/api/llm-servers") return {servers:[context.owned]};
    return {server:context.owned};
  };
  await run('agentModelAction(agent,server,"disable",button)');
  assert.equal(calls[1].url,"/api/llm-servers/owned-model");
  assert.equal(JSON.parse(calls[1].options.body).enabled,false);
  assert.equal(calls.some(call=>call.url.includes("/operations")),false);

  run("agentModelSnapshots.set(agent.id,{servers:[server]})");
  calls=[];
  context.mockApi=async(url,options)=>{
    calls.push({url,options});
    return {servers:[{...context.owned,execution_target:"b".repeat(64)}]};
  };
  await run('agentModelAction(agent,server,"stop",button)');
  assert.equal(calls.length,1,"A stale agent snapshot cannot change a saved model on another host");

  // The Portainer/Docker tab lazily loads the agent repository's compose file
  // once per page, renders it as plain text, and retries after a failure.
  run('token="synthetic-session";agentComposeCache=null;agentComposeLoading=false');
  calls=[];
  let composeMode="first";
  context.mockApi=async url=>{
    calls.push(url);
    if(composeMode==="fail") throw Error("Synthetic outage");
    return {compose:composeMode==="retry"?"volumes:\n  agent-state:":"services:\n  agent: local"};
  };
  await run("loadAgentCompose()");
  assert.deepEqual(calls,["/api/agents/docker-compose"]);
  assert.equal(getNode("#agent-command-docker").textContent,"services:\n  agent: local");
  assert.equal(getNode("#agent-command-docker").innerHTML,undefined);
  assert.equal(getNode("#agent-compose-box").hidden,false);
  assert.equal(getNode("#agent-compose-status").textContent,"");
  await run("loadAgentCompose()");
  assert.equal(calls.length,1,"The compose file is fetched only once per page");
  composeMode="fail";
  run("agentComposeCache=null");
  await run("loadAgentCompose()");
  assert.equal(calls.length,2);
  assert.match(getNode("#agent-compose-status").textContent,/Could not load compose\.yaml.*Synthetic outage/);
  assert.equal(getNode("#agent-compose-box").hidden,true);
  composeMode="retry";
  await run("loadAgentCompose()");
  assert.equal(calls.length,3,"A failed load retries on the next tab click");
  assert.equal(getNode("#agent-command-docker").textContent,"volumes:\n  agent-state:");
  assert.equal(getNode("#agent-compose-box").hidden,false);

  // Creating a one-use invitation fills the real token into both setup
  // commands instead of a placeholder; clearing restores the placeholder.
  context.clearTimeout=()=>{};
  context.setTimeout=()=>0;
  context.setInterval=()=>0;
  context.document.querySelectorAll=()=>[];
  run("initAgents()");
  calls=[];
  context.mockApi=async(url,options)=>{
    calls.push({url,options});
    return {enrollment_token:"os1.synthetic.one-use-token",expires_at:Math.floor(Date.now()/1000)+600};
  };
  run('token="synthetic-session";agentCommandHost="192.168.0.102";agentCommandPort=48761;agentInvitationToken=""');
  await getNode("#agents-invite").onclick({currentTarget:getNode("#agents-invite")});
  assert.equal(calls.length,1);
  assert.equal(calls[0].url,"/api/agents/invitations");
  assert.equal(getNode("#agent-invitation-code").value,"os1.synthetic.one-use-token");
  assert.equal(getNode("#agent-invitation").hidden,false);
  assert.match(getNode("#agent-command-windows").textContent,/agent\\client\.py setup --host 192\.168\.0\.102 --port 48761 --enrollment-token os1\.synthetic\.one-use-token --name GPU-PC/);
  assert.match(getNode("#agent-command-linux").textContent,/agent\/client\.py setup --host 192\.168\.0\.102 --port 48761 --enrollment-token os1\.synthetic\.one-use-token --name HomeVault/);
  assert.match(getNode("#agent-invitation-expiry").textContent,/Filled into the commands above/);
  run("clearAgentInvitation()");
  assert.equal(run("agentInvitationToken"),"");
  assert.equal(getNode("#agent-invitation").hidden,true);
  assert.match(getNode("#agent-command-windows").textContent,/--enrollment-token TOKEN_FROM_BELOW --name GPU-PC/);
  assert.match(getNode("#agent-command-linux").textContent,/--enrollment-token TOKEN_FROM_BELOW --name HomeVault/);

  console.log("Agent operation and model-control UI tests passed");
}
main().catch(error=>{console.error(error);process.exitCode=1;});
