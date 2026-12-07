# Project: my_project

<!-- Copy this file, change the project line and the two insights below, then:

       python3 tools/make_cards.py my_insights.md
       python3 serve.py

     The format is in docs/MAKE_CARDS.md. Each "## " heading starts one insight;
     the heading is the statement unless a "statement:" line replaces it. -->

## Return rate in the north region is double the national average
page: Returns
metric: return_rate_pct
date_range: 2025-01..2025-06
source: sales_dashboard.pbix / Returns / bar chart return rate by region
evidence:
- North region return rate: 12%
- National return rate: 6%
- Orders shipped to the north region: 8,400
- Outerwear share of north returns: 31%
method: Returns counted per order within 30 days of delivery, per region, January to June 2025. Cancelled orders excluded.
so what: Staff the north returns desk for double the volume, and fix sizing on outerwear before the winter campaign.

## Retention: repeat purchase rate
page: Customers
metric: repeat_purchase_rate_pct
date_range: 2025-01..2025-06
source: sales_dashboard.pbix / Customers / funnel repeat purchase
statement: 34% of customers place a second order within 90 days.
evidence:
- Repeat purchase rate within 90 days: 34%
- First-time buyers in the period: 12,400
- Second order within 90 days: 4,216
- Customers with no second order within 90 days: 66%
method: Cohort of customers whose first order landed between January and March 2025, followed for 90 days. Guest orders matched by phone number.
so what: The 66% who never return are the cheapest growth available, so fund a second-order incentive before spending more on acquisition.
statement_ar: نسبة تكرار الشراء 34%، يعني تقريبًا واحد من كل تلاتة عملاء بيعمل طلب تاني خلال 90 يوم.
evidence_ar:
- نسبة تكرار الشراء خلال 90 يوم: 34%
- عملاء بيشتروا أول مرة في الفترة: 12,400
- طلب تاني خلال 90 يوم: 4,216
- عملاء من غير طلب تاني خلال 90 يوم: 66%
so_what_ar: الـ 66% اللي ما بيرجعوش هم أرخص نمو متاح، فابدأ بحافز على الطلب التاني قبل ما تصرف أكتر على جذب عملاء جدد.
