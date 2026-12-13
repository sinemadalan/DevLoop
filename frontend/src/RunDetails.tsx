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
    PROVIDER_TIMEOUT:["Model sağlayıcısı zamanında yanıt vermedi.","The model provider did not respond in time."],
    RUN_TIMEOUT:["Çalıştırma izin verilen maksimum süreyi aştı.","The run exceeded the maximum allowed duration."],
    REVIEW_REQUIRED:["Otomatik kontroller geçti; görsel karşılaştırma insan incelemesi bekliyor.","Automated checks passed; visual comparison awaits human review."],
    PROVIDER_ERROR:["Model sağlayıcısı isteği tamamlayamadı (kota veya servis hatası).","The model provider could not complete the request (quota or service error)."],
    SCHEMA_ERROR:["Modelin yanıtı beklenen biçimde değildi.","The model response did not match the expected format."],
    BUILD_FAILED:["Üretilen kod derlenemedi. Ayrıntılar için test raporunu inceleyin.","The generated code failed to build. Check the test report for details."],
    TESTS_FAILED:["Zorunlu kontroller düzeltme turlarına rağmen geçemedi.","Mandatory checks did not pass after correction rounds."],
    ISOLATION_UNAVAILABLE:["Güvenli çalıştırma ortamı hazır değil. Ekipten Docker runner durumunu kontrol etmesini isteyin.","The isolated environment is unavailable. Ask the team to check the Docker runner."],
    INTERRUPTED:["Çalıştırma worker yeniden başlatıldığı için kesintiye uğradı.","The run was interrupted because the worker restarted."],
    INTERNAL:["Beklenmeyen bir sunucu hatası oluştu.","An unexpected server error occurred."],
  };
  const explanation=Object.hasOwn(explanations,error.code)?t(...explanations[error.code]):t("Çalışma sırasında bir hata oluştu.","The run encountered an error.");
  const review=error.code==="REVIEW_REQUIRED";
  return <div className={"run-failure"+(review?" run-review":"")} role={review?"status":"alert"}><strong>{explanation}</strong><code>{error.code}</code><p>{error.message}</p></div>;
}
