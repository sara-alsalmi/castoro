import castoroLogo from "../assets/brand/castoro.webp";

/** Print / Save as PDF: the report as an A4 document, with a header, page numbers and a sign-off block. */

const TXT = {
  en: {
    doc: "Management of Change · technical screening report",
    page: "Page",
    of: "of",
    sign: "Sign-off",
    role: "Role", name: "Name", signature: "Signature", date: "Date",
    roles: ["Screening (Súndoq, automated)", "Reviewed by (process engineer)", "Approved by (MOC authority)"],
    auto: "automated screening, no signature",
  },
  ar: {
    doc: "إدارة التغيير · تقرير الفحص الفني الأولي",
    page: "صفحة",
    of: "من",
    sign: "التوقيعات",
    role: "الدور", name: "الاسم", signature: "التوقيع", date: "التاريخ",
    roles: ["الفحص (سُندُق، آلي)", "المراجعة (مهندس العمليات)", "الاعتماد (صاحب صلاحية التغيير)"],
    auto: "فحص آلي، بلا توقيع",
  },
};

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);

function css(cr: string, ar: boolean, t: (typeof TXT)["en"]): string {
  const font = ar ? '"Readex Pro","Segoe UI",Tahoma,sans-serif' : '"Instrument Sans","Segoe UI",Arial,sans-serif';
  return `
@page { size: A4; margin: 16mm 15mm 18mm;
  @bottom-left { content: "${esc(cr)} · ${esc(t.doc)}"; font: 8pt ${font}; color: #5b6470; }
  @bottom-right { content: "${t.page} " counter(page) " ${t.of} " counter(pages); font: 8pt ${font}; color: #5b6470; } }
* { box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { margin: 0; font: 9.5pt/1.45 ${font}; color: #1d232a; }
.doc-head { display: flex; align-items: center; justify-content: space-between; gap: 12px;
  padding-bottom: 8px; margin-bottom: 14px; border-bottom: 2px solid #1d232a; }
.doc-head img { height: 30px; }
.doc-head span { font-size: 8.5pt; color: #5b6470; text-align: end; }
h2 { font-size: 14pt; margin: 0 0 8px; }
h3 { font-size: 10.5pt; margin: 14px 0 5px; padding-bottom: 3px; border-bottom: 1px solid #b9bfc7; break-after: avoid; }
h4 { font-size: 9.5pt; margin: 10px 0 4px; break-after: avoid; }
p { margin: 4px 0; white-space: pre-wrap; }
.bline { display: block; }
b { font-weight: 600; }
code { font: 8.5pt ui-monospace, Consolas, monospace; }
ul { margin: 4px 0; padding-inline-start: 16px; }
li { margin: 2px 0; break-inside: avoid; }
li.rp-check { list-style: none; margin-inline-start: -14px; display: flex; gap: 7px; align-items: baseline; }
.rp-box { flex: none; width: 9px; height: 9px; border: 1px solid #1d232a; }
.rp-note { margin: 8px 0; padding: 6px 9px; border: 1px solid #1d232a; }
table { border-collapse: collapse; width: 100%; margin: 6px 0; font-size: 8.5pt; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
th, td { border: 1px solid #b9bfc7; padding: 3px 6px; text-align: start; vertical-align: top; }
th { background: #eef0f2; font-weight: 600; }
h2 + .castor-table td { font-weight: 600; }
.verdict { font-weight: 700; white-space: nowrap; }
.verdict.ok { color: #1b7a3d; } .verdict.bad { color: #b3261e; } .verdict.nd { color: #9a6200; } .verdict.nr { color: #5b6470; }
.sign { margin-top: 18px; break-inside: avoid; }
.sign td { height: 26px; }
.sign td:first-child { width: 34%; }
.muted { color: #5b6470; font-size: 8pt; }
`;
}

function signOff(t: (typeof TXT)["en"]): string {
  const rows = t.roles.map((r, i) => `<tr><td>${esc(r)}</td><td>${i === 0 ? `<span class="muted">${esc(t.auto)}</span>` : ""}</td><td></td><td></td></tr>`).join("");
  return `<div class="sign"><h3>${esc(t.sign)}</h3><table><thead><tr><th>${t.role}</th><th>${t.name}</th><th>${t.signature}</th><th>${t.date}</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}

/** Open the browser's print dialog (it also saves as PDF) for the rendered report body. */
export function printReport(cr: string, lang: "en" | "ar", bodyHtml: string): void {
  const ar = lang === "ar";
  const t = TXT[lang];
  const logo = new URL(castoroLogo, location.href).href;
  const f = Object.assign(document.createElement("iframe"), { title: "print" });
  Object.assign(f.style, { position: "fixed", width: "0", height: "0", border: "0", right: "0", bottom: "0" });
  document.body.appendChild(f);
  const d = f.contentDocument!;
  d.open();
  d.write(`<!doctype html><html lang="${lang}" dir="${ar ? "rtl" : "ltr"}"><head><meta charset="utf-8"><title>${esc(cr)}</title>
<style>${css(cr, ar, t)}</style></head><body>
<header class="doc-head"><img src="${logo}" alt="Castoro"><span>${esc(t.doc)}</span></header>
${bodyHtml}
${signOff(t)}
</body></html>`);
  d.close();
  const go = () => { f.contentWindow?.focus(); f.contentWindow?.print(); setTimeout(() => f.remove(), 1000); };
  const img = d.querySelector("img");
  if (img && !img.complete) { img.onload = go; img.onerror = go; } else setTimeout(go, 100);
}
