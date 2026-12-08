import { useCallback, useEffect, useRef, useState } from "react";
import { useApp } from "../store";
import { Icon } from "./chrome";
import {
  deleteUpload, listUploads, renameUpload, restoreUpload, retryUpload, uploadFileUrl, UPLOADS_CHANGED, uploadsChanged, type Upload,
} from "../agent/uploads";

const T = {
  en: {
    btn: "My drawings", title: "My drawings", sub: "Drawings you uploaded in this browser", empty: "No drawings yet. Upload a P&ID and it is kept here.",
    offline: "The agent server is not reachable, so the history cannot be loaded.", ready: "Ready", waiting: "Waiting for models", failed: "Recognition failed",
    processing: "Processing", versions: (n: number) => (n === 1 ? "1 saved version" : `${n} saved versions`), open: "Open", rename: "Rename", download: "Download",
    del: "Delete", retry: "Try again", restore: "Restore", deleted: (n: number) => `Deleted (${n})`, hide: "Hide deleted",
    confirm: "Remove it from My drawings? You can restore it from Deleted.", yes: "Delete", no: "Cancel", save: "Save", pages: (n: number) => `${n} pages`,
  },
  ar: {
    btn: "رسوماتي", title: "رسوماتي", sub: "المخططات اللي رفعتها من هذا المتصفح", empty: "ما فيه رسومات للحين. ارفع مخطط P&ID ويُحفظ هنا.",
    offline: "خادم الوكيل غير متاح، فما نقدر نعرض السجل.", ready: "جاهز", waiting: "بانتظار النماذج", failed: "تعذّر التعرّف",
    processing: "قيد المعالجة", versions: (n: number) => (n === 1 ? "نسخة محفوظة واحدة" : `${n} نسخ محفوظة`), open: "فتح", rename: "إعادة تسمية", download: "تنزيل",
    del: "حذف", retry: "إعادة المحاولة", restore: "استرجاع", deleted: (n: number) => `المحذوفة (${n})`, hide: "إخفاء المحذوفة",
    confirm: "تشيلها من رسوماتي؟ تقدر تسترجعها من المحذوفة.", yes: "حذف", no: "إلغاء", save: "حفظ", pages: (n: number) => `${n} صفحات`,
  },
};

function when(iso: string, lang: "en" | "ar"): string {
  const d = new Date(iso);
  return d.toLocaleString(lang === "ar" ? "ar-SA-u-nu-latn" : "en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function Thumb({ u }: { u: Upload }) {
  return u.kind === "pdf"
    ? <span className="dthumb pdf"><Icon name="pdf" size={20} /><small>PDF</small></span>
    : <span className="dthumb" style={{ backgroundImage: `url(${uploadFileUrl(u.id)})` }} />;
}

function Row({ u, t, current, onOpen, onChange }: {
  u: Upload; t: (typeof T)["en"]; current: boolean; onOpen: (u: Upload) => void; onChange: () => void;
}) {
  const lang = useApp((s) => s.lang);
  const [mode, setMode] = useState<"idle" | "rename" | "confirm">("idle");
  const [name, setName] = useState(u.name);
  const [busy, setBusy] = useState(false);
  const act = async (f: () => Promise<unknown>) => {
    setBusy(true);
    try { await f(); } finally { setBusy(false); setMode("idle"); onChange(); }
  };
  const chip = u.deleted_at ? null : u.status === "ready" ? ["ok", t.ready] : u.status === "processing" ? ["", t.processing]
    : u.error === "models_not_connected" ? ["wait", t.waiting] : ["bad", t.failed];
  const meta = [when(u.deleted_at ?? u.created_at, lang), u.kind === "pdf" && u.pages && u.pages > 1 ? t.pages(u.pages) : null,
    u.status === "ready" && u.versions ? t.versions(u.versions) : null].filter(Boolean).join(" · ");

  return (
    <div className={`drow${current ? " on" : ""}${u.deleted_at ? " gone" : ""}${busy ? " busy" : ""}`}>
      <button className="dmain" disabled={!!u.deleted_at || u.status !== "ready"} onClick={() => onOpen(u)}
        title={u.status === "ready" && !u.deleted_at ? t.open : undefined}>
        <Thumb u={u} />
        <span className="dmeta">
          {mode === "rename" ? null : <b dir="auto">{u.name}</b>}
          <small>{meta}</small>
        </span>
      </button>
      {mode === "rename" && (
        <form className="dedit" onSubmit={(e) => { e.preventDefault(); if (name.trim() && name !== u.name) void act(() => renameUpload(u.id, name)); else setMode("idle"); }}>
          <input autoFocus dir="auto" value={name} maxLength={120} onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setName(u.name); setMode("idle"); } }} />
          <button className="dbtn txt" type="submit">{t.save}</button>
        </form>
      )}
      {chip && mode !== "rename" && <span className={`dchip ${chip[0]}`}>{chip[1]}</span>}
      {mode === "idle" && (
        <span className="dacts">
          {u.deleted_at ? (
            <button className="dbtn txt" onClick={() => act(() => restoreUpload(u.id))}><Icon name="undo" size={14} />{t.restore}</button>
          ) : (
            <>
              {u.status === "failed" && <button className="dbtn" title={t.retry} aria-label={t.retry} onClick={() => act(() => retryUpload(u.id))}><Icon name="retry" size={14} /></button>}
              <button className="dbtn" title={t.rename} aria-label={t.rename} onClick={() => { setName(u.name); setMode("rename"); }}><Icon name="pencil" size={14} /></button>
              <a className="dbtn" title={t.download} aria-label={t.download} href={uploadFileUrl(u.id)} download={u.name}><Icon name="download" size={14} /></a>
              <button className="dbtn danger" title={t.del} aria-label={t.del} onClick={() => setMode("confirm")}><Icon name="trash" size={14} /></button>
            </>
          )}
        </span>
      )}
      {mode === "confirm" && (
        <div className="dconfirm" role="alertdialog">
          <span>{t.confirm}</span>
          <button className="dbtn txt" onClick={() => setMode("idle")}>{t.no}</button>
          <button className="dbtn txt danger" onClick={() => act(() => deleteUpload(u.id))}>{t.yes}</button>
        </div>
      )}
    </div>
  );
}

/** Header button + panel: the drawings this browser uploaded (open, rename, download, delete, restore). */
export function MyDrawings({ current, onOpen }: { current: string | null; onOpen: (u: Upload) => void }) {
  const lang = useApp((s) => s.lang);
  const t = T[lang];
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Upload[] | null>(null);
  const [gone, setGone] = useState<Upload[]>([]);
  const [showGone, setShowGone] = useState(false);
  const [offline, setOffline] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  const refresh = useCallback(async () => {
    try {
      const [a, d] = await Promise.all([listUploads(), listUploads(true)]);
      setItems(a); setGone(d); setOffline(false);
    } catch {
      setOffline(true);
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    const on = () => void refresh();
    window.addEventListener(UPLOADS_CHANGED, on);
    return () => window.removeEventListener(UPLOADS_CHANGED, on);
  }, [refresh]);
  useEffect(() => {
    if (!open) return;
    void refresh();
    const off = (e: PointerEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("pointerdown", off);
    window.addEventListener("keydown", esc);
    return () => { window.removeEventListener("pointerdown", off); window.removeEventListener("keydown", esc); };
  }, [open, refresh]);

  const changed = () => { void refresh(); uploadsChanged(); };
  const n = items?.length ?? 0;

  return (
    <div className="drawings" ref={ref}>
      <button className={`btn-ghost${open ? " on" : ""}`} onClick={() => setOpen(!open)} aria-expanded={open} title={t.btn}>
        <Icon name="drawings" size={16} /><span>{t.btn}</span>{n > 0 && <em className="dcount">{n}</em>}
      </button>
      {open && (
        <div className="drawings-menu" dir={lang === "ar" ? "rtl" : "ltr"} lang={lang}>
          <div className="dhead"><b>{t.title}</b><small>{t.sub}</small></div>
          {offline ? <p className="dempty">{t.offline}</p>
            : items === null ? <div className="dempty"><div className="spinner" /></div>
            : items.length === 0 ? <p className="dempty">{t.empty}</p>
            : <div className="dlist">{items.map((u) => <Row key={u.id} u={u} t={t} current={u.id === current} onOpen={(x) => { onOpen(x); setOpen(false); }} onChange={changed} />)}</div>}
          {gone.length > 0 && (
            <>
              <button className="dgone-toggle" onClick={() => setShowGone(!showGone)}>
                <Icon name={showGone ? "down" : "chevron"} size={13} />{showGone ? t.hide : t.deleted(gone.length)}
              </button>
              {showGone && <div className="dlist">{gone.map((u) => <Row key={u.id} u={u} t={t} current={false} onOpen={() => undefined} onChange={changed} />)}</div>}
            </>
          )}
        </div>
      )}
    </div>
  );
}
