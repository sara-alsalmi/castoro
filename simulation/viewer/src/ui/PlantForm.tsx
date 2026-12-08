import { useEffect, useMemo, useState, type FormEvent } from "react";
import { plantForm, savePlant, type PlantField, type PlantForm as Form } from "../agent/agent";
import { Bidi, fmt, STR, type Lang } from "./CastorMessage";

/** Plant data, once per sheet: the values the core checks need. A change request then asks only what is empty. */
export function PlantForm({ sheetId, lang, onClose }: { sheetId: string; lang: Lang; onClose: () => void }) {
  const t = STR[lang];
  const rtl = lang === "ar";
  const [form, setForm] = useState<Form | null | undefined>(undefined);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");

  useEffect(() => {
    let live = true;
    void plantForm(sheetId, lang).then((f) => { if (live) setForm(f); });
    return () => { live = false; };
  }, [sheetId, lang]);

  // one group per item, in the server's order (plant, then each pump and its discharge line)
  const groups = useMemo(() => {
    const out: { tag: string; fields: PlantField[] }[] = [];
    for (const f of form?.fields ?? []) {
      const g = out.find((x) => x.tag === f.item_tag);
      if (g) g.fields.push(f); else out.push({ tag: f.item_tag, fields: [f] });
    }
    return out;
  }, [form]);

  const value = (f: PlantField) => edits[f.field_id] ?? (f.stored ? String(f.stored.value) : "");
  const changed = Object.entries(edits).filter(([id, v]) => {
    const f = form?.fields.find((x) => x.field_id === id);
    return f && v.trim() !== (f.stored ? String(f.stored.value) : "");
  });

  const onSave = async (e: FormEvent) => {
    e.preventDefault();
    if (!changed.length) return;
    setBusy(true);
    const r = await savePlant(sheetId, Object.fromEntries(changed), lang);
    setBusy(false);
    if (!r) { setNote(t.plantDown); return; }
    const bad = r.errors ?? {};
    setForm(r);
    setEdits(Object.fromEntries(changed.filter(([id]) => bad[id])));     // keep what was refused, to fix it
    setNote(fmt(t.plantSaved, { n: r.saved ?? 0 }) + (Object.keys(bad).length ? ` ${fmt(t.plantRefused, { n: Object.keys(bad).length })}` : ""));
    if (!Object.keys(bad).length) setTimeout(onClose, 700);              // all accepted: show the note, then close
  };

  return (
    <div className="castor-report plant-form" role="dialog" aria-label={t.plantTitle}>
      <header>
        <b><Bidi text={t.plantTitle} rtl={rtl} /></b>
        {form && <small className="plant-count">{fmt(t.plantFilled, { n: form.filled, total: form.total })}</small>}
        <button className="icon-btn sm" onClick={onClose} title={t.close} aria-label={t.close}>
          <svg className="ic" width={14} height={14} viewBox="0 0 24 24" aria-hidden><path d="M6 6l12 12M18 6 6 18" /></svg>
        </button>
      </header>
      <form className="castor-report-body" onSubmit={onSave}>
        <p className="plant-intro"><Bidi text={t.plantIntro} rtl={rtl} /></p>
        {form === undefined && <p>…</p>}
        {form === null && <p><Bidi text={t.plantDown} rtl={rtl} /></p>}
        {form && form.total === 0 && <p><Bidi text={t.plantNone} rtl={rtl} /></p>}
        {groups.map((g) => (
          <fieldset key={g.tag} className="plant-group">
            <legend dir="ltr">{g.tag === "plant" ? t.plantWhole : g.tag}</legend>
            {g.fields.map((f) => {
              const err = form?.errors?.[f.field_id];
              const id = `plant-${f.field_id}`;
              const unit = f.unit && f.unit !== "-" ? f.unit : "";
              return (
                <label key={f.field_id} className={`plant-row${err ? " bad" : ""}`} htmlFor={id}>
                  <span className="plant-label"><Bidi text={f.label} rtl={rtl} /></span>
                  <span className="plant-input">
                    {f.input_type === "choice" ? (
                      <select id={id} value={value(f)} onChange={(e) => setEdits((x) => ({ ...x, [f.field_id]: e.target.value }))}>
                        <option value="">—</option>
                        {(f.choices ?? []).map((c) => <option key={c} value={c}>{c}</option>)}
                      </select>
                    ) : (
                      <input id={id} dir="ltr" inputMode={f.input_type === "number" ? "decimal" : "text"} value={value(f)}
                        placeholder={f.format ?? ""} onChange={(e) => setEdits((x) => ({ ...x, [f.field_id]: e.target.value }))} />
                    )}
                    {unit && <small className="plant-unit" dir="ltr">{unit}</small>}
                  </span>
                  {err && <small className="plant-err"><Bidi text={err} rtl={rtl} /></small>}
                  {!err && f.stored && <small className="plant-src">{fmt(t.plantStored, { at: f.stored.at })}</small>}
                </label>
              );
            })}
          </fieldset>
        ))}
        {form && form.total > 0 && (
          <div className="plant-actions">
            <button type="submit" className="chip act-confirm" disabled={busy || !changed.length}>{t.plantSave}</button>
            {note && <small role="status"><Bidi text={note} rtl={rtl} /></small>}
          </div>
        )}
      </form>
    </div>
  );
}
