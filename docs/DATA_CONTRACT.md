# عقود البيانات وإتاحة المعلومات

تحتوي حزمة ZIP على CSV وmanifest.json في الجذر مباشرة، دون مجلدات داخلية، بحد أقصى 40 MiB. جميع التواريخ YYYY-MM-DD، والقيم العددية بوحدات موحدة، والعملة TRY. الحقول المنطقية true/false أو 1/0. الملفات المطلوبة: prices.csv وeligibility.csv وshares.csv وmanifest.json؛ financials.csv مطلوب لملف research_30. يمكن حذف الملفات الاختيارية غير المعبأة؛ القوالب الاختيارية الفارغة تُعامل كمفقودة.

`available_at` هو أول **تاريخ قرار يومي** تكون فيه المعلومة متاحة للعامة. تتخذ القرارات بعد إغلاق اليوم وتُنفذ في إغلاق اليوم التالي. يجب تحويل الإفصاحات والإجراءات إلى هذا الاصطلاح وتوثيق أوقات الإتاحة الأصلية في المصدر. لا يُستبدل تاريخ الإتاحة بنهاية الفترة المالية. يستخدم الإصدار الحالي تواريخ يومية؛ التحليل داخل الجلسة يحتاج دقة timestamps إضافية.

| الملف | الحقول |
|---|---|
| prices.csv | date, symbol, close, total_return_close, volume, value_traded_try, is_tradable |
| eligibility.csv | symbol, available_at, effective_from, effective_to, eligible, rule_set, source_url |
| shares.csv | symbol, available_at, effective_from, shares_outstanding, source_url |
| financials.csv | symbol, available_at, period_end, total_assets, interest_bearing_debt, interest_bearing_assets, total_revenue, noncompliant_revenue, activity_pass, other_criteria_pass, source_url |
| benchmarks.csv | date, benchmark, level, kind, currency |
| factors.csv | date, market_excess, smb, hml, rmw, cma, rf؛ مدخلات FF5 |
| factors_ff3.csv | date, market_excess, smb, hml, rf؛ مدخلات FF3 المستقلة |
| market_factors.csv | date, market_excess, rf؛ ضبط السوق فقط |
| cpi.csv | date, cpi |
| cash_returns.csv | date, cash_return, source_url؛ عائد النقد لكل جلسة (حساب المشاركة)، مطلوب حين `cash_return_source = participation_rate` |
| kafif.csv | symbol, available_at, period_end, total_assets, noncompliant_debts, noncompliant_assets, noncompliant_income_pct, source_url؛ نماذج KAFİF من KAP لراصد المديونية |
| statements_q.csv | symbol, available_at, period_end, total_assets, gross_borrowings, cash_and_investments, source_url؛ قوائم فصلية تحدّث مستوى الدين بين نموذجين |
| debt_events.csv | symbol, available_at, instrument, source_url؛ instrument من conventional_bond / sukuk / other |
| memberships.csv | symbol, index, effective_from, effective_to, source_url؛ فترات عضوية XK100 وXU100 (شاملة للطرفين) لاختبار H0 |

## دلالات مهمة

- يوم إيقاف السهم والسوق مفتوح يُسجَّل صفاً صريحاً: `is_tradable=false`، و`close` و`total_return_close` آخر قيمة رسمية، والحجم والقيمة صفر. ولا صف لأيام إغلاق السوق كله. والسهم الموقوف في المحفظة يبقى دون تغيير حتى يعود تداوله.

- close وأسهم الشركة وحجم التداول يجب أن تكون وحداتها متوافقة بعد التجزئات وزيادات رأس المال. لا يثبت اسم الحقل صحتها.
- total_return_close سلسلة موجبة للعائد الكلي تراعي التوزيعات والإجراءات الرأسمالية، وليست مجرد سعر اسمّي. يتطلب استخدامها مراجعة المزود.
- لا تُملأ الأسعار أو القيم أو الأهلية الناقصة للأمام. ينبغي توفير تقييم ومعالجة موثقة للتعليق والشطب؛ إذا كان الأصل محتفظًا به ولم تتوفر معلومات تنفيذ/تقييم كافية تتوقف المحاكاة.
- وجود عضو في BIST 100 لا يعني عدم توافقه شرعيًا، ووجود السهم في القطاع التقليدي بالاسم ليس فحصًا. eligibility.csv يعلن العضوية/الأهلية بحسب المصدر الموثق.
- تكون intervals للأهلية شاملة لتاريخ effective_to. لا يبدأ التطبيق قبل available_at أو effective_from. إذا حدثت تحديثات تختار آخر معلومة متاحة ضمن فترة سريانها.
- الأسهم القائمة تتطلب أن يكون الحدث معلنًا وساريًا. لا تطبق زيادة رأس المال بمجرد إعلان خطتها. يختار البرنامج أحدث تاريخ سريان معروف، ثم أحدث نسخة معلنة لذلك التاريخ؛ تقرير متأخر عن رأس مال قديم لا يمحو زيادة لاحقة. effective_from حقل مطلوب جديد؛ حدّث الملفات القديمة قبل الاستيراد.
- نسب الدين والأصول المخالفة تؤخذ من مبالغ المصدر، لا إجمالي ديون عشوائي أو نسبة متوقعة. لا تستبدل unknown بـ0 أو تصريح activity_pass غير موثق.
- benchmark أحد BIST_100 أو BIST_PARTICIPATION_100؛ kind هو price أو total_return. لا يختلط النوع داخل السلسلة، ولا تُستبدل gaps بأسعار مصطنعة.
- عوامل Fama-French هي عوائد عشرية يومية بالليرة وبنفس فترة المحفظة. FF3 وFF5 يتطلبان مصدرين موثقين لتعريف SMB المختلف. لا يصطنع النظام RMW/CMA عند غيابهما، ولا يسمي ثلاثة أعمدة من FF5 بأنها FF3 التقليدي.
- market_factors.csv يسمح بانحدار CAPM فقط عند غياب العوامل الأخرى. rf مرجع تحليل؛ لا يغيّر عائد النقد في المحفظة ولا يوجه الاستثمار إلى أداة. هذا الملف لا يقدم FF3/FF5.
- BISTTLREF يسجل استحقاق معدل اليوم حتى تاريخ العمل التالي؛ تُنقل نسبته فترة أسهم واحدة لتطابق نهاية العائد المتحقق. السحب الرسمي يقارن ذلك بحاسبة البورصة لفترة يوم واحد ونهاية أسبوع، ويحفظ الاستجابتين وبصمتيهما.
- CPI يستخدم لتقييم قيمة حقيقية بعد انتهاء التجربة، لا للتنبؤ. يشرح البيان هل التاريخ تاريخ شهر القياس أو تاريخ النشر.

## بيان المصادر

```json
{
  "dataset_id": "versioned-dataset-identifier",
  "dataset_kind": "real",
  "audit_status": "unreviewed",
  "currency": "TRY",
  "universe": "Historical BIST Participation 100 universe as of each decision",
  "price_convention": "Document total-return and raw price/share conventions",
  "sources": [
    {"file": "prices.csv", "provider": "Documented provider", "url": "https://source.example/record", "retrieved_at": "2026-10-12T00:00:00Z"}
  ],
  "sha256": {"prices.csv": "actual-file-sha256"}
}
```

تُكرر sources لكل ملف موجود. إذا أُضيفت sha256 يجب أن تطابق البصمة؛ لا تكتب المثال كأنه بصمة حقيقية. `reviewed` تصريح من معد البيانات، وليس شهادة يصدرها البرنامج. يجب الاحتفاظ بإثبات مراجعة مستقل للعضوية والتوقيت والوحدات والمصادر. لن تغير البرمجية هذا الحقل تلقائيًا.

## سجلات المصدر قبل الترقية

قوالب examples/source-ledgers مستقلة عن ZIP التطبيق. لكل قيمة: الشركة وحزمة الإفصاح والحقل والقيمة العددية المطبّعة ومعامل الوحدة والعملة والفترة ووقت النشر الأصلي والسريان عند الحاجة والرابط وبصمة الملف الأصلي وموضع الدليل وتفسير ربط الحساب ووحدة السهم/السعر وحالة المراجعة. لا يتعامل المستورد مع فواصل الأرقام التركية تخمينًا ولا يستبدل الحسابات المفقودة بأصفار.

compile-intake يخرج financials.csv للحزم التي تحتوي الحقول السبعة كاملة. وجود إجمالي الالتزامات لا يملأ interest_bearing_debt. يحتفظ سجل المصدر بتوحيد/عدم توحيد القوائم ونسخ TMS 29 وإعادة عرض الفترات.

membership_events.csv يميز snapshot/add/remove/reserve. لا يرقّي المرشح الآلي إلى أهلية، ولا يبني تاريخًا كاملًا دون لقطة افتتاحية كاملة وإقرار مراجعة الاستمرارية والأحداث الاستثنائية. يُوثّق تغيير الرمز/اندماج الشركة صراحة قبل الاستيراد.

audit-coverage يقارن الملفات بتقويم المؤشرين المرجعيين المقدم، ويفحص الأسعار والأسهم والإفصاحات في جلسات العضوية والعوامل المحلية. هذا تدقيق تغطية في نطاق المصادر المقدمة، وليس توثيقًا لأصالتها أو إثباتًا لفرضيات الرسالة.
