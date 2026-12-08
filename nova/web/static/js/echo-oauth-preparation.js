// Standalone OAuth credential setup. Existing alpha.15 profile UI is unchanged.
const form=document.getElementById("echoOAuthPreparationForm");
const status=document.getElementById("echoOauthSetupStatus");
const inputId=document.getElementById("echoOauthSetupClientId");
const inputSecret=document.getElementById("echoOauthSetupSecret");
const submit=document.getElementById("echoOauthSetupSave");
async function requestConfig(method="GET", payload) {
  const opts={method,credentials:"same-origin",headers:{"Accept":"application/json"}};
  if(payload){opts.headers["Content-Type"]="application/json";opts.body=JSON.stringify(payload);}
  const response=await fetch("/api/echo-google-browser/oauth-config",opts);
  const data=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(data.detail||"서버 상태 "+response.status);
  return data;
}
async function refreshConfig() {
  try{
    const state=await requestConfig();
    status.textContent=state.configured
      ?"Google OAuth 클라이언트 설정 저장됨 · 실제 Android 로그인 테스트 필요"
      :"Google OAuth 클라이언트 설정이 아직 등록되지 않았습니다.";
  }catch(error){
    status.textContent="OAuth 설정 상태 확인 실패: "+error.message;
  }
}
form?.addEventListener("submit",async(event)=>{
  event.preventDefault();
  if(!confirm("Google OAuth Client Secret을 NOVA 비공개 서버에 저장할까요?"))return;
  submit.disabled=true;
  try{
    await requestConfig("POST",{
      client_id:inputId.value.trim(),
      client_secret:inputSecret.value.trim(),
    });
    // Never leave the secret in the browser form after use.
    inputSecret.value="";
    inputId.value="";
    status.textContent="NOVA 비공개 저장 완료. ECHO Google 로그인 실기기 검증 준비됨.";
  }catch(error) {
    status.textContent="설정 저장 실패: "+error.message;
  }finally{submit.disabled=false;}
});
if(form)refreshConfig();
