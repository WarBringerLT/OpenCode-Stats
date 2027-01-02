"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const {TextEncoder}=require("node:util");

function element(tag="div"){
  const classes=new Set();
  return {tag,children:[],value:"",open:true,disabled:false,hidden:false,dataset:{},attributes:{},events:{},
    classList:{add(value){classes.add(value);},remove(value){classes.delete(value);},
      contains(value){return classes.has(value);},toggle(value,on){if(on)classes.add(value);else classes.delete(value);}},
    append(...children){this.children.push(...children);},
    replaceChildren(...children){this.children=children;},
    setAttribute(key,value){this.attributes[key]=String(value);},
    addEventListener(event,callback){this.events[event]=callback;},
    close(){this.open=false;},showModal(){this.open=true;},
    get options(){return this.children;},
    set innerHTML(_){throw Error("Host paths and names must stay text");}};
}
const nodes=new Map();
const get=id=>{
  if(!nodes.has(id)) nodes.set(id,element());
  return nodes.get(id);
};
const context=vm.createContext({TextEncoder,Intl,
  document:{addEventListener(){},createElement:element,querySelector:get},
  setTimeout(resolve){resolve();}});
vm.runInContext(fs.readFileSync(path.join(__dirname,"../static/js/site.js"),"utf8"),context);
const run=code=>vm.runInContext(code,context);
const linux={id:"a".repeat(64),name:"Ubuntu compute",ip:"10.10.0.2",platform:"linux",
  status:"approved",online:true,capabilities:["operations_v1"]};
const windows={...linux,id:"b".repeat(64),name:"Windows GPU",ip:"10.10.0.3",platform:"windows"};
context.linux=linux;
context.windows=windows;
let calls=[];
context.mockRemote=async()=>{throw Error("No synthetic remote response configured");};
context.mockLocal=async()=>{throw Error("Unexpected dashboard filesystem fallback");};
run(`agentRecords=[linux,windows];remoteExecutionAvailable=true;token="synthetic";
  editorOperation=(...args)=>mockRemote(...args);api=(...args)=>mockLocal(...args);
  const realModelScan=scanLocalModels;let scanCalls=0;let optionCalls=0;
  discoverLlmOptions=()=>{optionCalls++};`);
get("#llm-execution-target").value=linux.id;

function listing(location="/models/sub",parent="/models"){
  return {path:location,parent,folders:[
    {name:"Needle <script>literal</script>",path:location+"/needle"},
    {name:"Other folder",path:location+"/other"}],truncated:false};
}

async function main(){
  context.mockRemote=async(target,name,payload)=>{
    calls.push({target,name,payload});return listing();
  };
  assert.equal(await run('loadLlmFolder("/models/sub")'),true);
  assert.equal(calls[0].target,linux.id);
  assert.equal(calls[0].name,"list_folders");
  assert.equal(calls[0].payload.path,"/models/sub");
  assert.match(get("#llm-folder-host").textContent,/Ubuntu compute \(10\.10\.0\.2\)/);
  assert.equal(get("#llm-folder-list").children[0].textContent,"↑  Go up a folder");
  assert.equal(get("#llm-folder-list").children[1].children[1].textContent,"Needle <script>literal</script>");
  assert.equal(get("#llm-folder-use").disabled,false);
  assert.equal(get("#llm-folder-list").attributes["aria-busy"],"false");
  get("#llm-folder-filter").value="needle";
  run("renderLlmFolders()");
  assert.equal(get("#llm-folder-list").children.length,2);
  assert.equal(get("#llm-folder-list").children[0].textContent,"↑  Go up a folder");

  // The first row goes up; an approved-root parent goes to virtual approved
  // roots, never outside policy. The virtual root itself cannot be selected.
  calls=[];
  context.mockRemote=async(target,name,payload)=>{
    calls.push({target,name,payload});return listing("/models","");
  };
  await run('loadLlmFolder("/models")');
  assert.equal(get("#llm-folder-list").children[0].disabled,false);
  context.mockRemote=async(target,name,payload)=>{
    calls.push({target,name,payload});
    return {path:"",parent:"",folders:[{name:"Models",path:"/models"}]};
  };
  await get("#llm-folder-list").children[0].events.click();
  assert.equal(Object.keys(calls.at(-1).payload).length,0);
  assert.equal(get("#llm-folder-list").children[0].disabled,true);
  assert.equal(get("#llm-folder-use").disabled,true);

  // A failed navigation invalidates the previous folder and cannot choose
  // an edited/unconfirmed path. Loading has the same fail-closed state.
  context.mockRemote=async()=>{throw Error("Permission denied by agent");};
  assert.equal(await run('loadLlmFolder("/outside-policy")'),false);
  assert.equal(get("#llm-folder-use").disabled,true);
  get("#llm-model-directory").value="unchanged";
  run("chooseLlmFolder()");
  assert.equal(get("#llm-model-directory").value,"unchanged");
  let reply;
  context.mockRemote=()=>new Promise(resolve=>{reply=resolve;});
  const loading=run('loadLlmFolder("/models")');
  assert.equal(get("#llm-folder-use").disabled,true);
  assert.equal(get("#llm-folder-list").attributes["aria-busy"],"true");
  reply(listing("/models",""));
  await loading;
  get("#llm-folder-path").value="/typed-but-not-opened";
  run("invalidateLlmFolderSelection();chooseLlmFolder()");
  assert.equal(get("#llm-folder-use").disabled,true);
  assert.equal(get("#llm-model-directory").value,"unchanged");
  get("#llm-folder-path").value="/models";
  get("#llm-model").value="/old/model.gguf";
  get("#llm-mmproj").dataset.savedPath="/old/mmproj.gguf";
  run("scanLocalModels=()=>{scanCalls++};chooseLlmFolder()");
  assert.equal(get("#llm-model-directory").value,"/models");
  assert.equal(get("#llm-model").value,"");
  assert.equal(get("#llm-mmproj").dataset.savedPath,undefined);
  assert.equal(run("scanCalls"),1);

  // A reply from another host cannot overwrite Windows paths or re-enable
  // selection after the user has changed target.
  get("#llm-folder-dialog").open=true;
  const stale=run('loadLlmFolder("/models/old")');
  run("llmEditorEpoch++");
  get("#llm-execution-target").value=windows.id;
  get("#llm-folder-path").value="D:\\Models";
  reply(listing("/models/old","/models"));
  await stale;
  assert.equal(get("#llm-folder-path").value,"D:\\Models");
  assert.equal(get("#llm-folder-use").disabled,true);

  // Out-of-order responses on the same host cannot restore an older folder.
  const resolvers=[];
  context.mockRemote=()=>new Promise(resolve=>resolvers.push(resolve));
  const older=run('loadLlmFolder("D:\\\\Models\\\\old")');
  const newer=run('loadLlmFolder("D:\\\\Models\\\\new")');
  resolvers[1](listing("D:\\Models\\new","D:\\Models"));
  await newer;
  resolvers[0](listing("D:\\Models\\old","D:\\Models"));
  await older;
  assert.equal(get("#llm-folder-path").value,"D:\\Models\\new");

  // Explicit local selection is the only branch using the dashboard folder API.
  get("#llm-execution-target").value="local";
  context.mockLocal=async(url)=>{calls.push({url});return listing("C:\\Models","C:\\");};
  await run('loadLlmFolder("C:\\\\Models")');
  assert.match(calls.at(-1).url,/^\/api\/llm-folders\?path=C/);
  assert.match(get("#llm-folder-host").textContent,/This Machine/);
  context.bad={path:"/models",parent:"",folders:[{name:"bad",path:{}}]};
  assert.throws(()=>run("validatedFolderListing(bad)"),/invalid folder listing/);

  // Ubuntu uses its approved executable, not a local path or Docker privilege.
  get("#llm-execution-target").value=linux.id;
  get("#llm-executable").value="";
  calls=[];
  context.mockRemote=async(target,name,payload)=>{
    calls.push({target,name,payload});return {executables:["/opt/llama/llama-server"]};
  };
  await run("prepareLlmHostRuntime()");
  assert.equal(calls[0].name,"describe");
  assert.equal(calls[0].target,linux.id);
  assert.equal(get("#llm-executable-field").hidden,true);
  assert.equal(get("#llm-runtime-field").hidden,false);
  assert.equal(get("#llm-executable").value,"/opt/llama/llama-server");
  assert.equal(get("#llm-runtime-select").hidden,true);
  assert.match(get("#llm-runtime-status").textContent,/Agent runtime ready/);
  assert.equal(run("optionCalls"),1);

  get("#llm-executable").value="";
  context.policy={executables:["/opt/cpu/llama-server","/opt/gpu/llama-server"]};
  run("renderLlmRuntime(policy)");
  assert.equal(get("#llm-executable").value,"","Multiple runtimes require a deliberate choice");
  assert.equal(get("#llm-runtime-select").hidden,false);
  get("#llm-executable").value="/retired/llama-server";
  run("renderLlmRuntime({executables:['/opt/current/llama-server']})");
  assert.equal(get("#llm-executable").value,"/retired/llama-server","Never silently change a saved executable");
  assert.equal(get("#llm-runtime-select").hidden,false);
  run("renderLlmRuntime({executables:[]})");
  assert.match(get("#llm-runtime-status").textContent,/No approved runtime/);

  // Runtime responses are scoped to the dialog generation and host too.
  context.mockRemote=()=>new Promise(resolve=>{reply=resolve;});
  const runtime=run("prepareLlmHostRuntime(true)");
  run("llmEditorEpoch++");
  get("#llm-execution-target").value=windows.id;
  get("#llm-executable").value="D:\\LLM\\llama-server.exe";
  await run("prepareLlmHostRuntime()");
  reply({executables:["/wrong-host/llama-server"]});
  await runtime;
  assert.equal(get("#llm-executable").value,"D:\\LLM\\llama-server.exe");
  assert.equal(get("#llm-executable-field").hidden,false);
  assert.equal(get("#llm-runtime-field").hidden,true);

  // The model dropdown follows agent-local Windows paths unchanged, even
  // when the dashboard/browser have no access to that drive.
  run("scanLocalModels=realModelScan");
  get("#llm-model-source").value="local";
  get("#llm-model-directory").value="D:\\Models";
  calls=[];
  context.mockRemote=async(target,name,payload)=>{
    calls.push({target,name,payload});
    return {models:[{path:"D:\\Models\\gpu.gguf",label:"Windows GGUF",projectors:[]}]};
  };
  await run("scanLocalModels()");
  assert.equal(calls[0].target,windows.id);
  assert.equal(calls[0].name,"list_models");
  assert.equal(calls[0].payload.directory,"D:\\Models");
  assert.equal(get("#llm-model-select").children[1].value,"D:\\Models\\gpu.gguf");
  assert.equal(get("#llm-model-select").children[1].textContent,"Windows GGUF");

  // Ubuntu form submission also requires a policy response for THIS target;
  // hiding the input alone is not treated as validation.
  get("#llm-execution-target").value=linux.id;
  const values={
    "#llm-name":"Ubuntu model","#llm-executable":"/opt/llama/llama-server",
    "#llm-model":"/models/model.gguf","#llm-model-directory":"/models",
    "#llm-model-source":"local","#llm-host":"127.0.0.1","#llm-port":"9000",
    "#llm-parallel":"1","#llm-ctx-exact":"8192","#llm-budget":"16384",
    "#llm-temp":"0.8","#llm-top-k":"40","#llm-top-p":"0.95","#llm-effort":"low",
  };
  for(const [id,value] of Object.entries(values)) get(id).value=value;
  run("llmRuntimeState=null");
  assert.throws(()=>run("collectLlmServerForm()"),/agent-approved runtime/);
  run("renderLlmRuntime({executables:['/opt/llama/llama-server']})");
  assert.equal(run("collectLlmServerForm().executable"),"/opt/llama/llama-server");
  run("llmRuntimeState.target=windows.id");
  assert.throws(()=>run("collectLlmServerForm()"),/agent-approved runtime/);

  // Switching hosts discards every host-specific location and closes the old
  // browser instead of carrying Linux paths/environment into Windows.
  get("#llm-execution-target").value=windows.id;
  get("#llm-mmproj").dataset.savedPath="/models/projector.gguf";
  get("#llm-env-vars").children=[element("input")];
  run("scanLocalModels=()=>{scanCalls++};switchLlmTarget()");
  assert.equal(get("#llm-executable").value,"");
  assert.equal(get("#llm-model-directory").value,"");
  assert.equal(get("#llm-model").value,"");
  assert.equal(get("#llm-mmproj").dataset.savedPath,undefined);
  assert.equal(get("#llm-env-vars").children.length,0);
  assert.equal(get("#llm-folder-dialog").open,false);
  assert.equal(run("availableModels.length"),0);

  console.log("Selected-host folder, model and Ubuntu runtime tests passed");
}
main().catch(error=>{console.error(error);process.exitCode=1;});
