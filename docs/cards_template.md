---
id: PROJ-001
project: your_project_slug
page: Overview
metric: median_price_egp
date_range: 2024-01..2025-06
source: your_dashboard.pbix / Overview / KPI "Median price"
---

## Statement
One sentence. The insight itself, with the number in it. If you cannot say it in
one sentence, it is two insights and belongs in two cards.

## Evidence
- the numbers you compared
- the comparison that makes it an insight (before / after, city A / city B, actual / target)
- the size of the sample if it matters

## Method
How you got these numbers: the calculation, the filters, what you excluded.
This is what lets a reader (or the Critic) check you.

## So what
The recommendation or the consequence. One or two sentences. This is the part a
stakeholder actually reads.

## Statement (AR)
النسخة العربية من الـ Statement. النثر بس هو اللي بيتكتب عربي: الأرقام
والوحدات (EGP, m2, %) وأسماء المدن بتفضل زي ما هي بالحرف.

## Evidence (AR)
- نفس الأرقام اللي فوق، سطر لكل رقم
- عشان الـ Critic يقدر يطابق رقم برقم

## So what (AR)
النسخة العربية من الـ So what. سطرين على الأكثر.

---

البلوك العربي **اختياري**: كارت من غيره بيشتغل عادي، بس بيجاوب إنجليزي. لو
حاططه، أي سؤال عربي بيترد عليه عربي من الكارت نفسه، والأرقام بتتنقل بالحرف.

---

Checklist before you save the card:
- [ ] id is unique and stable (PROJ-001, PROJ-002 ...)
- [ ] project slug is the same for every card of the same project
- [ ] page matches the dashboard page the numbers came from
- [ ] every number in Statement and So what also appears in Evidence
- [ ] date_range says which period the numbers cover
- [ ] source points to the exact file, page and visual
- [ ] if you wrote the Arabic block: every number, unit and city name in it is
      character-for-character the same as the English section
