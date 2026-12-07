# ابدأ من هنا (شرح سريع بالعربي)

## 1) تشغيل النظام من غير أي API key

```bash
cd insight-rag
python3 tests/run_tests.py
```

هيطلعلك جدول 6 أسئلة ونتيجة كل واحد (PASS/FAIL). ده اللي هتحطه في التقرير.

## 2) تجربة سؤال بنفسك

```bash
python3 -m insight_rag.cli ask "Compare Cairo and Alexandria median price per square metre." --project demo_houses
```

هتشوف: الكروت اللي اتجابت (بالـ score والـ coverage) → الإجابة ومعاها رقم الكارت [HS-002] → رأي الـ Critic → الـ trace (مين نادى مين).

## 2ب) اسأل عربي

```bash
python3 -m insight_rag.cli ask "إيه أعلى سعر للمتر في القاهرة؟" --project demo_houses
```

النظام بيحوّل السؤال لإنجليزي جوّه (السطر `INTERNAL:` في المخرجات)، بيدوّر بيه
في الكروت، وبعدين يرد عليك عربي. الأرقام بتتنقل من الكارت بالحرف، والـ Critic
بيراجع الرد العربي زي الإنجليزي بالظبط: كل رقم لازم يكون موجود حرفيًا في الكارت
المستشهد بيه.

عشان الرد العربي يطلع من غير مفتاح موديل، الكارت لازم يكون فيه البلوك العربي
(`Statement (AR)` / `Evidence (AR)` / `So what (AR)`) — كل كروت الديمو فيها.
لو الكارت من غير البلوك ده، الرد بيرجع إنجليزي، إلا لو حاطط مفتاح موديل.

## 3) تحط كروت مشروعك انت

أسرع طريقة، أمر واحد بيعمل الفولدرات وملف إنسايتس جاهز للكتابة:

```bash
python3 tools/new_project.py egypt_house_prices
```

بعدين املأ `data/cards/egypt_house_prices/_insights.md` وشغّل
`python3 tools/make_cards.py data/cards/egypt_house_prices/_insights.md`.

ولو عايز تكتب الكروت بإيدك واحدة واحدة:

1. اعمل فولدر: `data/cards/egypt_house_prices/`
2. انسخ `docs/cards_template.md` وسمّي الملف `EH-001.md` وعدّل المحتوى.
3. كرر لكل إنسایت (كارت واحد لكل إنسایت، مش لكل صفحة).
4. شغّل:

```bash
python3 -m insight_rag.cli projects
python3 -m insight_rag.cli ask "إيه أهم إنسایت في صفحة الأسعار؟" --project egypt_house_prices
```

مش محتاج تغيّر أي كود. النظام بيقرأ أي فولدر كروت.

## 4) الواجهة

الصفحة (مش محتاجة أي تثبيت):

```bash
python3 serve.py
```

افتح `http://localhost:8000` — بار سؤال في النص، الإجابة بالـ citations، وجنبها صفحة الداشبورد. التفاصيل في `docs/WEB_APP.md`.

أو Streamlit:

```bash
pip install streamlit
streamlit run app.py
```

## 5) موديل حقيقي بدل الـ mock

```bash
export OPENAI_API_KEY=...
python3 tests/run_tests.py --provider openai
```

## 6) من ملف واحد لكروت (من غير ما تتعلم صيغة الكروت)

لو الإنسايتس بتاعتك مكتوبة بكلام عادي، حطها كلها في ملف واحد زي
`examples/insights.md` وشغّل:

```bash
python3 tools/make_cards.py my_insights.md
python3 serve.py
```

- أول سطر في الملف: `# Project: اسم_المشروع` — وده اللي بيبقى اسم الفولدر في `data/cards/`.
- كل إنسايت تبدأ بـ `## ` والجملة اللي في العنوان هي الـ Statement (أو تكتب `statement:` وتغيّرها).
- بعدها أسطر `page:` و`metric:` و`date_range:` و`source:`، وبعدهم `evidence:` ولستة نقط، و`method:` و`so what:`.
- عايز رد عربي؟ زوّد `statement_ar` و`evidence_ar` (و`so_what_ar` لو حبيت) بنفس الأرقام بالحرف.

المكتوب عربي أو إنجليزي شغال: `الصفحة` و`الأدلة` و`الطريقة` و`التوصية` زي
`page` و`evidence` و`method` و`so what` بالظبط، والتاب والمسافات الزيادة
والنقط بـ `*` مش مشكلة. وإنسايت عندها Statement وEvidence بس؟ بتتحول لكارت
برضه، والـ Method والـ So what بيتكتب فيهم سطر واضح إنهم ناقصين.

الكارت **مش بيتكتب** لو فيه غلط حقيقي:

- رقم في الـ Statement مش موجود في الكارت خالص (مش في الأدلة ولا الطريقة ولا الفترة).
- رقم عربي مختلف عن الإنجليزي (مثلاً 32,000 مكان 32,500).
- صفحة أو مصدر أو أدلة ناقصة.

ولو رقم في الـ Statement مش في الـ Evidence بس موجود في الكارت (زي «نزل 8%»
اللي محسوبة من رقمين في الأدلة)، الكارت بيتكتب ومعاه تحذير. عايزه يترفض برضه؟
شغّل بـ `--strict`.

الأمر `python3 tools/make_cards.py my_insights.md --check` بيراجع بس ومش بيكتب
حاجة، و`--dry-run` بيوريك الكروت من غير ما يكتبها. التفاصيل كاملة بالجدول
والأمثلة في `docs/MAKE_CARDS.md`.

## ملاحظتين مهمتين

- كل الأرقام في `data/cards/demo_*` **وهمية للعرض** (Demo). لما تحط كروت مشروعك الحقيقية امسحهم أو سيبهم، النظام بيفصل بينهم بالـ `project`.
- كارت `HS-004` فيه تعليمات مدسوسة **مقصودة** عشان توري في الديمو إن الـ guardrail بيمسكها.
