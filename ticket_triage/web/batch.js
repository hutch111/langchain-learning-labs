"use strict";
const $=id=>document.getElementById(id);
const LOGOS={baseline:"B",openai:"O",anthropic:"A"};
let models=[], selected=new Set(["baseline"]), csvText="", dataset=[], snapshot=null, loading=false, running=false, cancelling=false, recorded=false;
const maxBytes=512*1024;
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;}
function error(id,text){$(id).textContent=text||"";$(id).hidden=!text;}
function time(ms){return ms==null?"—":ms<1000?ms+" ms":(ms/1000).toFixed(2)+" s";}
function percent(n){return n==null?"—":n.toFixed(1)+"%";}
function liveSelection(){return models.filter(m=>m.live&&selected.has(m.id));}
async function api(path,payload){
  const options=payload===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-Triage-Request":"1"},body:JSON.stringify(payload)};
  const r=await fetch(path,options);const data=await r.json();if(!r.ok)throw new Error(data.error||"Request failed.");return data;
}
function controls(){
  const busy=loading||running, live=liveSelection(), calls=dataset.length*live.length;
  $("csv-file").disabled=busy;$("load-sample").disabled=busy;$("view-recorded").disabled=busy;
  $("select-live").disabled=busy||models.filter(m=>m.live&&m.ready).length!==2;
  $("confirm-live").disabled=busy;
  $("consent-row").hidden=!live.length;
  $("call-note").classList.toggle("live",Boolean(live.length));
  $("call-note").textContent=live.length?(dataset.length?calls+" planned live model calls across "+dataset.length+" tickets. ":"Select a dataset to calculate live calls. ")+"Only ticket text is sent; API charges may apply.":"Offline baseline runs locally. No API calls.";
  $("run-batch").disabled=busy||!dataset.length||!selected.size||!models.length||(live.length>0&&!$("confirm-live").checked);
  $("run-batch").textContent=running?"Evaluation running…":"Run batch evaluation →";
  $("cancel").hidden=!running;$("cancel").disabled=cancelling||Boolean(snapshot?.cancel_requested);
  $("cancel").textContent=cancelling||snapshot?.cancel_requested?"Stopping after current ticket…":"Stop batch";
  $("export-json").disabled=!snapshot?.rows.length;
  $("export-csv").disabled=!snapshot?.rows.length;
  $("model-list").querySelectorAll("input").forEach(i=>{const model=models.find(m=>m.id===i.value);i.disabled=busy||!model.ready;i.checked=selected.has(i.value);i.closest("label").classList.toggle("selected",i.checked);});
}
function modelLogo(id){return el("span","model-logo "+id,LOGOS[id]||"?");}
function renderModels(){
  $("model-list").replaceChildren();
  for(const m of models){const label=el("label","model-option"),input=el("input"),name=el("span","option-name");
    input.type="checkbox";input.value=m.id;input.addEventListener("change",()=>{input.checked?selected.add(m.id):selected.delete(m.id);$("confirm-live").checked=false;controls();});
    name.append(el("strong","",m.label),el("small","",m.provider));
    label.append(input,modelLogo(m.id),name,el("span","model-state"+(!m.live||!m.ready?" offline":""),m.live?(m.ready?"Key set":"No key"):"No API"));
    if(!m.ready)label.classList.add("unavailable");$("model-list").append(label);
  }
  controls();
}
function showDataset(rows,name){
  dataset=rows;$("file-name").textContent=name;$("dataset-count").textContent=rows.length+" labeled tickets";
  $("preview-body").replaceChildren();
  for(const row of rows){const tr=el("tr");for(const k of ["id","ticket","expected_category","expected_priority"])tr.append(el("td","",row[k]));$("preview-body").append(tr);}
  $("preview-details").hidden=false;
}
async function loadDataset(text,name){
  error("dataset-error","");csvText="";dataset=[];$("preview-details").hidden=true;$("dataset-count").textContent="Validating…";controls();
  try{if(new TextEncoder().encode(text).length>maxBytes)throw Error("CSV file exceeds 512 KiB.");
    const result=await api("/api/batch/validate",{csv:text});csvText=text;showDataset(result.rows,name);$("confirm-live").checked=false;
  }catch(e){$("file-name").textContent="Choose a labeled CSV file";$("dataset-count").textContent="No dataset loaded";error("dataset-error",e.message);}
}
$("csv-file").addEventListener("change",async()=>{
  const f=$("csv-file").files[0];if(!f||running||loading)return;
  loading=true;controls();
  try{if(f.size>maxBytes)throw Error("CSV file exceeds 512 KiB.");await loadDataset(await f.text(),f.name);}
  catch(e){csvText="";dataset=[];$("preview-details").hidden=true;$("file-name").textContent="Choose a labeled CSV file";$("dataset-count").textContent="No dataset loaded";error("dataset-error",e.message);}
  finally{loading=false;$("csv-file").value="";controls();}
});
$("load-sample").addEventListener("click",async()=>{
  if(loading||running)return;loading=true;controls();
  try{const r=await fetch("/examples/batch-tickets.csv");if(!r.ok)throw Error("Sample dataset unavailable.");await loadDataset(await r.text(),"batch-tickets.csv");}
  catch(e){error("dataset-error",e.message);}finally{loading=false;controls();}
});
$("select-live").addEventListener("click",()=>{selected=new Set(models.filter(m=>m.ready&&m.live).map(m=>m.id));$("confirm-live").checked=false;controls();});
$("confirm-live").addEventListener("change",controls);
function scorecard(m){
  const card=el("article","scorecard"),top=el("div","scorecard-top"),title=el("div","card-title");
  title.append(el("strong","",m.label),el("small","",m.provider));top.append(modelLogo(m.id),title,el("span","timing",time(m.avg_elapsed_ms)));
  const body=el("div","scorecard-body"),primary=el("div","score-primary");primary.append(el("strong","",percent(m.joint_accuracy)),el("small","",m.joint_correct+"/"+m.attempted+" exact matches"));
  const bar=el("progress","score-bar");bar.max=100;bar.value=m.joint_accuracy||0;bar.setAttribute("aria-label",m.label+" exact match accuracy");
  const secondary=el("div","score-secondary");
  for(const [label,v] of [["Category accuracy",m.category_accuracy],["Priority accuracy",m.priority_accuracy]]){const box=el("div");box.append(el("strong","",percent(v)),el("span","",label));secondary.append(box);}
  body.append(primary,bar,secondary);
  const foot=el("div","scorecard-foot");foot.append(el("span","",m.valid+"/"+m.attempted+" valid outputs"),el("span",m.failed?"error-count":"",m.failed+" failed · avg "+time(m.avg_elapsed_ms)));
  card.append(top,body,foot);return card;
}
function renderTable(){
  if(!snapshot)return;
  $("result-head").replaceChildren();
  const header=el("tr");["ID","Ticket","Expected",...snapshot.models.map(m=>m.label)].forEach(t=>{const th=el("th","",t);th.scope="col";header.append(th);});$("result-head").append(header);
  const only=$("mismatch-only").checked;let shown=0;
  $("result-body").replaceChildren();
  for(const row of snapshot.rows){
    if(only&&row.results.every(r=>r.joint_match))continue;shown++;
    const tr=el("tr");tr.append(el("td","",row.id),el("td","",row.ticket));
    const exp=el("td");exp.append(el("span","pred-label",row.expected_category),el("span","pred-label",row.expected_priority));tr.append(exp);
    for(const m of snapshot.models){
      const r=row.results.find(x=>x.id===m.id),td=el("td");
      if(!r||r.status!=="ok"){td.append(el("span","pred-error","Failed"),el("span","pred-error",r?.error||"No result"));}
      else {td.append(el("span","pred-label "+(r.category_match?"ok":"miss"),(r.category_match?"✓ ":"✗ ")+r.result.category),el("span","pred-label "+(r.priority_match?"ok":"miss"),(r.priority_match?"✓ ":"✗ ")+r.result.priority));
        const details=el("details");details.append(el("summary","table-duration",time(r.elapsed_ms)+" · Details"),el("p","ticket-detail",r.result.summary),el("p","ticket-detail",r.result.suggested_action));td.append(details);}
      tr.append(td);
    }
    $("result-body").append(tr);
  }
  $("no-matches").hidden=shown!==0;
}
$("mismatch-only").addEventListener("change",renderTable);
function render(data){
  snapshot=data;running=data.status==="running";$("empty-state").hidden=true;
  $("progress-panel").hidden=false;$("progress-label").textContent=data.status==="running"?"Evaluating tickets":data.status==="completed"?"Evaluation complete":data.status==="cancelled"?"Batch stopped":"Batch interrupted";
  $("progress-count").textContent=data.completed+" / "+data.total+" tickets";$("progress-bar").max=data.total||1;$("progress-bar").value=data.completed;
  $("progress-message").textContent=data.status==="running"?(data.cancel_requested?"Finishing the current ticket before stopping.":"Processing tickets; selected providers run concurrently per ticket."):data.error||"Results shown for "+data.completed+" attempted tickets.";
  $("run-meta").textContent=(recorded?"Recorded synthetic run · ":"")+data.models.length+(data.models.length===1?" model · ":" models · ")+data.completed+" of "+data.total+" tickets · "+data.status;
  $("scorecards").replaceChildren(...data.summary.map(scorecard));$("table-panel").hidden=!data.rows.length;renderTable();controls();
}
async function poll(jobId){
  let failures=0;
  while(running){
    await new Promise(resolve=>setTimeout(resolve,800));
    try{const data=await api("/api/batch/"+jobId);failures=0;render(data);}
    catch(e){if(++failures>=3){error("batch-error","Cannot refresh batch progress. Refresh this page to try reconnecting; the server may still be running.");running=false;controls();return;}}
  }
}
$("run-batch").addEventListener("click",async()=>{
  if(running||loading||!csvText)return;
  error("batch-error","");recorded=false;running=true;snapshot=null;controls();$("empty-state").hidden=true;
  $("scorecards").replaceChildren();$("table-panel").hidden=true;$("progress-panel").hidden=false;$("progress-label").textContent="Starting evaluation…";$("progress-count").textContent="0 / "+dataset.length;$("progress-bar").max=dataset.length;$("progress-bar").value=0;
  try{const job=await api("/api/batch/start",{csv:csvText,models:models.filter(m=>selected.has(m.id)).map(m=>m.id),confirm_live:$("confirm-live").checked});sessionStorage.removeItem("triage-batch-recorded");sessionStorage.setItem("triage-batch-job",job.job_id);render(job);await poll(job.job_id);}
  catch(e){running=false;error("batch-error",e.message);$("progress-panel").hidden=true;$("empty-state").hidden=false;controls();}
});
$("cancel").addEventListener("click",async()=>{
  if(!running||!snapshot||cancelling)return;cancelling=true;controls();
  try{render(await api("/api/batch/"+snapshot.job_id+"/cancel",{}));}catch(e){error("batch-error",e.message);}finally{cancelling=false;controls();}
});
function download(text,type,name){const url=URL.createObjectURL(new Blob([text],{type})),a=el("a");a.href=url;a.download=name;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function csvCell(value){let s=value==null?"":String(value);if(/^[\s]*[=+\-@]/.test(s)||/^[\t\r\n]/.test(s))s="'"+s;return '"'+s.replace(/"/g,'""')+'"';}
$("export-json").addEventListener("click",()=>{if(snapshot?.rows.length)download(JSON.stringify(snapshot,null,2)+"\n","application/json","triage-batch-"+snapshot.job_id+".json");});
$("export-csv").addEventListener("click",()=>{
  if(!snapshot?.rows.length)return;
  const records=[["id","ticket","model","expected_category","expected_priority","predicted_category","predicted_priority","category_match","priority_match","joint_match","status","elapsed_ms","summary","suggested_action","error"]];
  for(const row of snapshot.rows)for(const r of row.results)records.push([row.id,row.ticket,r.model,row.expected_category,row.expected_priority,r.result?.category,r.result?.priority,r.category_match,r.priority_match,r.joint_match,r.status,r.elapsed_ms,r.result?.summary,r.result?.suggested_action,r.error]);
  download(records.map(r=>r.map(csvCell).join(",")).join("\r\n")+"\r\n","text/csv;charset=utf-8","triage-batch-"+snapshot.job_id+".csv");
});
async function showRecorded(){
  if(running||loading)return;
  loading=true;controls();error("batch-error","");
  try{const data=await api("/examples/batch-live-results.json");recorded=true;
    sessionStorage.removeItem("triage-batch-job");sessionStorage.setItem("triage-batch-recorded","1");render(data);
    $("progress-message").textContent="Saved results from a live synthetic evaluation. Viewing this report makes no model calls.";
  }catch(e){error("batch-error","Recorded result unavailable: "+e.message);}
  finally{loading=false;controls();}
}
$("view-recorded").addEventListener("click",showRecorded);
async function init(){
  controls();
  try{models=(await api("/api/config")).models;$("connection-status").textContent=models.filter(m=>m.live&&m.ready).length+" of 2 live API keys configured";renderModels();}
  catch(e){$("connection-status").textContent="Configuration unavailable";error("batch-error",e.message);return;}
  if(location.hash==="#recorded"||sessionStorage.getItem("triage-batch-recorded")==="1"){await showRecorded();return;}
  const prior=sessionStorage.getItem("triage-batch-job");
  if(prior){try{const job=await api("/api/batch/"+prior);render(job);await poll(job.job_id);}catch(e){sessionStorage.removeItem("triage-batch-job");}}
}
init();
