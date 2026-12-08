/* NOVA Planner — same-origin client; no third-party scripts or ad SDKs. */
(() => {
  "use strict";
  const el = (id) => document.getElementById(id);
  const now = new Date();
  const localDay = (date) => [date.getFullYear(), String(date.getMonth()+1).padStart(2,"0"), String(date.getDate()).padStart(2,"0")].join("-");
  const state = { year:now.getFullYear(), month:now.getMonth(), day:localDay(now), tab:"calendar", filter:"pending", local:[], google:[], connected:false, configured:false, editing:null };
  const labels = {calendar:["캘린더","일정과 해야 할 일을 한눈에 확인하세요."],tasks:["할 일","기록하고, 진행하고, 완료하세요."],notes:["메모","필요한 생각을 놓치지 마세요."],money:["가계부","수입과 지출을 직접 관리하세요."]};
  const kindLabels = {event:"일정",task:"할 일",note:"메모",transaction:"거래"};
  const fmt = (num) => Number(num || 0).toLocaleString("ko-KR");
  const monthPrefix = () => String(state.year)+"-"+String(state.month+1).padStart(2,"0");
  const selected = () => state.day;
  const safe = (val) => String(val == null ? "" : val).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const allEvents = () => state.local.filter(x=>x.kind==="event").concat(state.google).sort((a,b)=>(a.event_date||"").localeCompare(b.event_date||"")||(a.start_time||"").localeCompare(b.start_time||""));
  let toastTimer;
  function toast(message, bad=false) {const node=el("toast"); node.textContent=message;node.style.display="block";node.style.background=bad?"#9b414b":"#39746e";clearTimeout(toastTimer);toastTimer=setTimeout(()=>node.style.display="none",4000);}
  async function api(path, opts={}) {
    const response = await fetch(path, {credentials:"same-origin",cache:"no-store",headers:{"Accept":"application/json",...(opts.body?{"Content-Type":"application/json"}:{})},...opts});
    if(response.status===401){window.location.assign("/");throw new Error("다시 로그인하십시오.");}
    let data=null;
    try {data=await response.json();}catch(_){}
    if(!response.ok) throw new Error(data && data.detail ? data.detail : "요청 실패 ("+response.status+")");
    return data || {};
  }
  function setTab(tab) {
    state.tab=tab;
    document.querySelectorAll("[data-tab]").forEach(btn=>btn.classList.toggle("selected",btn.dataset.tab===tab));
    ["calendar","tasks","notes","money"].forEach(t=>el(t+"Panel").hidden=(t!==tab));
    el("pageTitle").textContent=labels[tab][0];el("pageSub").textContent=labels[tab][1];
    render();
  }
  function monthRange() {const first=monthPrefix()+"-01"; const end=localDay(new Date(state.year,state.month+1,1));return {first,end};}
  async function load() {
    const {first,end}=monthRange();
    try {
      const status = await api("/api/planner/google/status");
      state.connected=status.connected;state.configured=status.configured;
      el("googleDot").classList.toggle("on",status.connected);
      el("googleStatus").textContent=status.connected?"Google Calendar 연결됨":(status.configured?"Google Calendar 연결 대기":"Google Calendar 설정 필요");
      el("googleConnect").hidden=status.connected||!status.configured;
      el("googleDisconnect").hidden=!status.connected;
      if(!status.configured) {el("googleConnect").hidden=false;el("googleConnect").removeAttribute("href");el("googleConnect").textContent="연동 설정 안내";el("googleConnect").onclick=(e)=>{e.preventDefault();toast("Google OAuth 리디렉션 등록: "+status.redirect_uri,true);};}
      else {el("googleConnect").setAttribute("href","/api/planner/google/connect");el("googleConnect").textContent="Google 연결";el("googleConnect").onclick=null;}
      const local = await api("/api/planner/entries");
      state.local=local.items||[];
      state.google=[];
      if(state.connected) {
        try {const remote=await api("/api/planner/google/events?start="+encodeURIComponent(first)+"&end="+encodeURIComponent(end));state.google=remote.items||[];if(remote.truncated)toast("이번 달 구글 일정이 많아 일부가 생략되었습니다.",true);}
        catch(e){toast("Google 일정 불러오기 실패: "+e.message,true);}
      }
      render();
    } catch (e) {toast("불러오기 실패: "+e.message,true);}
  }
  function render() {renderStats();renderMonth();renderAgenda();renderTasks();renderNotes();renderMoney();}
  function renderStats() {
    const prefix=monthPrefix();
    const events=allEvents().filter(e=>(e.event_date||"").startsWith(prefix));
    const tasks=state.local.filter(e=>e.kind==="task"&&!e.completed);
    const spending=state.local.filter(e=>e.kind==="transaction"&&e.category==="expense"&&(e.event_date||"").startsWith(prefix)).reduce((a,e)=>a+e.amount,0);
    el("statEvents").textContent=fmt(events.length);el("statTasks").textContent=fmt(tasks.length);el("statExpense").textContent=fmt(spending);
  }
  function renderMonth() {
    el("monthLabel").textContent=state.year+"년 "+(state.month+1)+"월";
    const firstDay=new Date(state.year,state.month,1).getDay();
    const daysInMonth=new Date(state.year,state.month+1,0).getDate();
    const total=Math.ceil((firstDay+daysInMonth)/7)*7;
    const today=localDay(new Date());
    const events=allEvents();const tasks=state.local.filter(x=>x.kind==="task"&&!x.completed);
    let html="";
    for(let n=0;n<total;n++){
      const dateObj=new Date(state.year,state.month,1-firstDay+n);
      const date=localDay(dateObj);
      const dayEvents=events.filter(e=>e.event_date===date);
      const dayTasks=tasks.filter(e=>e.event_date===date);
      const out=dateObj.getMonth()!==state.month;
      const chips=dayEvents.slice(0,2).map(e=>'<span class="event-pill '+(e.source==="google"?"google":"")+'">'+safe(e.title)+'</span>').join("");
      const taskChip=dayEvents.length<2&&dayTasks.length?'<span class="event-pill task">☑ '+dayTasks.length+'개 할 일</span>':"";
      const extra=Math.max(0,dayEvents.length-2)+(dayEvents.length>=2?dayTasks.length:0);
      html+='<button type="button" class="day '+(out?"out ":"")+(date===state.day?"active ":"")+(date===today?"today":"")+'" data-date="'+date+'" role="gridcell" aria-label="'+safe(date)+'"><span class="day-num">'+dateObj.getDate()+'</span>'+chips+taskChip+(extra?'<span class="event-more">+'+extra+'개 더보기</span>':"")+'</button>';
    }
    el("monthGrid").innerHTML=html;
  }
  function renderAgenda() {
    const parts=state.day.split("-").map(Number);
    el("selectedDate").textContent=parts[1]+"월 "+parts[2]+"일";
    const events=allEvents().filter(e=>e.event_date===state.day);
    el("agendaList").innerHTML=events.length?events.map((e,i)=>'<button type="button" class="agenda-item '+(e.source==="google"?"google":"")+'" data-event-index="'+i+'"><span class="pill-dot"></span><span><strong>'+safe(e.title)+'</strong><small>'+(e.start_time?safe(e.start_time)+" · ":"종일 · ")+(e.source==="google"?"Google Calendar":"NOVA 일정")+'</small></span></button>').join(""):'<div class="empty">이날 등록된 일정이 없습니다.</div>';
    const tasks=state.local.filter(e=>e.kind==="task"&&e.event_date===state.day);
    el("dayTasks").innerHTML=tasks.length?tasks.map(e=>'<label><input type="checkbox" data-check="'+e.id+'" '+(e.completed?"checked":"")+'><span class="'+(e.completed?"done-title":"")+'">'+safe(e.title)+'</span></label>').join(""):'<span class="muted">등록된 할 일이 없습니다.</span>';
  }
  function renderTasks() {
    let items=state.local.filter(x=>x.kind==="task").sort((a,b)=>(a.completed-b.completed)||(a.event_date||"").localeCompare(b.event_date||""));
    if(state.filter==="pending")items=items.filter(e=>!e.completed);
    if(state.filter==="done")items=items.filter(e=>e.completed);
    el("taskList").innerHTML=items.length?items.map(e=>'<div class="list-row"><div class="item-main"><input type="checkbox" aria-label="할 일 완료" data-check="'+e.id+'" '+(e.completed?"checked":"")+'><div><strong class="'+(e.completed?"done-title":"")+'">'+safe(e.title)+'</strong><p>'+safe(e.event_date||"")+(e.body?" · "+safe(e.body.slice(0,100)):"")+'</p></div></div><button class="edit-link" data-edit="'+e.id+'">편집</button></div>').join(""):'<div class="empty">표시할 할 일이 없습니다.</div>';
    document.querySelectorAll("[data-filter]").forEach(x=>x.classList.toggle("active",x.dataset.filter===state.filter));
  }
  function renderNotes() {
    const items=state.local.filter(x=>x.kind==="note").sort((a,b)=>b.id-a.id);
    el("notesList").innerHTML=items.length?items.map(e=>'<button type="button" class="note-card" data-edit="'+e.id+'"><strong>'+safe(e.title)+'</strong><p>'+safe((e.body||"").slice(0,330))+'</p></button>').join(""):'<div class="empty">아직 메모가 없습니다. 첫 메모를 만들어 보세요.</div>';
  }
  function renderMoney() {
    el("moneyMonthLabel").textContent=state.year+"년 "+(state.month+1)+"월";
    const items=state.local.filter(x=>x.kind==="transaction");
    const monthly=items.filter(e=>(e.event_date||"").startsWith(monthPrefix()));
    const inc=monthly.filter(e=>e.category==="income").reduce((a,e)=>a+e.amount,0),out=monthly.filter(e=>e.category==="expense").reduce((a,e)=>a+e.amount,0);
    el("incomeTotal").textContent=fmt(inc)+"원";el("expenseTotal").textContent=fmt(out)+"원";el("netTotal").textContent=(inc-out<0?"−":"") + fmt(Math.abs(inc-out))+"원";
    el("moneyList").innerHTML=monthly.length?monthly.sort((a,b)=>(b.event_date||"").localeCompare(a.event_date||"")||b.id-a.id).map(e=>'<div class="list-row"><div class="item-main"><span class="nav-ico">'+(e.category==="income"?"＋":"−")+'</span><div><strong>'+safe(e.title)+'</strong><p>'+safe(e.event_date)+(e.body?" · "+safe(e.body.slice(0,80)):"")+'</p></div></div><div class="right-meta"><div class="'+(e.category==="income"?"money-pos":"money-neg")+'">'+(e.category==="income"?"+":"−")+fmt(e.amount)+'원</div><button class="edit-link" data-edit="'+e.id+'">편집</button></div></div>').join(""):'<div class="empty">이번 달 수입·지출 기록이 없습니다.</div>';
  }
  function openEditor(kind, item=null) {
    state.editing=item;
    const isEdit=!!item;
    el("entryKind").value=kind;
    el("dialogTitle").textContent=(isEdit?"항목 편집 · ":"새 ")+kindLabels[kind];
    el("entryTitle").value=item?.title||"";
    el("entryDate").value=item?.event_date||state.day;
    el("entryStart").value=item?.start_time||"";
    el("entryEnd").value=item?.end_time||"";
    el("entryBody").value=item?.body||"";
    el("entryAmount").value=item?.amount||"";
    el("entryCategory").value=item?.category||"expense";
    el("entryDateRow").hidden=kind==="note";
    el("timeRow").hidden=kind!=="event";
    el("financeRow").hidden=kind!=="transaction";
    el("sourceRow").hidden=kind!=="event"||!state.connected;
    el("entrySource").value=isEdit?(item.source==="google"?"google":"local"):(state.connected?"google":"local");
    el("entrySource").disabled=isEdit;
    el("removeEntry").hidden=!isEdit;
    el("editor").showModal();
    el("entryTitle").focus();
  }
  async function saveEntry(e) {
    e.preventDefault();
    const kind=el("entryKind").value,old=state.editing;
    const payload={kind,title:el("entryTitle").value.trim(),body:el("entryBody").value,event_date:kind==="note"?null:el("entryDate").value,
      start_time:kind==="event"?(el("entryStart").value||null):null,end_time:kind==="event"?(el("entryEnd").value||null):null,
      completed:old?.completed||false,amount:kind==="transaction"?Number(el("entryAmount").value):0,category:kind==="transaction"?el("entryCategory").value:""};
    if(!payload.title){toast("제목을 입력하십시오.",true);return;}
    if(kind!=="note"&&!payload.event_date){toast("날짜를 입력하십시오.",true);return;}
    const google=kind==="event"&&el("entrySource").value==="google";
    const url=google?"/api/planner/google/events":"/api/planner/entries";
    const path=old?(url+"/"+encodeURIComponent(old.id)):url;
    el("saveEntry").disabled=true;
    try {
      await api(path,{method:old?"PUT":"POST",body:JSON.stringify(payload)});
      el("editor").close();toast("저장했습니다.");await load();
    } catch(err) {toast(err.message,true);}
    finally {el("saveEntry").disabled=false;}
  }
  async function removeEntry() {
    const old=state.editing;
    if(!old||!window.confirm("이 항목을 삭제하시겠습니까?"))return;
    const url=old.source==="google"?"/api/planner/google/events/":"/api/planner/entries/";
    try {await api(url+encodeURIComponent(old.id),{method:"DELETE"});el("editor").close();toast("삭제했습니다.");await load();}
    catch(e){toast(e.message,true);}
  }
  async function toggleTask(id,checked) {
    const item=state.local.find(x=>x.id===id&&x.kind==="task");if(!item)return;
    const data={...item,completed:checked};
    try {await api("/api/planner/entries/"+id,{method:"PUT",body:JSON.stringify(data)});item.completed=checked;render();}
    catch(e){toast(e.message,true);render();}
  }
  document.addEventListener("click", (e)=>{
    const tab=e.target.closest("[data-tab]");
    if(tab){setTab(tab.dataset.tab);return;}
    const dated=e.target.closest("[data-date]");
    if(dated){state.day=dated.dataset.date;const p=state.day.split("-");if(+p[0]!==state.year||+p[1]!==state.month+1){state.year=+p[0];state.month=+p[1]-1;load();}else render();return;}
    const newBtn=e.target.closest("[data-new]");
    if(newBtn){openEditor(newBtn.dataset.new);return;}
    const edit=e.target.closest("[data-edit]");
    if(edit){const item=state.local.find(x=>x.id===Number(edit.dataset.edit));if(item)openEditor(item.kind,item);return;}
    const agenda=e.target.closest("[data-event-index]");
    if(agenda){const matches=allEvents().filter(x=>x.event_date===state.day);const item=matches[+agenda.dataset.eventIndex];if(item)openEditor("event",item);return;}
    const filter=e.target.closest("[data-filter]");
    if(filter){state.filter=filter.dataset.filter;renderTasks();return;}
  });
  document.addEventListener("change", (e)=>{if(e.target.matches("[data-check]"))toggleTask(Number(e.target.dataset.check),e.target.checked);});
  el("prevMonth").onclick=()=>{const d=new Date(state.year,state.month-1,1);state.year=d.getFullYear();state.month=d.getMonth();load();};
  el("nextMonth").onclick=()=>{const d=new Date(state.year,state.month+1,1);state.year=d.getFullYear();state.month=d.getMonth();load();};
  el("goToday").onclick=()=>{const t=new Date();state.year=t.getFullYear();state.month=t.getMonth();state.day=localDay(t);load();};
  el("prevMoney").onclick=()=>{const d=new Date(state.year,state.month-1,1);state.year=d.getFullYear();state.month=d.getMonth();load();};
  el("nextMoney").onclick=()=>{const d=new Date(state.year,state.month+1,1);state.year=d.getFullYear();state.month=d.getMonth();load();};
  el("addBtn").onclick=()=>openEditor(({calendar:"event",tasks:"task",notes:"note",money:"transaction"})[state.tab]);
  el("addDay").onclick=()=>openEditor("event");
  el("closeEditor").onclick=()=>el("editor").close();
  el("cancelEditor").onclick=()=>el("editor").close();
  el("editorForm").onsubmit=saveEntry;
  el("removeEntry").onclick=removeEntry;
  el("googleDisconnect").onclick=async()=>{if(!confirm("NOVA에서 Google 캘린더 연결을 해제하시겠습니까?"))return;try{await api("/api/planner/google/disconnect",{method:"POST"});toast("연결을 해제했습니다.");load();}catch(e){toast(e.message,true);}};
  const query=new URLSearchParams(location.search);
  if(query.has("google")){const v=query.get("google");toast(v==="connected"?"Google Calendar가 연결되었습니다.":"Google 연결 상태: "+v,v!=="connected");history.replaceState(null,"","/calendar");}
  load();
})();
