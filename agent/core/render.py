"""Chat text in English or Arabic. Tags, units and numbers stay in English.

Style: a heading line, a table or numbered list, then the next action. No emoji or decorative symbols.
"""
from __future__ import annotations

from typing import Any

T: dict[str, dict[str, str]] = {
    "en": {
        "confirm_head": "{cr} - please confirm the change ({cls})",
        "resize": "Change the {line} from {frm} to {to}, from {start} to {end}.",
        "from_mismatch": "Note: you stated {stated}; the graph holds {frm}.",
        "from_used_graph": "The checks use the graph value.",
        "from_used_stated": "The checks use the size you stated.",
        "pipes": "Pipes in the line: {n}.",
        "inline": "Items on the line: {items}.",
        "insts": "Instruments on the line: {items}.",
        "close_valve": "Close {valve} ({subtype}), state from {frm} to {to}; line from {start} to {end}.",
        "open_valve": "Open {valve} ({subtype}), state from {frm} to {to}; line from {start} to {end}.",
        "lfl": "Replace {item} ({type}) with an identical item: same {same}.",
        "lfl_missing": "Not stated as identical: {missing} (this makes it a real change).",
        "area_head": "Affected area: {n} items, {p} process pipes. Bounds: {bounds}.",
        "area_types": "By type: {types}.",
        "loops": "Control loops in the area (retuning review): {loops}.",
        "unknown_eq": "Equipment of unknown type in the area (will be asked): {items}.",
        "assumed_open": "{n} valves in the area are open only by assumption; the area treats them as open.",
        "confirm_next": "Next: reply 'confirm {cr}' to run the checks, or 'correction: ...' to change the request.",
        "corrected": "{cr} - diff rebuilt from your correction.",
        "results_head": "{cr} - screening results",
        "whatif_head": "What-if review",
        "next_approve": "Next: 'approve {cr}' saves the change as a new graph version, 'reject {cr}' drops it.",
        "checked_needs": "{n} checks still need data, so {cr} cannot be approved yet. You can reject it, or open it again when you have the values.",
        "checked_needs_one": "1 check still needs data, so {cr} cannot be approved yet. You can reject it, or open it again when you have the value.",
        "unknown_kept": "Noted: {n} values left as unknown. Their checks stay as needing data.",
        "unknown_kept_one": "Noted: 1 value left as unknown. Its check stays as needing data.",
        "next_blocked_fail": "Approval is blocked: {n} checks FAIL. Reply 'reject {cr}' or submit a corrected change request.",
        "next_blocked_fail_one": "Approval is blocked: 1 check FAILS. Reply 'reject {cr}' or submit a corrected change request.",
        "next_card": "Next: fill the data request card below (reply 'F01 = value', one per line). Checks marked NEEDS DATA run when it is complete.",
        "card_head": "{card} - data request ({n} fields, all required; hints are typical values for reference only, never used)",
        "card_errors": "{n} values not accepted ({ids}); the reasons are on the card.",
        "card_errors_one": "1 value not accepted ({ids}); the reason is on the card.",
        "answers_ok": "Got it, {n} values saved.",
        "answers_ok_one": "Got it, 1 value saved.",
        "answers_ok_zero": "No value saved.",
        "card_left": "{n} more to fill on {card}.",
        "card_left_one": "1 more to fill on {card}.",
        "approved": "{cr} approved by {who}. New graph version: {path}. Report: {report}.\nNext: describe another change when you need one.",
        "approved_demo": "Demo values were used, so this version is not loaded into the digital twin; the twin keeps the drawing.",
        "approve_conflict": "{cr} was not approved: its change no longer applies to the latest approved graph ({base}). Reject it and open a new CR.",
        "rejected": "{cr} rejected by {who}; the change was not applied. Report: {report}.\nNext: describe another change when you need one.",
        "approve_blocked_state": "{cr} cannot be approved in state {state}.",
        "approve_blocked_needs": "{cr} cannot be approved yet: {n} checks still need data.",
        "approve_blocked_needs_one": "{cr} cannot be approved yet: 1 check still needs data.",
        "report_rejected": "{cr}: the report failed number verification ({bad}); nothing was approved. The error is logged.",
        "no_cr": "No open change request. Describe a change, for example: Reduce the discharge line of <pump tag> from 6 in to 4 in.",
        "not_understood": "I could not read a change request from that. Supported: resize a pump discharge/suction line, close or open a valve, like-for-like replacement. Example: Reduce the discharge line of <pump tag> from 6 in to 4 in.",
        "tag_not_found": "No change request yet: the tag in '{target}' is not on this drawing. Which item did you mean? Retype the request with its exact tag.",
        "tag_suggest": "The tag in '{target}' is not on this drawing. Did you mean: {suggestions}? Please retype the request with the exact tag.",
        "tag_ambiguous": "'{target}' matches several items: {candidates}. Please name the item (tag and type, or node id).",
        "need_new_size": "No change request yet: the new size is missing. What is the new size of the line of {target} (for example 'to 4 in')?",
        "no_port": "{target} has no {side} port on the drawing; name the line through one of its valves instead.",
        "no_line": "No process line found at {target}.",
        "already_size": "Nothing to change: the {line} is already {size} ({src}). No change request was opened.",
        "already_state": "Nothing to change: {target} is already {state} ({src}). No change request was opened.",
        "not_a_valve": "{target} is a {type}, not a valve.",
        "unsupported_kind": "Change type '{kind}' is not supported yet.",
        "confirmed": "{cr} confirmed by {who}.",
        "state": "{cr}: {state}.",
        "status_open_fields": "Values still to enter on the card: {n}.",
        "status_report": "Report: {report}.",
        "confirm_head_short": "{cr}: not checked yet. Please confirm this change.",
        "verdict_fail": "{cr} does not pass: {n} checks fail ({names}).",
        "verdict_fail_one": "{cr} does not pass: 1 check fails ({names}).",
        "verdict_needs": "{cr} is not decided yet: {n} checks need data.",
        "verdict_needs_one": "{cr} is not decided yet: 1 check needs data.",
        "verdict_pass": "{cr} passes the screening: the {n} checks that ran are acceptable.",
        "verdict_pass_one": "{cr} passes the screening: the check that ran is acceptable.",
        "verdict_none": "{cr}: no check applies to this change.",
        "verdict_wait": "{cr} is not decided yet: the checks wait for the values on the card.",
        "next_new": "Next: describe another change when you need one.",
        "tag_missing": "No change request yet: '{tag}' is not on this drawing. Which item did you mean? Retype the request with its exact tag, for example: {example}.",
        "area_short": "Affected area: {n} items, shown in 3D.",
        "conf_first": "{n} parts in this change to confirm first (Review now).",
        "conf_gate": "{cr}: the checks wait until {n} parts in this change are confirmed (Review now).",
        "conf_list": "Parts read with low confidence (confirm in Review):",
        "values_needed": "{n} values needed for the {check}.",
        "values_needed_1": "1 value needed for the {check}.",
        "valves_confirmed": "{n} valves open by assumption confirmed open by the engineer.",
        "card_unknown_ids": "{ids} is not on {card} (fields {have}); not accepted.",
        "llm_failed_no_network": "Claude is not reachable (no network); answered offline.",
        "llm_failed_timeout": "Claude did not answer in time; answered offline.",
        "llm_failed_rate_limit": "Claude is rate-limited right now; answered offline.",
        "llm_failed_bad_key": "Claude refused the API key; answered offline.",
        "llm_failed_server_error": "Claude had a server error; answered offline.",
        "llm_failed_api_error": "The Claude request failed; answered offline.",
        "details_formula": "formula",
        "details_inputs": "inputs",
        "details_refs": "references",
        "details_missing": "waiting for",
        "values_used": "Values that will be used (change with 'S1 = value'):",
        "confirm_next_short": "Next: 'confirm {cr}', or 'correction: ...'.",
        "corrected_short": "{cr}: corrected ({what}); not checked yet.",
        "graph_lost": "Graph search: closing {valve} leaves {pumps} without a discharge path.",
        "graph_kept": "Graph search: every pump keeps a discharge path when {valve} closes.",
        "reroute_note": "The flow that moves to other paths is not calculated.",
        "continues": "Continues on another sheet, not analysed: {sheets}.",
        "next_card_quick": "The card below asks {n} values for the quick check.",
        "next_card_quick_one": "The card below asks 1 value for the quick check.",
        "next_card_deep": "The quick check found a risk; the card below asks {n} values for the deep checks.",
        "next_card_deep_one": "The quick check found a risk; the card below asks 1 value for the deep checks.",
        "demo_hint": "Sheet 7 demo: 'load demo data' fills the card with illustrative values.",
        "demo_none": "No demo data for this sheet.",
        "demo_no_card": "No open data request card to fill.",
        "demo_loaded": "Demo data loaded: {n} illustrative values, marked as such in the card, the results and the report. They are not stored as plant data.",
        "stored_changed": "Done, {n} stored values changed (source engineer).",
        "stored_changed_one": "Done, 1 stored value changed (source engineer).",
        "stored_errors": "Not changed:",
        "stored_after_confirm": "{cr}: stored values can be changed before 'confirm' only.",
        "items_head": "Items in the affected area",
        "resize_short": "Change the {line} from {frm} to {to}.",
        "valve_short": "{verb} {valve} ({subtype}).",
        "lfl_short": "Replace {item} with an identical item (same {same}).",
        "speech_confirm": "Heard: \"{text}\". Press Enter to send, type a corrected text, or 'cancel'.",
    },
    "ar": {
        "confirm_head": "{cr} - يرجى تأكيد التغيير ({cls})",
        "resize": "تغيير {line} من {frm} إلى {to}، من {start} إلى {end}.",
        "from_mismatch": "ملاحظة: ذكرت {stated}؛ والقيمة في المخطط {frm}.",
        "from_used_graph": "الفحوصات تعتمد قيمة المخطط.",
        "from_used_stated": "الفحوصات تعتمد القطر الذي ذكرته.",
        "pipes": "عدد الأنابيب في الخط: {n}.",
        "inline": "العناصر على الخط: {items}.",
        "insts": "الأجهزة على الخط: {items}.",
        "close_valve": "إغلاق {valve} ({subtype})، الحالة من {frm} إلى {to}؛ الخط من {start} إلى {end}.",
        "open_valve": "فتح {valve} ({subtype})، الحالة من {frm} إلى {to}؛ الخط من {start} إلى {end}.",
        "lfl": "استبدال {item} ({type}) بعنصر مطابق: نفس {same}.",
        "lfl_missing": "لم يذكر أنه مطابق في: {missing} (وهذا يجعله تغييراً حقيقياً).",
        "area_head": "المنطقة المتأثرة: {n} عنصراً، {p} أنبوب عملية. الحدود: {bounds}.",
        "area_types": "حسب النوع: {types}.",
        "loops": "حلقات التحكم في المنطقة (مراجعة الضبط): {loops}.",
        "unknown_eq": "معدات غير معروفة النوع في المنطقة (سيتم السؤال عنها): {items}.",
        "assumed_open": "{n} صمامات في المنطقة مفتوحة بافتراض فقط؛ وتعامل كمفتوحة.",
        "confirm_next": "التالي: اكتب 'confirm {cr}' أو 'أؤكد {cr}' لتشغيل الفحوصات، أو 'تصحيح: ...' لتعديل الطلب.",
        "corrected": "{cr} - تمت إعادة بناء التغيير حسب تصحيحك.",
        "results_head": "{cr} - نتائج الفحص المبدئي",
        "whatif_head": "مراجعة ماذا لو",
        "next_approve": "التالي: 'اعتماد {cr}' يحفظ التغيير كنسخة جديدة من المخطط، و'رفض {cr}' يلغيه.",
        "checked_needs": "ما زال {n} فحص ينقصه بيانات، لذلك لا يمكن اعتماد {cr} الآن. يمكنك رفضه، أو فتحه من جديد عندما تتوفر القيم.",
        "checked_needs_one": "ما زال فحص واحد ينقصه بيانات، لذلك لا يمكن اعتماد {cr} الآن. يمكنك رفضه، أو فتحه من جديد عندما تتوفر القيمة.",
        "checked_needs_two": "ما زال فحصان ينقصهما بيانات، لذلك لا يمكن اعتماد {cr} الآن. يمكنك رفضه، أو فتحه من جديد عندما تتوفر القيم.",
        "checked_needs_few": "ما زالت {n} فحوص تنقصها بيانات، لذلك لا يمكن اعتماد {cr} الآن. يمكنك رفضه، أو فتحه من جديد عندما تتوفر القيم.",
        "unknown_kept": "تم، تُركت {n} قيمة غير معروفة، والفحوص التي تحتاجها تبقى ناقصة البيانات.",
        "unknown_kept_one": "تم، تُركت قيمة واحدة غير معروفة، والفحص الذي يحتاجها يبقى ناقص البيانات.",
        "unknown_kept_two": "تم، تُركت قيمتان غير معروفتين، والفحوص التي تحتاجهما تبقى ناقصة البيانات.",
        "unknown_kept_few": "تم، تُركت {n} قيم غير معروفة، والفحوص التي تحتاجها تبقى ناقصة البيانات.",
        "next_blocked_fail": "الاعتماد غير ممكن: {n} فحص بنتيجة FAIL. اكتب 'رفض {cr}' أو قدم طلب تغيير مصحح.",
        "next_card": "التالي: املأ بطاقة طلب البيانات أدناه (اكتب 'F01 = القيمة'، سطر لكل حقل). الفحوصات NEEDS DATA تعمل بعد اكتمالها.",
        "card_head": "{card} - طلب بيانات ({n} حقول، كلها مطلوبة؛ القيم النموذجية للاطلاع فقط ولا تستخدم في الحساب)",
        "card_errors": "لم تُقبل {n} قيمة ({ids})؛ الأسباب في البطاقة.",
        "card_errors_one": "لم تُقبل قيمة واحدة ({ids})؛ السبب في البطاقة.",
        "card_errors_two": "لم تُقبل قيمتان ({ids})؛ الأسباب في البطاقة.",
        "card_errors_few": "لم تُقبل {n} قيم ({ids})؛ الأسباب في البطاقة.",
        "answers_ok": "تمام، حفظتُ {n} قيمة.",
        "answers_ok_one": "تمام، حفظتُ قيمة واحدة.",
        "answers_ok_two": "تمام، حفظتُ قيمتين.",
        "answers_ok_few": "تمام، حفظتُ {n} قيم.",
        "answers_ok_zero": "لم أحفظ أي قيمة.",
        "card_left": "بقي {n} حقلاً في {card}.",
        "card_left_one": "بقي حقل واحد في {card}.",
        "card_left_two": "بقي حقلان في {card}.",
        "card_left_few": "بقيت {n} حقول في {card}.",
        "approved_demo": "استُخدمت قيم توضيحية، لذلك لا تُحمَّل هذه النسخة في التوأم الرقمي ويبقى على المخطط.",
        "approved": "تم اعتماد {cr} بواسطة {who}. نسخة المخطط الجديدة: {path}. التقرير: {report}.\nالتالي: اكتب التغيير التالي متى احتجت.",
        "approve_conflict": "لم يتم اعتماد {cr}: التعديل لم يعد ينطبق على آخر نسخة معتمدة ({base}). ارفضه وافتح طلب تغيير جديد.",
        "rejected": "رفض {who} الطلب {cr}، ولم يُطبَّق التغيير. التقرير: {report}.\nالتالي: اكتب التغيير التالي متى احتجت.",
        "approve_blocked_state": "لا يمكن اعتماد {cr} في الحالة {state}.",
        "approve_blocked_needs": "لا يمكن اعتماد {cr}: ما زال {n} فحص بحاجة إلى بيانات NEEDS DATA.",
        "report_rejected": "{cr}: فشل التحقق من أرقام التقرير ({bad})؛ لم يتم الاعتماد. تم تسجيل الخطأ.",
        "no_cr": "لا يوجد طلب تغيير مفتوح. صف التغيير، مثال: قلل خط الطرد للمضخة <الوسم> من 6 انش إلى 4 انش.",
        "not_understood": "لم أتمكن من فهم طلب تغيير. المدعوم: تغيير قطر خط طرد أو سحب مضخة، فتح أو إغلاق صمام، استبدال بمثيل مطابق.",
        "tag_not_found": "لم يُنشأ طلب تغيير: الوسم في '{target}' غير موجود في هذا المخطط. أي عنصر تقصد؟ أعد كتابة الطلب بالوسم الصحيح.",
        "tag_suggest": "الوسم في '{target}' غير موجود في المخطط. هل تقصد: {suggestions}؟ يرجى إعادة كتابة الطلب بالوسم الصحيح.",
        "tag_ambiguous": "'{target}' يطابق أكثر من عنصر: {candidates}. يرجى تحديد العنصر.",
        "need_new_size": "لم يُنشأ طلب تغيير بعد: القطر الجديد غير مذكور. ما القطر الجديد لخط {target} (مثلاً 'إلى 4 in')؟",
        "no_port": "{target} ليس له منفذ {side} في المخطط؛ حدد الخط عبر أحد صماماته.",
        "no_line": "لا يوجد خط عملية عند {target}.",
        "already_size": "لا يوجد تغيير: {line} مقاسه الحالي {size} ({src}). لم يُفتح طلب تغيير.",
        "already_state": "لا يوجد تغيير: {target} حالته الحالية {state} ({src}). لم يُفتح طلب تغيير.",
        "not_a_valve": "{target} هو {type} وليس صماماً.",
        "unsupported_kind": "نوع التغيير '{kind}' غير مدعوم بعد.",
        "confirmed": "تم تأكيد {cr} بواسطة {who}.",
        "state": "{cr}: {state}.",
        "status_open_fields": "قيم باقية في البطاقة: {n}.",
        "status_report": "التقرير: {report}.",
        "confirm_head_short": "{cr}: لم يُفحص بعد. يرجى تأكيد هذا التغيير.",
        "area_short": "المنطقة المتأثرة: {n} عنصراً، معروضة في العرض ثلاثي الأبعاد.",
        "conf_first": "{n} أجزاء في هذا التغيير تحتاج تأكيداً أولاً (راجع الآن).",
        "conf_gate": "{cr}: تنتظر الفحوصات تأكيد {n} أجزاء في هذا التغيير (راجع الآن).",
        "conf_list": "أجزاء قرئت بثقة منخفضة (تؤكد في المراجعة):",
        "values_needed": "{n} قيم مطلوبة لـ{check}.",
        "values_needed_1": "قيمة واحدة مطلوبة لـ{check}.",
        "values_needed_two": "قيمتان مطلوبتان لـ{check}.",
        "values_needed_other": "{n} قيمة مطلوبة لـ{check}.",
        "verdict_fail": "{cr} لا يجتاز الفحص: {n} فحوص غير مقبولة ({names}).",
        "verdict_fail_one": "{cr} لا يجتاز الفحص: فحص واحد غير مقبول ({names}).",
        "verdict_fail_two": "{cr} لا يجتاز الفحص: فحصان غير مقبولين ({names}).",
        "verdict_fail_other": "{cr} لا يجتاز الفحص: {n} فحصاً غير مقبول ({names}).",
        "verdict_needs": "{cr} لم يُحسم بعد: {n} فحوص تنقصها بيانات.",
        "verdict_needs_one": "{cr} لم يُحسم بعد: فحص واحد تنقصه بيانات.",
        "verdict_needs_two": "{cr} لم يُحسم بعد: فحصان تنقصهما بيانات.",
        "verdict_needs_other": "{cr} لم يُحسم بعد: {n} فحصاً تنقصه بيانات.",
        "verdict_pass": "{cr} يجتاز الفحص الأولي: الفحوص التي شُغّلت ({n}) مقبولة.",
        "verdict_pass_one": "{cr} يجتاز الفحص الأولي: الفحص الذي شُغّل مقبول.",
        "verdict_none": "{cr}: لا ينطبق أي فحص على هذا التغيير.",
        "verdict_wait": "{cr} لم يُحسم بعد: الفحوص تنتظر قيم البطاقة.",
        "next_new": "التالي: اكتب التغيير التالي متى احتجت.",
        "tag_missing": "لم يُنشأ طلب تغيير: '{tag}' غير موجود في هذا المخطط. أي عنصر تقصد؟ أعد كتابة الطلب بالوسم الصحيح، مثلاً: {example}.",
        "valves_confirmed": "أكد المهندس أن {n} صمامات مفترضة الفتح مفتوحة.",
        "card_unknown_ids": "{ids} ليس في {card} (الحقول {have})؛ لم يقبل.",
        "llm_failed_no_network": "تعذر الوصول إلى Claude (لا شبكة)؛ تمت الإجابة دون اتصال.",
        "llm_failed_timeout": "لم يرد Claude في الوقت المحدد؛ تمت الإجابة دون اتصال.",
        "llm_failed_rate_limit": "تم تجاوز حد الطلبات لـClaude الآن؛ تمت الإجابة دون اتصال.",
        "llm_failed_bad_key": "رفض Claude مفتاح الواجهة؛ تمت الإجابة دون اتصال.",
        "llm_failed_server_error": "حدث خطأ في خادم Claude؛ تمت الإجابة دون اتصال.",
        "llm_failed_api_error": "فشل طلب Claude؛ تمت الإجابة دون اتصال.",
        "details_formula": "المعادلة",
        "details_inputs": "المدخلات",
        "details_refs": "المراجع",
        "details_missing": "بانتظار",
        "values_used": "القيم التي ستستخدم (للتغيير اكتب 'S1 = القيمة'):",
        "confirm_next_short": "التالي: 'confirm {cr}' أو 'أؤكد {cr}'، أو 'تصحيح: ...'.",
        "corrected_short": "{cr}: تم التصحيح ({what})، ولم يُفحص بعد.",
        "graph_lost": "بحث المخطط: إغلاق {valve} يترك {pumps} بلا مسار طرد.",
        "graph_kept": "بحث المخطط: كل المضخات تحتفظ بمسار طرد عند إغلاق {valve}.",
        "reroute_note": "التدفق الذي ينتقل إلى المسارات الأخرى لا يُحسب.",
        "continues": "يستمر في مخطط آخر، لم يحلل: {sheets}.",
        "next_card_quick": "البطاقة أدناه تطلب {n} قيمة للفحص السريع.",
        "next_card_quick_one": "البطاقة أدناه تطلب قيمة واحدة للفحص السريع.",
        "next_card_quick_two": "البطاقة أدناه تطلب قيمتين للفحص السريع.",
        "next_card_quick_few": "البطاقة أدناه تطلب {n} قيم للفحص السريع.",
        "next_card_deep": "وجد الفحص السريع خطراً؛ البطاقة أدناه تطلب {n} قيمة للفحوصات المعمّقة.",
        "next_card_deep_one": "وجد الفحص السريع خطراً؛ البطاقة أدناه تطلب قيمة واحدة للفحوصات المعمّقة.",
        "next_card_deep_two": "وجد الفحص السريع خطراً؛ البطاقة أدناه تطلب قيمتين للفحوصات المعمّقة.",
        "next_card_deep_few": "وجد الفحص السريع خطراً؛ البطاقة أدناه تطلب {n} قيم للفحوصات المعمّقة.",
        "demo_hint": "عرض المخطط 7: 'load demo data' أو 'حمّل بيانات العرض' يملأ البطاقة بقيم توضيحية.",
        "demo_none": "لا توجد بيانات عرض لهذا المخطط.",
        "demo_no_card": "لا توجد بطاقة طلب بيانات مفتوحة.",
        "demo_loaded": "تم تحميل بيانات العرض: {n} قيم توضيحية، معلمة كذلك في البطاقة والنتائج والتقرير، ولا تحفظ كبيانات للمصنع.",
        "demo_loaded_one": "تم تحميل بيانات العرض: قيمة توضيحية واحدة، معلمة كذلك في البطاقة والنتائج والتقرير، ولا تحفظ كبيانات للمصنع.",
        "demo_loaded_two": "تم تحميل بيانات العرض: قيمتان توضيحيتان، معلمتان كذلك في البطاقة والنتائج والتقرير، ولا تحفظان كبيانات للمصنع.",
        "demo_loaded_other": "تم تحميل بيانات العرض: {n} قيمة توضيحية، معلمة كذلك في البطاقة والنتائج والتقرير، ولا تحفظ كبيانات للمصنع.",
        "stored_changed": "تم، غيّرتُ {n} قيم محفوظة (المصدر: المهندس).",
        "stored_changed_two": "تم، غيّرتُ قيمتين محفوظتين (المصدر: المهندس).",
        "stored_changed_other": "تم، غيّرتُ {n} قيمة محفوظة (المصدر: المهندس).",
        "stored_changed_one": "تم، غيّرتُ قيمة محفوظة واحدة (المصدر: المهندس).",
        "stored_changed_two": "تم، غيّرتُ قيمتين محفوظتين (المصدر: المهندس).",
        "stored_changed_few": "تم، غيّرتُ {n} قيم محفوظة (المصدر: المهندس).",
        "stored_errors": "لم يتغير:",
        "stored_after_confirm": "{cr}: يمكن تغيير القيم المحفوظة قبل التأكيد فقط.",
        "items_head": "العناصر في المنطقة المتأثرة",
        "resize_short": "تغيير {line} من {frm} إلى {to}.",
        "valve_short": "{verb} {valve} ({subtype}).",
        "lfl_short": "استبدال {item} بعنصر مطابق (نفس {same}).",
        "speech_confirm": "سمعت: \"{text}\". اضغط Enter للإرسال، أو اكتب النص المصحح، أو 'cancel'.",
    },
}


def _plural(lang: str, n: int) -> str:
    """Plural form of a count: English one / other; Arabic one, two, few (3-10), other (11+)."""
    if n == 0:
        return "zero"
    if n == 1:
        return "one"
    if lang == "ar":
        return "two" if n == 2 else "few" if 3 <= n % 100 <= 10 else "other"
    return "other"


def t(lang: str, key: str, **kw: Any) -> str:
    table = T.get(lang, T["en"])
    if kw.get("who") == "engineer":            # the default name reads as a role, not a user id
        kw = {**kw, "who": "المهندس" if lang == "ar" else "the engineer"}
    n = kw.get("n")
    if isinstance(n, int) and not isinstance(n, bool):
        form = _plural(lang, n)
        if f"{key}_{form}" in table:
            return table[f"{key}_{form}"].format(**kw)
    return table.get(key, T["en"][key]).format(**kw)


STATE_WORDS = {
    "en": {"AWAITING_CONFIRMATION": "waiting for your confirmation", "AWAITING_DATA": "waiting for data on the card",
           "CHECKED": "checked, waiting for your decision", "APPROVED": "approved", "REJECTED": "rejected"},
    "ar": {"AWAITING_CONFIRMATION": "بانتظار تأكيدك", "AWAITING_DATA": "بانتظار بيانات البطاقة",
           "CHECKED": "تم الفحص، بانتظار قرارك", "APPROVED": "معتمد", "REJECTED": "مرفوض"},
}


def change_text(words: dict, cls: str, lang: str) -> str:
    if lang == "ar":     # Arabic phrases for the agent's English item words (tags and sizes unchanged)
        from .labels import words_ar
        w = {k: (words_ar(v) if isinstance(v, str) and k not in ("action", "valve", "type", "stated_from", "from_used") else
                 [words_ar(x) for x in v] if isinstance(v, list) and k in ("inline",) else v) for k, v in words.items()}
        words = w
    a = words["action"]
    out: list[str] = []
    if a == "resize_line":
        line = words["line"] + (f" ({', '.join(words['line_numbers'])})" if words["line_numbers"] else "")
        out.append(t(lang, "resize", line=line, frm=words["from"], to=words["to"], start=words["start"], end=words["end"]))
        if words.get("from_mismatch"):
            out.append(t(lang, "from_mismatch", stated=words["stated_from"], frm=words["from"]) + " "
                       + t(lang, "from_used_" + ("graph" if words.get("from_used") == "graph" else "stated")))
        out.append(t(lang, "pipes", n=words["n_pipes"]))
        if words["inline"]:
            out.append(t(lang, "inline", items=("، " if lang == "ar" else ", ").join(words["inline"])))
        if words["instruments"]:
            out.append(t(lang, "insts", items=", ".join(words["instruments"])))
    elif a in ("close_valve", "open_valve"):
        out.append(t(lang, a, valve=words["valve"], subtype=words["subtype"].replace("_", " "), frm=words["from"],
                     to=words["to"], start=words["start"], end=words["end"]))
    else:
        out.append(t(lang, "lfl", item=words["item"], type=words["type"], same=_same(words["same"], lang)))
        if words["not_stated"]:
            out.append(t(lang, "lfl_missing", missing=", ".join(words["not_stated"])))
    return "\n".join(out)


def area_text(area: dict, lang: str) -> str:
    bounds = ", ".join(f"{b['label']} ({b['reason']})" for b in area["bounds"]) or "-"
    types = ", ".join(f"{k} {v}" for k, v in area["by_type"].items() if k != "junction")
    out = [t(lang, "area_head", n=area["n_items"], p=area["n_pipes"], bounds=bounds), t(lang, "area_types", types=types)]
    if area["control_loops"]:
        out.append(t(lang, "loops", loops=", ".join(f"{x['label']} ({x['subtype']})" for x in area["control_loops"])))
    if area["unknown_equipment"]:
        out.append(t(lang, "unknown_eq", items=", ".join(x["label"] for x in area["unknown_equipment"])))
    if area.get("assumed_open_valves"):
        out.append(t(lang, "assumed_open", n=area["assumed_open_valves"]))
    return "\n".join(out)


def human_reason(reason: str, lang: str = "en") -> str:
    """'missing input: flow, length' -> 'waiting for: flow rate, line length' (card labels, no internal names)."""
    import re as _re
    m = _re.match(r"^missing input:\s*(.+)$", reason or "")
    if not m:
        return reason
    from .labels import field_name as fn
    return t(lang, "details_missing") + ": " + ("، " if lang == "ar" else ", ").join(fn(k.strip(), lang) for k in m.group(1).split(","))


def results_table(results: list[dict], lang: str = "en") -> str:
    rows = ["| id | check | item | verdict | reason |", "|---|---|---|---|---|"]
    for r in results:
        rows.append(f"| {r['id']} | {r['name']} | {r['item']} | {r['verdict']} | {human_reason(r['reason'], lang).replace('|', '/')} |")
    return "\n".join(rows)


def whatif_list(whatif: list[dict]) -> str:
    return "\n".join(f"{i}. {w['what_if']}: {w['verdict']} - {w['reason']}" for i, w in enumerate(whatif, 1))


def card_form(card: dict, lang: str) -> str:
    """CLI rendering of the card JSON as a numbered form."""
    rows = [t(lang, "card_head", card=card["card_id"], n=len(card["fields"]))]
    for f in card["fields"]:
        cur = f["current"]
        cur_txt = "missing" if cur["value"] is None else f"{cur['value']}{' ' + cur['unit'] if cur.get('unit') else ''}, {cur['source']}"
        line = f"{f['field_id']}. {f['item_tag']} | {f['label']} [{f['unit']}] | now: {cur_txt}"
        if f["choices"]:
            line += f" | choose: {' / '.join(f['choices'])}"
        if f["range"]:
            line += f" | range {f['range']['min']} to {f['range']['max']}"
        if f["format"]:
            line += f" | format: {f['format']}"
        if f["hint"]:
            line += f" | typical, for reference: {f['hint']['text']} ({f['hint']['source']})"
        line += f" | for: {'; '.join(f['why'])}"
        if f["answer"] is not None:
            line += f" | answered: {f['answer']['value']}"
        if f["error"]:
            line += f" | NOT ACCEPTED: {f['error']}"
        rows.append(line)
    return "\n".join(rows)


# ------------------------------------------------------------------ short replies (Part A6)

def field_name(key: str, lang: str) -> str:
    from .labels import field_name as fn
    return fn(key, lang)


def _line_ar(line: str) -> str:
    from .labels import item_ar
    return item_ar(line)


def change_line(words: dict, lang: str) -> str:
    """The change in one line (line numbers, inline items and instruments go to the details)."""
    a = words["action"]
    if a == "resize_line":
        line = words["line"] if lang == "en" else _line_ar(words["line"])
        frm = (words["stated_from"] if words.get("from_used") != "graph" else None) or words["from"].split(" (")[0]
        return t(lang, "resize_short", line=line, frm=frm, to=words["to"])
    if a in ("close_valve", "open_valve"):
        verb = {("close_valve", "en"): "Close", ("open_valve", "en"): "Open",
                ("close_valve", "ar"): "إغلاق", ("open_valve", "ar"): "فتح"}[(a, lang if lang in ("en", "ar") else "en")]
        st = words["subtype"].replace("_", " ")
        if lang == "ar":
            from .labels import VALVE_AR
            st = VALVE_AR.get(words["subtype"], st)
        if st in words["valve"] or st == "unknown":
            return f"{verb} {words['valve']}."
        return t(lang, "valve_short", verb=verb, valve=words["valve"], subtype=st)
    return t(lang, "lfl_short", item=words["item"], same=_same(words["same"], lang))


SAME_AR = {"type": "النوع", "size": "القطر", "pressure class": "فئة الضغط", "materials": "المواد",
           "fail position": "وضع الصمام عند العطل", "all": "كل الخصائص"}


def _same(same: list[str], lang: str) -> str:
    """Attributes the engineer said stay the same, in the reply language."""
    if lang == "ar":
        return "، ".join(SAME_AR.get(x, x) for x in same)
    return ", ".join(same)


def word_diff(old: dict, new: dict, lang: str) -> str:
    """After a correction, only what changed: 'now 4 in instead of 3 in'."""
    out = []
    keys = ("to", "line", "valve", "item", "same", "action")
    for k in keys:
        if k in old and k in new and old[k] != new[k]:
            o = ", ".join(old[k]) if isinstance(old[k], list) else old[k]
            n = ", ".join(new[k]) if isinstance(new[k], list) else new[k]
            if k in ("line", "valve", "item") and lang == "ar":
                o, n = _line_ar(str(o)), _line_ar(str(n))
            out.append(f"الآن {n} بدلاً من {o}" if lang == "ar" else f"now {n} instead of {o}")
    if not out:
        return "لا تغيير" if lang == "ar" else "no change"
    return "; ".join(out)


def conf_row(r: dict) -> str:
    from .confidence import row_text
    return row_text(r)


def stored_row(x: dict, lang: str) -> str:
    unit = "" if x.get("unit") in (None, "", "-") else f" {x['unit']}"
    item = x["item"] if lang == "en" else _line_ar(x["item"])
    return f"{x['sid']} {item}, {field_name(x['key'], lang)}: {x['value']}{unit} ({x['source']})"


def graph_search(ctx: Any, lang: str) -> str:
    if ctx.intent.kind != "close_valve" or not ctx.plan.target:
        return ""
    from . import triggers as trg
    lost = trg.blocked_pumps(ctx)
    valve = ctx.gi.label(ctx.plan.target)
    head = (t(lang, "graph_lost", valve=valve, pumps=", ".join(ctx.gi.label(p) for p in lost)) if lost
            else t(lang, "graph_kept", valve=valve))
    return head + " " + t(lang, "reroute_note")


def continues_text(area: dict, lang: str) -> str:
    c = area.get("continues") or []
    return t(lang, "continues", sheets=", ".join(c)) if c else ""


def items_list(gi: Any, area: dict, lang: str) -> str:
    """Full item list of the affected area by type (details block; complete in the log and report)."""
    if not area:
        return ""
    by: dict[str, list[str]] = {}
    for n in area.get("nodes", []):
        typ = gi.node_type(n)
        if typ == "junction":
            continue
        by.setdefault(typ, []).append(gi.label(n))
    rows = [t(lang, "items_head")]
    for typ, labels in sorted(by.items()):
        rows.append(f"- {typ} ({len(labels)}): " + ", ".join(sorted(set(labels))))
    cont = continues_text(area, lang)
    if cont:
        rows.append(cont)
    return "\n".join(rows)


def check_details(rows: list[dict], lang: str) -> str:
    """Details per check: formula, inputs with value and source, references; missing inputs by their card label
    (never an internal input name)."""
    from .labels import field_name as fn
    out: list[str] = []
    for r in rows:
        out.append(f"{r['id']} {r['name']} ({r['item']}): {r['verdict']} - {human_reason(r['reason'], lang)}")
        if r.get("formula"):
            out.append(f"  {t(lang, 'details_formula')}: {r['formula']}")
        ins = []
        for v in r.get("inputs") or []:
            if isinstance(v, dict) and v.get("value") is not None:
                u = v.get("unit") or ""
                src = v.get("source") or ""
                ins.append(f"{v.get('item', '')} {fn(str(v.get('field', '')), lang)} = {v['value']}"
                           f"{' ' + u if u and u != '-' else ''}" + (f" ({src})" if src else ""))
        if ins:
            out.append(f"  {t(lang, 'details_inputs')}: " + "; ".join(ins))
        if r.get("missing") and not str(r.get("reason", "")).startswith("missing input"):
            out.append(f"  {t(lang, 'details_missing')}: " + ", ".join(fn(k, lang) for k in r["missing"]))
        if r.get("references"):
            refs = r["references"] if isinstance(r["references"], list) else [r["references"]]
            out.append(f"  {t(lang, 'details_refs')}: " + "; ".join(str(x) for x in refs))
    return "\n".join(out)
