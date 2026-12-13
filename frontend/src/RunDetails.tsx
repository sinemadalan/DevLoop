import { useEffect, useState } from "react";
import type { Run } from "./api/tracking";
import type { Translate } from "./main";

export function Elapsed({start,end,t}:{start:number;end:number|null;t:Translate}) {
  const [now,setNow]=useState(Date.now);
  useEffect(()=>{
    if(end!==null) return;
    setNow(Date.now());
    const timer=window.setInterval(()=>setNow(Date.now()),1000);
    return ()=>window.clearInterval(timer);
  },[start,end]);
  const seconds=Math.max(0,Math.floor(((end ?? now)-start)/1000));
  return <p className="run-elapsed">{t("Geçen süre","Elapsed time")} <time role="timer" aria-live="off">{Math.floor(seconds/60)}:{String(seconds%60).padStart(2,"0")}</time></p>;
}

export function RunFailure({error,t}:{error:NonNullable<Run["error"]>;t:Translate}) {
  const explanations:Record<string,[string,string]>={
    SCHEMA_ERROR:["Modelin yanıtı beklenen biçimde değildi.","The model response did not match the expected format."],
    PROVIDER_TIMEOUT:["Model sağlayıcısı zamanında yanıt vermedi.","The model provider did not respond in time."],
    ISOLATION_UNAVAILABLE:["Güvenli çalıştırma ortamı hazır değil. Ekipten Docker runner durumunu kontrol etmesini isteyin.","The isolated environment is unavailable. Ask the team to check the Docker runner."],
  };
  const explanation=Object.hasOwn(explanations,error.code)?t(...explanations[error.code]):t("Çalışma sırasında bir hata oluştu.","The run encountered an error.");
  return <div className="run-failure" role="alert"><strong>{explanation}</strong><code>{error.code}</code><p>{error.message}</p></div>;
}
