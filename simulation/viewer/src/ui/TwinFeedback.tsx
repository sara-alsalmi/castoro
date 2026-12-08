import { useState } from "react";
import { useApp } from "../store";
import { compareLoader } from "./Castor";
import type { Lang } from "./lang";

/** Over the twin: what the colours mean, the Before / After switch, and the card after a decision. */
const T = {
  en: {
    legend: "Check results",
    PASS: "PASS", FAIL: "FAIL", "NEEDS DATA": "NEEDS DATA", changed: "Changed, not checked", applied: "Applied change",
    before: "Before", after: "After", compare: "Show the plant before or after this change",
    applied_h: (cr: string) => `${cr} applied`, saved: "new version saved", savedDemo: "demo version saved, not plant data", rejected_h: (cr: string) => `${cr} rejected`,
    none: "no change applied", report: "View report", close: "Close",
  },
  ar: {
    legend: "نتائج الفحص",
    PASS: "مقبول", FAIL: "غير مقبول", "NEEDS DATA": "تنقصه بيانات", changed: "متغيّر ولم يُفحص", applied: "تغيير مُطبَّق",
    before: "قبل", after: "بعد", compare: "عرض المصنع قبل هذا التغيير أو بعده",
    applied_h: (cr: string) => `طُبِّق ${cr}`, saved: "حُفظت نسخة جديدة", savedDemo: "حُفظت نسخة تجريبية، ليست بيانات المصنع", rejected_h: (cr: string) => `رُفض ${cr}`,
    none: "لم يُطبَّق أي تغيير", report: "عرض التقرير", close: "إغلاق",
  },
} as const;

const SWATCH: Record<string, string> = { PASS: "pass", FAIL: "fail", "NEEDS DATA": "needs", changed: "changed", applied: "applied" };

export function TwinFeedback() {
  const lang = useApp((s) => s.lang);
  const sheetId = useApp((s) => s.sheetId);
  const crArea = useApp((s) => s.crArea);
  const applied = useApp((s) => s.applied);
  const compareCr = useApp((s) => s.compareCr);
  const compare = useApp((s) => s.compare);
  const show = useApp((s) => s.compareShow);
  const decision = useApp((s) => s.decision);
  const reviewOpen = useApp((s) => s.reviewOpen);
  const set = useApp((s) => s.set);
  const [loading, setLoading] = useState(false);
  if (reviewOpen) return null;
  const t = T[lang as Lang] ?? T.en;

  // legend: only the colours on screen
  const ran = new Set((crArea?.results ?? []).map((r) => r.verdict).filter((v) => v in SWATCH));
  const keys = [...(["FAIL", "NEEDS DATA", "PASS"] as const).filter((v) => ran.has(v))] as string[];
  if (crArea && crArea.changedNodes.length + crArea.changedEdges.length > 0) keys.push("changed");
  if (!crArea && applied) keys.push("applied");

  const pick = async (side: "before" | "after") => {
    if (!compareCr || !sheetId) return;
    if (!compare || compare.cr !== compareCr) {
      setLoading(true);
      await compareLoader.current?.(sheetId, compareCr);
      setLoading(false);
    }
    set({ compareShow: side });
  };

  const dt = decision ? (T[decision.lang] ?? T.en) : t;
  return (
    <>
      {(keys.length > 0 || compareCr) && (
        <div className="twin-legend" dir={lang === "ar" ? "rtl" : "ltr"}>
          {compareCr && (
            <div className="seg" role="group" aria-label={t.compare} title={t.compare}>
              {(["before", "after"] as const).map((side) => (
                <button key={side} className={show === side && compare?.cr === compareCr ? "on" : ""} aria-pressed={show === side}
                  disabled={loading} onClick={() => void pick(side)}>{t[side]}</button>
              ))}
            </div>
          )}
          {keys.length > 0 && (
            <ul aria-label={t.legend}>
              {keys.map((k) => (
                <li key={k}><i className={`sw ${SWATCH[k]}`} />{t[k as keyof typeof t] as string}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {decision && (
        <div className={`decision-card ${decision.decision}`} dir={decision.lang === "ar" ? "rtl" : "ltr"} role="status">
          <div className="dc-h">
            <b>{decision.decision === "approved" ? dt.applied_h(decision.cr) : dt.rejected_h(decision.cr)}</b>
            <span className="dot">·</span>
            <span>{decision.decision === "approved" ? (decision.demo ? dt.savedDemo : dt.saved) : dt.none}</span>
            <span className="dot">·</span>
            <button className="link" onClick={() => set({ reportReq: { cr: decision.cr, tick: Date.now() } })}>{dt.report}</button>
            <button className="icon-btn sm dc-x" aria-label={dt.close} onClick={() => set({ decision: null })}>×</button>
          </div>
          {decision.decision === "approved" && (
            <div className="dc-b">
              <span className="dc-item">{decision.item}</span>
              <span className="dc-from">{decision.from}</span>
              <span className="dc-arrow" aria-hidden>{decision.lang === "ar" ? "←" : "→"}</span>
              <span className="dc-to">{decision.to}</span>
            </div>
          )}
        </div>
      )}
    </>
  );
}
