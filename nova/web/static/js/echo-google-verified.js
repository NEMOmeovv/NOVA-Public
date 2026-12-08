// Owner-only Google OIDC account binding. Never treat arbitrary email labels
// from legacy ECHO profiles as Google identities.
const $ = id=>document.getElementById(id);
async function fetchJson(url,opts={}){
  const response=await fetch(url,{credentials:"same-origin",headers:{"Accept":"application/json",...(opts.headers||{})},...opts});
  const data=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(typeof data.detail==="string"?data.detail:"HTTP "+response.status);
  return data;
}
async function refresh(){
  const status=$("echoVerifiedGoogleStatus"),select=$("echoVerifiedGoogleSelect");
  try{
    const [accounts,health]=await Promise.all([
      fetchJson("/api/echo-google-browser/accounts"),
      fetchJson("/api/echo-sync/health"),
    ]);
    select.replaceChildren();
    const opt=document.createElement("option");
    opt.value="";
    opt.textContent=accounts.accounts.length?"Google 계정 선택":"Google 인증 계정 없음";
    select.append(opt);
    for(const a of accounts.accounts){
      const option=document.createElement("option");
      option.value=String(a.id);
      option.textContent=a.email;
      if(a.id===accounts.active_account_id)option.selected=true;
      select.append(option);
    }
    if(!health.google_oauth_configured){
      status.textContent="Google OAuth 미설정. 아래에서 Cloud Client ID·Secret을 등록해야 로그인할 수 있습니다.";
      $("echoVerifiedGoogleTabs").textContent="";
      return;
    }
    if(!accounts.active_account_id){
      status.textContent="Google OAuth 준비됨. Android ECHO에서 Google 로그인 후 NOVA 브라우저 계정을 선택해 주세요.";
      $("echoVerifiedGoogleTabs").textContent="";
      return;
    }
    const data=await fetchJson("/api/echo-google-browser/tabs");
    const parent=$("echoVerifiedGoogleTabs");parent.replaceChildren();
    status.textContent="선택한 계정의 열린 탭 "+data.tabs.length+"개";
    for(const item of data.tabs){
      if(!/^https?:\/\//i.test(item.url||""))continue;
      const link=document.createElement("a");link.href=item.url;
      link.target="_blank";link.rel="noopener noreferrer";
      link.textContent=(item.title||item.url)+" · "+(item.device_id||"NOVA");
      parent.append(link,document.createElement("br"));
    }
  }catch(error){status.textContent="Google 계정 연동 오류: "+error.message;}
}
$("echoVerifiedGoogleBindForm")?.addEventListener("submit",async event=>{
  event.preventDefault();
  const accountId=Number($("echoVerifiedGoogleSelect").value);
  if(!Number.isSafeInteger(accountId)||accountId<=0)return;
  if(!confirm("NOVA Chromium의 계정별 저장소를 선택한 Google 계정으로 전환할까요?"))return;
  try{
    await fetchJson("/api/echo-google-browser/bind",{method:"POST",
      headers:{"Content-Type":"application/json"},body:JSON.stringify({account_id:accountId})});
    await refresh();
  }catch(error){$("echoVerifiedGoogleStatus").textContent="전환 실패: "+error.message;}
});
$("echoVerifiedGoogleUnbind")?.addEventListener("click",async()=>{
  if(!confirm("NOVA 브라우저의 Google 계정 연결을 해제할까요?"))return;
  try{
    await fetchJson("/api/echo-google-browser/binding",{method:"DELETE"});
    await refresh();
  }catch(error){$("echoVerifiedGoogleStatus").textContent="연결 해제 실패: "+error.message;}
});
if($("echoVerifiedGoogleBindForm")){
  refresh();
  $("echoConnectionRefresh")?.addEventListener("click",refresh);
}
