import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Layers, Folder, FolderOpen, ArrowUp, LoaderCircle, ImagePlus, Plus, Activity } from "lucide-react";
import { ApiError, createApi, type Project } from "./api/client";
import { prepareSubmission } from "./api/submission";
import { runTracker, type RunMode, type Run } from "./api/tracking";
import {Elapsed, RunFailure} from "./RunDetails";
import events from "../../contracts/fixtures/events.json";
import { Versions } from "./Versions";
import "./studio.css";

export const mock = import.meta.env.VITE_USE_MOCK !== "false";
export const base =
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
const api = createApi({ mode: mock ? "mock" : "real", baseUrl: base });
export type Translate = (tr: string, en: string) => string;

function statusLabel(status: string, t: Translate) {
  const labels: Record<string, [string, string]> = {
    queued: ["Sırada", "Queued"], planning: ["Planlanıyor", "Planning"],
    coding: ["Kod yazılıyor", "Coding"], testing: ["Test ediliyor", "Testing"],
    correcting: ["Düzeltiliyor", "Correcting"], completed: ["Tamamlandı", "Completed"],
    interrupted: ["Kesintiye uğradı", "Interrupted"], cancelled: ["İptal edildi", "Cancelled"],
    failed: ["Başarısız", "Failed"], reconnecting: ["Yeniden bağlanılıyor", "Reconnecting"],
  };
  return Object.hasOwn(labels,status) ? t(...labels[status]) : status;
}

function App() {
  const [lang, language] = useState(
    localStorage.getItem("devloop.lang") === "en" ? "en" : "tr",
  );
  const t: Translate = (tr, en) => (lang === "tr" ? tr : en);
  const [projects, list] = useState<Project[]>([]);
  const [selected, select] = useState("");
  const [name, rename] = useState("");
  const [adding, add] = useState(false);
  const [error, fail] = useState<unknown>();
  const [historyHost, setHistoryHost] = useState<HTMLDivElement | null>(null);
  useEffect(() => {
    document.documentElement.lang = lang;
    localStorage.setItem("devloop.lang", lang);
  }, [lang]);
  useEffect(() => {
    const closeMenus = (target: EventTarget | null) => {
      document.querySelectorAll<HTMLDetailsElement>("details.project-menu[open]").forEach((menu) => {
        if (!(target instanceof Node) || !menu.contains(target)) menu.removeAttribute("open");
      });
    };
    const onPointer = (e: PointerEvent) => closeMenus(e.target);
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") closeMenus(null); };
    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, []);
  useEffect(() => {
    api
      .listProjects()
      .then(({ items }) => {
        list(items);
        select(items[0]?.id ?? "");
      })
      .catch(fail);
  }, []);
  const project = projects.find((item) => item.id === selected);
  return (
    <main>
      <header>
        <strong>
          <Layers size={20} /> DevLoop
        </strong>
        <span>
          {t("Çalışma alanı", "Workspace")} / {project?.name}
        </span>
        <small>{mock ? t("Örnek veri", "Demo data") : "API"}</small>
        <button onClick={() => language(lang === "en" ? "tr" : "en")}>
          <span className={lang==="tr" ? "current-lang":"other-lang"}>TR</span>
          <span className={lang==="en" ? "current-lang":"other-lang"}>EN</span>
        </button>
      </header>
      <div className="layout">
        <aside>
          <div className="section">
            <h3>{t("Projeler", "Projects")}</h3>
            <button
              aria-label={t("Proje oluştur", "Create project")}
              onClick={() => add(!adding)}
            >
              <Plus size={16} />
            </button>
          </div>
          {adding && (
            <form
              className="new-project-form"
              onSubmit={async (e) => {
                e.preventDefault();
                try {
                  const p = await api.createProject(name);
                  list((prev) => [p, ...prev]);
                  select(p.id);
                  rename("");
                  add(false);
                  fail(null);
                } catch (err) {
                  fail(err);
                }
              }}
            >
              <input
                autoFocus
                aria-label={t("Proje adı", "Project name")}
                placeholder={t("Proje adı", "Project name")}
                value={name}
                onChange={(e) => rename(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Escape") { add(false); rename(""); } }}
              />
              <div className="new-project-actions">
                <button type="submit">{t("Oluştur", "Create")}</button>
                <button type="button" onClick={() => { add(false); rename(""); }}>{t("Vazgeç", "Cancel")}</button>
              </div>
            </form>
          )}
          {projects.map((p) => (<div className="project-row" key={p.id}>
            <button
              className={"project " + (p.id === selected ? "active" : "")}
              onClick={() => select(p.id)}
            >
              {p.id === selected ? <FolderOpen size={16}/> : <Folder size={16}/>}
              {p.name}
            </button>
            <details
              className="project-menu"
              onToggle={(e) => {
                if (!e.currentTarget.open) return;
                document.querySelectorAll<HTMLDetailsElement>("details.project-menu[open]").forEach((menu) => {
                  if (menu !== e.currentTarget) menu.removeAttribute("open");
                });
              }}
            >
              <summary aria-label={t("Proje işlemleri","Project actions")+" · "+p.name}>···</summary>
              <div><button disabled={!api.deleteProject} onClick={async e=>{
                e.currentTarget.closest("details")?.removeAttribute("open");
                if(!api.deleteProject || !window.confirm(t("Bu örnek proje silinsin mi?","Delete this demo project?")+"\n"+p.name)) return;
                try {
                  await api.deleteProject(p.id);
                  const remaining=projects.filter(item=>item.id!==p.id);
                  list(remaining);
                  if(selected===p.id) select(remaining[0]?.id ?? "");
                } catch(err){fail(err)}
              }}>{t("Projeyi sil","Delete project")}</button>
              {!api.deleteProject && <small>{t("API henüz proje silmeyi desteklemiyor.","The API does not support project deletion yet.")}</small>}</div>
            </details>
          </div>
          ))}
          <div id="version-history" ref={setHistoryHost}/>
        </aside>
        {!!error && (
          <p className="global-alert" role="alert">
            {error instanceof ApiError
              ? error.localize(lang === "en" ? "en" : "tr")
              : t("İstek başarısız", "Request failed")}
          </p>
        )}
        {project && <Workspace key={project.id} project={project} t={t} historyHost={historyHost} />}
        {!project && !error && !projects.length && <section className="starter"><button onClick={()=>add(true)}>{t("İlk projeni oluştur","Create your first project")}</button></section>}
      </div>
    </main>
  );
}

function Workspace({ project, t, historyHost }: { project: Project; t: Translate; historyHost: HTMLDivElement | null }) {
  const [prompt, edit] = useState("");
  const promptField = useRef<HTMLTextAreaElement>(null);
  const samples = [
    [t("Görev listesi","Task list"), t("Görev ekleme, tamamlama ve filtreleme içeren iki sayfalı görev listesi yap.", "Build a two-page task list with creation, completion and filtering.")],
    [t("Etkinlik keşfi","Event discovery"), t("Koyu temalı etkinlik keşfi oluştur. Detay, favoriler ve kategori filtresi ekle.", "Create a dark event explorer with details, favorites and category filters.")],
    [t("Ürün kataloğu","Product catalog"), t("Arama ve ürün detayları içeren bir katalog oluştur.", "Create a searchable catalog with product details.")],
  ];
  const [image, attach] = useState<File>();
  const [reference, setReference] = useState("");
  useEffect(() => {
    if (!image) { setReference(""); return; }
    const url = URL.createObjectURL(image);
    setReference(url);
    return () => URL.revokeObjectURL(url);
  }, [image]);
  const [version, selectVersion] = useState("");
  const [run, setRun] = useState(
    mock ? "" : (runTracker(base, project.id).activeRun() ?? ""),
  );
  const [log, record] = useState<{ seq: number; status: string; round: number; timestamp: string; message: string }[]>(() =>
    run && !mock ? runTracker(base, project.id).cachedEvents(run) : [],
  );
  const [status, stage] = useState("");
  const [reconnecting, setReconnecting] = useState(false);
  const [runMode, setRunMode] = useState<RunMode>();
  const [runReference, setRunReference] = useState("");
  const [revisionRun, setRevisionRun] = useState(() =>
    run && !mock ? runTracker(base, project.id).isRevision(run) : false,
  );
  const [latestRunVersion, setLatestRunVersion] = useState("");
  const lastAutoVersion = useRef("");
  const [start,setStart]=useState<number>();
  const [end,setEnd]=useState<number|null>(null);
  const [runError,setRunError]=useState<Run["error"]>(null);
  function noteProducedVersion(versionId: string | null | undefined) {
    if (!versionId) return;
    setLatestRunVersion(versionId);
    if (lastAutoVersion.current !== versionId) {
      lastAutoVersion.current = versionId;
      selectVersion(versionId);
    }
  }
  function applyRun(r:Run) {
    stage(r.status);setRound(r.round);setRunMode(r.mode);setRunError(r.error);
    setStart(Date.parse(r.created_at));setEnd(r.finished_at ? Date.parse(r.finished_at) : null);
    setRunReference(r.reference_url ? base.replace(/\/+$/, "") + r.reference_url : "");
    noteProducedVersion(r.latest_version_id);
  }
  const [round, setRound] = useState(0);
  const [error, fail] = useState<unknown>();
  const [busy, wait] = useState(false);
  const retry = useRef<ReturnType<typeof prepareSubmission> | null>(null);
  useEffect(() => {
    retry.current = null;
  }, [prompt, image, version]);
  useEffect(() => {
    if (!run) return;
    const controller = new AbortController();
    setReconnecting(false);
    if (mock) {
      const timers = events.map((event, i) =>
        window.setTimeout(
          () => {
            stage(event.status);
            if(["completed","failed","cancelled","interrupted"].includes(event.status)) setEnd(Date.now());
            setRound(event.round);
            record((old) => (old.some((item) => item.seq === event.seq) ? old : [...old, event]));
          },
          350 * (i + 1),
        ),
      );
      return () => timers.forEach(clearTimeout);
    }
    const tracker = runTracker(base, project.id);
    record(tracker.cachedEvents(run));
    setRevisionRun(tracker.isRevision(run));
    tracker
      .watch(
        run,
        applyRun,
        (e) => {
          setReconnecting(false);
          stage(e.status);
          noteProducedVersion(e.version_id);
          if(["completed","failed","cancelled","interrupted"].includes(e.status)){
            setEnd(Date.parse(e.timestamp));
            tracker.get(run,controller.signal).then(r=>{
              if(!controller.signal.aborted) applyRun(r);
            }).catch(err=>{if(!controller.signal.aborted) fail(err)});
          }
          setRound(e.round);
          record((old) => (old.some((item) => item.seq === e.seq) ? old : [...old, e]));
        },
        (s) => {
          setReconnecting(s === "reconnecting");
        },
        controller.signal,
      )
      .catch((err) => {
        if (!controller.signal.aborted) fail(err);
      });
    return () => controller.abort();
  }, [run, project.id]);
  const active =
    !!run &&
    !["completed", "failed", "interrupted", "cancelled"].includes(status);
  const activeReference = reference || runReference;
  async function submit() {
    try {
      wait(true);
      fail(null);
      const isRevision = Boolean(version);
      retry.current ??= prepareSubmission(base, project.id, {
        prompt,
        image,
        baseVersionId: version || undefined,
      });
      const id = mock ? crypto.randomUUID() : (await retry.current()).run_id;
      if (!mock) runTracker(base, project.id).markRevision(id, isRevision);
      stage("queued");
      setReconnecting(false);
      setRevisionRun(isRevision);
      setStart(Date.now());setEnd(null);setRunError(null);
      setRunMode(mock ? "mock" : undefined);
      setRound(0);
      record([]);
      setRun(id);
      edit("");
      attach(undefined);
      retry.current = null;
    } catch (err) {
      fail(err);
    } finally {
      wait(false);
    }
  }
  return (
    <>
      <section className="center">
        <Versions
          starter={<section className="starter"><h2>{t("Ne oluşturmak istersin?","What would you like to build?")}</h2><nav>{samples.map(([label,text])=><button key={label} onClick={()=>{edit(text);promptField.current?.focus()}}>{label}</button>)}</nav></section>}
          projectId={project.id}
          id={version}
          select={selectVersion}
          t={t}
          mock={mock}
          base={base}
          refresh={status + ":" + latestRunVersion}
          reference={activeReference}
          historyHost={historyHost}
        />
        {reference && !version && <img className="attachment" src={reference} alt={t("Seçilen referans","Selected reference")}/>}
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault();
            void submit();
          }}
        >
          <textarea ref={promptField} rows={2} aria-label={t("İstek","Prompt")}
            placeholder={version ? t("Bu sürümde neyi değiştirelim?", "What would you change in this version?") : t("Ne oluşturmak istersin?", "What would you like to build?")}
            value={prompt} onChange={e=>edit(e.target.value)}
            onKeyDown={e=>{if((e.ctrlKey || e.metaKey) && e.key==="Enter" && !active && !busy){e.preventDefault();e.currentTarget.form?.requestSubmit()}}}/>
          <div className="composer-tools">        <select aria-label={t("Örnek istek", "Sample prompt")} value="" onChange={e=>edit(e.target.value)}>
          <option value="">{t("Örnek istek seç", "Choose a sample prompt")}</option>
          {samples.map(([label,text])=><option value={text} key={label}>{label}</option>)}
        </select>
          <label title={t("Görsel ekle", "Attach image")}>
            <ImagePlus size={18} />
            <input
              type="file"
              aria-label={t("Görsel ekle", "Attach image")}
              accept="image/png,image/jpeg,image/webp"
              onChange={(e) => {
                const file=e.target.files?.[0];
                e.target.value="";
                if(!file) return;
                try {prepareSubmission(base,project.id,{prompt:"image",image:file});attach(file);fail(null)}catch(err){fail(err)}
              }}
            />
          </label>
          {image && (
            <button type="button" onClick={() => attach(undefined)}>
              {image.name} ×
            </button>
          )}
          <button className="accent" aria-busy={busy} disabled={busy || active || !prompt.trim()}>
            {busy ? <LoaderCircle className="sending-icon" size={16}/> : <ArrowUp size={16}/>}
            {busy ? t("Gönderiliyor", "Sending") : t("Gönder", "Send")}
          </button>
          </div>
        </form>
        {!!error && (
          <p role="alert">
            {error instanceof ApiError
              ? error.localize(t("tr", "en") as "tr" | "en")
              : t("İstek başarısız", "Request failed")}
          </p>
        )}
      </section>
      <aside className="right">
        <h3>
          <Activity size={16} />
          {t("Çalışma günlüğü", "Activity log")}
        </h3>
        <div className="run-state" role="status">
          {runMode && <small>{t("Koşu modu","Run mode")} · {runMode}</small>}
          <strong>{reconnecting ? statusLabel("reconnecting", t) : status ? statusLabel(status,t) : t("İstek bekleniyor", "Waiting for a request")}</strong>
          {status && <small>{round === 0 ? (revisionRun ? t("Revizyon", "Revision") : t("İlk üretim","Initial generation")) : t("Düzeltme turu","Correction round")+" "+round}</small>}
        </div>
        {start!==undefined && <Elapsed start={start} end={end} t={t}/>}
        {runError && <RunFailure error={runError} t={t}/>}
        <ol className="timeline">
          {log.map((event, i) => (
            <li key={event.seq} className={event.status==="failed" ? "failed-step" : active && i===log.length-1 ? "active-step" : ""}>
              <strong>{statusLabel(event.status,t)}</strong>
              <small><time dateTime={event.timestamp}>{new Date(event.timestamp).toLocaleTimeString(t("tr-TR","en-GB"))}</time> · {t("Tur","Round")} {event.round}</small>
              <div>{event.message}</div>
            </li>
          ))}
        </ol>
        {active && (
          <button
            onClick={async () => {
              try {
                if (mock) {
                  setRun("");
                  setEnd(Date.now());
                  stage("cancelled");
                } else applyRun(await runTracker(base, project.id).cancel(run));
              } catch (err) {
                fail(err);
              }
            }}
          >
            {t("İptal et", "Cancel")}
          </button>
        )}
      </aside>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);

