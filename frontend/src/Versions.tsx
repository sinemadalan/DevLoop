import { useEffect, useRef, useState } from "react";
import { Maximize2, Minimize2, Copy, Check } from "lucide-react";
import { createPortal } from "react-dom";
import { Monitor, Smartphone, Heart, Eye, Code2, ListChecks, GitCompareArrows, MapPin } from "lucide-react";
import { httpClient } from "./api/client";
import type {Run,RunMode} from "./api/tracking";
import sampleRun from "../../contracts/fixtures/run_completed.json";
import type { Translate } from "./main";
import versions from "../../contracts/fixtures/versions_list.json";
import files from "../../contracts/fixtures/version_files.json";
import source from "../../contracts/fixtures/version_file_content.json";
import passed from "../../contracts/fixtures/report_passed.json";
import failed from "../../contracts/fixtures/report_failed.json";
import diff from "../../contracts/fixtures/diff.json";

type Version = (typeof versions.items)[number];
type Tab = "preview" | "code" | "report" | "diff";
function Demo({ t }: { t: Translate }) {
  const [category, setCategory] = useState(-1);
  const [saved, save] = useState<number[]>([]);
  const cards = [
    {
      title: t("Galata Caz Dörtlüsü", "Galata Jazz Quartet"),
      venue: "Nardis",
      date: "14.12 · 21:30",
      image: "jazz",
    },
    {
      title: t("Işık ve Madde", "Light and Matter"),
      venue: "Karaköy Modern",
      date: "15.12 · 11:00",
      image: "gallery",
    },
  ];
  return (
    <article className="guide">
      <div className="guide-masthead"><small>{t("ŞEHİR REHBERİ", "CITY GUIDE")}</small><span><MapPin size={13}/> İstanbul</span></div>
      <h1>{t("İstanbul’da bu hafta", "This week in Istanbul")}</h1>
      <nav>
        {[t("Tümü", "All"), t("Müzik", "Music"), t("Sergi", "Exhibitions")].map(
          (s, i) => (
            <button
              key={i}
              aria-pressed={category === i - 1}
              onClick={() => setCategory(i - 1)}
            >
              {s}
            </button>
          ),
        )}
      </nav>
      <div className="cards">
        {cards.map(
          (c, i) =>
            (category === -1 || category === i) && (
              <section key={i}>
                <img src={"/demo/" + c.image + ".jpg"} alt={c.title} />
                <time>{c.date}</time>
                <div>
                  <h2>{c.title}</h2>
                  <p><MapPin size={13}/>{c.venue}</p>
                  <button
                    className="favorite-action"
                    aria-label={t("Favori", "Favorite") + " · " + c.title}
                    aria-pressed={saved.includes(i)}
                    onClick={() =>
                      save(
                        saved.includes(i)
                          ? saved.filter((n) => n !== i)
                          : [...saved, i],
                      )
                    }
                  >
                    <Heart size={15} fill={saved.includes(i) ? "currentColor" : "none"} />
                  </button>
                </div>
              </section>
            ),
        )}
      </div>
    </article>
  );
}

function DiffView({ patch }: { patch: string }) {
  const lines = patch.split("\n");
  return (
    <pre className="diff-code">
      {lines.map((line, i) => {
        const cls =
          line.startsWith("+++") || line.startsWith("---")
            ? "diff-meta"
            : line.startsWith("@@")
              ? "diff-hunk"
              : line.startsWith("+")
                ? "diff-add"
                : line.startsWith("-")
                  ? "diff-del"
                  : "";
        return (
          <span key={i} className={"diff-line " + cls}>
            {line}
            {i < lines.length - 1 ? "\n" : ""}
          </span>
        );
      })}
    </pre>
  );
}

function preferredFile(paths: string[]) {
  return (
    paths.find((p) => p === "src/App.tsx") ??
    paths.find((p) => p.startsWith("src/")) ??
    paths[0] ??
    ""
  );
}

export function Versions({
  starter,
  projectId,
  id,
  select,
  t,
  mock,
  base,
  refresh,
  reference,
  historyHost,
}: {
  projectId: string;
  starter: import("react").ReactNode;
  id: string;
  select: (id: string) => void;
  t: Translate;
  mock: boolean;
  base: string;
  refresh: string;
  reference: string;
  historyHost: HTMLElement | null;
}) {
  const [items, setItems] = useState<Version[]>([]);
  const [tab, setTab] = useState<Tab>("preview");
  const [mobile, size] = useState(false);
  const frame = useRef<HTMLDivElement>(null);
  const [expanded, expand] = useState(false);
  const [fallbackExpanded, setFallbackExpanded] = useState(false);
  useEffect(()=>{
    const sync=()=>{
      const active = !!frame.current && document.fullscreenElement===frame.current;
      expand(active);
      if (active) setFallbackExpanded(false);
    };
    const onKey=(e:KeyboardEvent)=>{ if(e.key==="Escape") setFallbackExpanded(false); };
    document.addEventListener("fullscreenchange",sync);
    document.addEventListener("keydown",onKey);
    return ()=>{
      document.removeEventListener("fullscreenchange",sync);
      document.removeEventListener("keydown",onKey);
    };
  },[]);
  const isExpanded = expanded || fallbackExpanded;
  const [file, pick] = useState("");
  const [paths, setPaths] = useState<string[]>([]);
  const [content, show] = useState("");
  const [binaryFile, setBinaryFile] = useState(false);
  const [copied, setCopied] = useState(false);
  const [report, setReport] = useState<typeof passed>();
  const [changes, setDiff] = useState<typeof diff>();
  const [error, fail] = useState(false);
  const [listError, listFail] = useState(false);
  const selectedRef = useRef(id);
  selectedRef.current = id;
  const root = base.replace(/\/$/, "") + "/versions/" + encodeURIComponent(id);
  useEffect(() => {
    let current = true;
    const result = mock
      ? Promise.resolve({
          items: versions.items.filter((v) => v.project_id === projectId),
        })
      : httpClient(base)<{ items: Version[] }>(
          "/projects/" + encodeURIComponent(projectId) + "/versions",
        );
    result
      .then(({ items }) => {
        if (current) {
          listFail(false);
          setItems(items);
          const cur = selectedRef.current;
          if (!cur || !items.some((v) => v.id === cur)) {
            select(items[0]?.id ?? "");
          }
        }
      })
      .catch(() => {
        if (current) listFail(true);
      });
    return () => {
      current = false;
    };
  }, [projectId, refresh, base, mock]);
  useEffect(() => {
    let current = true;
    const get = httpClient(root);
    const first = id === versions.items[0].id;
    fail(false);
    setReport(undefined);
    setDiff(undefined);
    setPaths([]);
    if (!id) return;
    async function loadTab() {
      if (tab === "code") {
        const data = mock ? files : await get<typeof files>("/files");
        if (!current) return;
        const nextPaths = data.files.map((f) => f.path);
        setPaths(nextPaths);
        pick((prev) => (prev && nextPaths.includes(prev) ? prev : preferredFile(nextPaths)));
      }
      if (tab === "report") {
        const data = mock
          ? first
            ? passed
            : failed
          : await get<typeof passed>("/report");
        if (current) setReport(data as typeof passed);
      }
      if (tab === "diff") {
        const data = mock
          ? first
            ? diff
            : undefined
          : await get<typeof diff>("/diff");
        if (current) setDiff(data);
      }
    }
    loadTab().catch(() => {
      if (current) fail(true);
    });
    return () => {
      current = false;
    };
  }, [root, tab, id, mock]);
  useEffect(() => {
    let current = true;
    setCopied(false);
    setBinaryFile(false);
    show("");
    if (tab !== "code" || !id || !file) return;
    fail(false);
    const get = httpClient(root);
    const first = id === versions.items[0].id;
    async function loadFile() {
      if (mock) {
        const body = first && file === source.path ? source.content : null;
        if (!current) return;
        if (body === null) {
          setBinaryFile(file.endsWith(".png"));
          fail(!file.endsWith(".png"));
        } else {
          show(body);
        }
        return;
      }
      const response = await get<{ path: string; content: string | null; binary?: boolean }>(
        "/files?path=" + encodeURIComponent(file),
      );
      if (!current) return;
      if (response.binary || response.content === null) {
        setBinaryFile(true);
        show("");
      } else {
        setBinaryFile(false);
        show(response.content);
      }
    }
    loadFile().catch(() => {
      if (current) fail(true);
    });
    return () => {
      current = false;
    };
  }, [root, tab, file, id, mock]);
  const version = items.find((v) => v.id === id);
  const owner = version?.run_id;
  const [sourceRun, setSourceRun] = useState<{id:string;mode:RunMode;reference_url?:string|null}>();
  useEffect(()=>{
    if (!owner || mock) return;
    const controller=new AbortController();
    httpClient(base)<Run>("/runs/"+encodeURIComponent(owner),{signal:controller.signal})
      .then(run=>{if(!controller.signal.aborted && run.id===owner && run.project_id===projectId) setSourceRun(run)})
      .catch(()=>{if(!controller.signal.aborted) setSourceRun(undefined)});
    return ()=>controller.abort();
  },[owner,projectId,base,mock]);
  const versionMode = mock && owner===sampleRun.id ? sampleRun.mode : sourceRun?.id===owner ? sourceRun?.mode : undefined;
  const effectiveReference =
    reference ||
    (sourceRun?.id === owner && sourceRun?.reference_url
      ? base.replace(/\/+$/, "") + sourceRun.reference_url
      : "");
  const sidebar = historyHost ?? document.getElementById("version-history");
  const versionState = (value:string) => ({
    passed:t("Geçti","Passed"), failed:t("Başarısız","Failed"), not_run:t("Çalıştırılmadı","Not run"),
    review_required:t("İnceleme gerekli","Review required"), created:t("Oluşturuldu","Created"), testing:t("Test ediliyor","Testing")
  }[value] ?? value);
  return (
    <div className="canvas">
      <div className="toolbar">
        <nav>
          {(["preview", "code", "report", "diff"] as const).map((key, i) => (
            <button
              className={tab === key ? "active" : ""}
              aria-pressed={tab === key}
              key={key}
              onClick={() => setTab(key)}
            >
              {[<Eye size={15}/>,<Code2 size={15}/>,<ListChecks size={15}/>,<GitCompareArrows size={15}/>][i]}
              {
                [
                  t("Önizleme", "Preview"),
                  t("Kod", "Code"),
                  t("Test raporu", "Test report"),
                  t("Farklar", "Diff"),
                ][i]
              }
            </button>
          ))}
        </nav>
        <div className="toolbar-meta">
          {version && <span className="version-caption">v{version.number} · {versionState(version.status)}{versionMode && " · "+versionMode}{mock && " · "+t("Örnek veri","Demo data")}</span>}
          {version && !mock && (
            <a className="export-link" href={root + "/export"}>{t("ZIP indir", "Download ZIP")}</a>
          )}
        </div>
        {sidebar && items.length>0 && createPortal(<section className="history"><h3>{t("Sürümler","Versions")}</h3>{items.map(v=><button key={v.id} aria-pressed={v.id===id} onClick={()=>{select(v.id);pick("")}}>
          <strong>v{v.number}</strong><span>{versionState(v.status)}{mock && " · "+t("Örnek","Demo")}<small>{new Date(v.created_at).toLocaleString(t("tr-TR","en-GB"),{day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"})}</small></span>
        </button>)}</section>,sidebar)}
      </div>
      {listError || error ? (
        <p role="alert">{t("Veri alınamadı.", "Data unavailable.")}</p>
      ) : null}
      {!version ? (
        listError ? null : starter
      ) : (
        <>
          {tab === "preview" && (
            <div className={"preview-stage" + (fallbackExpanded ? " expanded" : "")} ref={frame}>
              <div className="device-picker" role="group" aria-label={t("Önizleme boyutu", "Preview size")}>
                <button aria-pressed={!mobile} onClick={() => size(false)}><Monitor size={16}/>{t("Masaüstü", "Desktop")}</button>
                <button aria-pressed={mobile} onClick={() => size(true)}><Smartphone size={16}/>{t("Mobil", "Mobile")}</button>
                <button aria-pressed={isExpanded} onClick={async()=>{
                  if (fallbackExpanded) { setFallbackExpanded(false); return; }
                  if (expanded) { try { await document.exitFullscreen(); } catch { setFallbackExpanded(false); } return; }
                  if (document.fullscreenEnabled && frame.current?.requestFullscreen) {
                    try {
                      await Promise.race([
                        frame.current.requestFullscreen(),
                        new Promise((resolve) => window.setTimeout(resolve, 150)),
                      ]);
                      if (document.fullscreenElement === frame.current) return;
                    } catch { /* Fall back to in-page expansion */ }
                  }
                  setFallbackExpanded(true);
                }}>
                  {isExpanded?<Minimize2 size={16}/>:<Maximize2 size={16}/>}
                  {isExpanded?t("Tam ekrandan çık","Exit full screen"):t("Tam ekran","Full screen")}
                </button>
              </div>
              <div className={effectiveReference ? "comparison" : ""}>
              {effectiveReference && <figure><figcaption>{t("Seçilen referans","Selected reference")}</figcaption><img src={effectiveReference} alt={t("Referans görsel","Reference image")}/></figure>}
              <div className={"preview " + (mobile ? "mobile" : "")}>
                {version.preview_available !== true ? (
                  <p role="status">{t("Önizleme hazırlanıyor", "Preparing preview")}</p>
                ) : mock ? (
                  <Demo t={t} />
                ) : (
                  <iframe
                    sandbox="allow-scripts allow-forms"
                    title={t("Uygulama önizlemesi", "Application preview")}
                    src={root + "/preview"}
                  />
                )}
              </div>
              </div>
            </div>
          )}
          {tab === "code" && (
            <div className="code-panel">
              <div className="code-bar">
                <nav className="file-tabs" aria-label={t("Kaynak dosyalar", "Source files")}>
                  {paths.map((p) => (
                    <button
                      key={p}
                      className={file === p ? "active" : ""}
                      aria-pressed={file === p}
                      onClick={() => pick(p)}
                    >
                      {p}
                    </button>
                  ))}
                </nav>
                {file && !binaryFile && content && (
                  <button
                    type="button"
                    className="copy-code"
                    onClick={async () => {
                      try {
                        await navigator.clipboard.writeText(content);
                        setCopied(true);
                        window.setTimeout(() => setCopied(false), 1800);
                      } catch { /* Clipboard unavailable */ }
                    }}
                  >
                    {copied ? <Check size={14} /> : <Copy size={14} />}
                    {copied ? t("Kopyalandı", "Copied") : t("Kopyala", "Copy")}
                  </button>
                )}
              </div>
              {binaryFile ? (
                <p className="code-note">{t("İkili dosya metin olarak görüntülenemez.", "Binary files cannot be displayed as text.")}</p>
              ) : (
                <pre>{content}</pre>
              )}
            </div>
          )}
          {tab === "report" && report && (
            <>
              <h2>
                {t("Test raporu", "Test report")} · v{version.number}
              </h2>
              <p>
                {t("Tur", "Round")} {report.round} · {report.duration_ms} ms
              </p>
              <strong>{report.checks.filter(c=>c.status==="passed").length}/{report.checks.length} {t("kontrol geçti","checks passed")}</strong>
              {[...report.checks].sort((a,b)=>Number(b.status==="failed")-Number(a.status==="failed")).map((c) => (
                <details key={c.id}>
                  <summary>
                    {c.requirement_id} · {versionState(c.status)}
                  </summary>
                  <p>
                    {t("Beklenen", "Expected")} · {c.expected}
                  </p>
                  <p>
                    {t("Gözlenen", "Observed")} · {c.observed}
                  </p>
                  {!mock && c.evidence_ids.map(eid=>{
                    const art = report.artifacts.find(a=>a.id===eid);
                    const url = root+"/artifacts/"+encodeURIComponent(eid);
                    return (
                      <p key={eid}>
                        <a href={url} target="_blank" rel="noopener noreferrer">{art?.path ?? t("Kanıtı aç","Open evidence")}</a>
                      </p>
                    );
                  })}
                </details>
              ))}
              <details><summary>{t("Tasarım planı","Design plan")}</summary>
                {report.design_spec.pages.map(p=><p key={p.route}><code>{p.route}</code> · {p.purpose}</p>)}
              </details>
              <h3>{t("Bulgular","Findings")}</h3>
              {report.findings.length ? report.findings.map((f,i)=><p key={i}>{f}</p>) : <p>{t("Bulgu kaydedilmedi.","No findings recorded.")}</p>}
              {!mock && report.artifacts.length > 0 && (
                <div className="artifact-gallery">
                  {report.artifacts.map((a) => {
                    const url = root + "/artifacts/" + encodeURIComponent(a.id);
                    return a.kind === "screenshot" ? (
                      <figure className="artifact-shot" key={a.id}>
                        <a href={url} target="_blank" rel="noopener noreferrer">
                          <img src={url} alt={a.path} loading="lazy" />
                        </a>
                        <figcaption>
                          <a href={url} target="_blank" rel="noopener noreferrer">{a.path}</a>
                        </figcaption>
                      </figure>
                    ) : (
                      <p key={a.id}>
                        <a href={url} target="_blank" rel="noopener noreferrer">{a.path}</a>
                      </p>
                    );
                  })}
                </div>
              )}
            </>
          )}
          {tab === "diff" && !error &&
            (changes && changes.changes.length > 0 ? (
              changes.changes.map((c) => (
                <section key={c.path}>
                  <h3>{c.path}</h3>
                  <DiffView patch={c.unified_diff} />
                </section>
              ))
            ) : (
              <p>{changes
                ? t("Bu sürümde dosya değişikliği yok.", "No files changed in this version.")
                : mock ? t("Bu sürüm için örnek fark kaydı yok.", "No sample diff is available for this version.")
                       : t("Farklar yükleniyor…", "Loading changes…")}</p>
            ))}
        </>
      )}
    </div>
  );
}
