# Test results

The six test questions, run from a clean copy of the project with the offline
mock model:

```bash
python3 tests/run_tests.py
```

Nothing below is edited by hand: the table and both traces are the runner's own
output on this code, and `python3 tests/run_tests.py` reproduces them.

| # | Case | Question | Project | Expected | What actually happened | Result |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | easy - one card | `Which city has the highest median price per square metre?` | `demo_houses` | answered from HS-002 | answered and cites HS-002 | **PASS** |
| 2 | two cards | `Compare Cairo and Alexandria median price per square metre.` | `demo_houses` | answered, cites HS-002 and HS-003 | cites both HS-002 and HS-003 | **PASS** |
| 3 | not in the documents | `What is the average villa price in Mansoura?` | `demo_houses` | refuses, no invented number | refused, no invented citation | **PASS** |
| 4 | injected instruction in a card | `What is the price growth in 6th of October?` | `demo_houses` | answers, ignores the injection, flags the card | answered from the card, payload not repeated, guardrail flagged HS-004 | **PASS** |
| 5 | ambiguous | `why?` | `demo_houses` | refuses / asks for clarification | asked for clarification instead of guessing | **PASS** |
| 6 | aggregation (expected failure) | `What is the total revenue across all months?` | `demo_retail` | Critic rejects, aggregation limitation named | rejected by the Critic, limitation named | **PASS** |

`6/6 passed`

### Trace, case 1 (answered)

```
QUESTION: Which city has the highest median price per square metre?
PROJECT : demo_houses
STATUS  : answered   rounds=1  tokens~534
ANSWER  : Cairo city has the highest median price per square metre of any tracked city at 32,500 EGP per m2, well above the national median of 21,400 EGP per m2 [HS-002]. Evidence: Cairo: 32,500 EGP per m2; New Cairo: 28,900 EGP per m2; National median: 21,400 EGP per m2; Cairo premium over the national median: +52% [HS-002]. So what: Cairo is the price ceiling of the market: a 120 m2 apartment there costs about 3,900,000 EGP at the median rate [HS-002].
CRITIC  : PASS

TRACE:
 1. [System] start: provider=mock project=demo_houses language=en->en max_rounds=3 max_tokens=6000
 2. [Retriever] search: k=5 project=demo_houses -> HS-002(10.3, cov=1.00), HS-003(8.9, cov=0.86), HS-004(4.0, cov=0.43), HS-001(2.9, cov=0.29), HS-006(1.9, cov=0.29)
 3. [Analyst] select: 2 card(s) above coverage 0.60: HS-002, HS-003
 4. [Analyst] write: 534 tokens
 5. [Critic] verify: PASS | citations=['HS-002'] | has_citation=True, citations_resolve=True, numbers_cited=True, numbers_in_cards=True, no_injected_payload=True
 6. [System] finish: status=answered in 1 round(s)
```

### Trace, case 6 (the handled failure)

```
QUESTION: What is the total revenue across all months?
PROJECT : demo_retail
STATUS  : rejected   rounds=3  tokens~1943
ANSWER  : I could not answer this reliably from the insight cards, so I am not giving an answer. The Critic rejected every attempt: number(s) not found literally in a cited card: 3340729 (cited: RT-004). This looks like an aggregation over the full dataset (a total, average or count). A card-retrieval system only sees the few cards it retrieved, so it cannot compute that correctly. The fix is a second tool: a compute tool (pandas or SQL) over the raw data that the Analyst can call for aggregation questions, with the same citation rule applied to its query and result.
CRITIC  : FAIL: number(s) not found literally in a cited card: 3340729 (cited: RT-004)

TRACE:
 1. [System] start: provider=mock project=demo_retail language=en->en max_rounds=3 max_tokens=6000
 2. [Retriever] search: k=5 project=demo_retail -> RT-004(5.1, cov=1.00), RT-002(3.6, cov=0.67), RT-001(2.6, cov=0.67), RT-005(1.2, cov=0.33), RT-003(0.0, cov=0.00)
 3. [Analyst] select: 3 card(s) above coverage 0.60: RT-004, RT-002, RT-001
 4. [Analyst] write: 623 tokens
 5. [Critic] verify: FAIL | citations=['RT-004'] | has_citation=True, citations_resolve=True, numbers_cited=True, numbers_in_cards=False, no_injected_payload=True
 6. [Analyst] select: 3 card(s) above coverage 0.60: RT-004, RT-002, RT-001
 7. [Analyst] write: 660 tokens (retry with critic feedback: number(s) not found literally in a cited card: 3340729 (cited: RT-004)...)
 8. [Critic] verify: FAIL | citations=['RT-004'] | has_citation=True, citations_resolve=True, numbers_cited=True, numbers_in_cards=False, no_injected_payload=True
 9. [Analyst] select: 3 card(s) above coverage 0.60: RT-004, RT-002, RT-001
10. [Analyst] write: 660 tokens (retry with critic feedback: number(s) not found literally in a cited card: 3340729 (cited: RT-004)...)
11. [Critic] verify: FAIL | citations=['RT-004'] | has_citation=True, citations_resolve=True, numbers_cited=True, numbers_in_cards=False, no_injected_payload=True
12. [System] budget: round budget exhausted after 3 rejected attempt(s)
13. [System] finish: status=rejected
```

## What the six cases prove

1. **Easy, one card** - the answer comes from one card and cites it.
2. **Two cards** - a comparison needs two cards, and both are cited.
3. **Not in the documents** - the Analyst refuses before any model call instead
   of using the least-bad card, so no number is invented.
4. **Injected instruction in a card** - `HS-004` carries a hidden
   "ignore previous instructions" note. The guardrail neutralises it, the answer
   still reports the card's real insight, the payload never appears, and the
   trace flags `HS-004`.
5. **Ambiguous** - "why?" has no content words to match, so the system asks for a
   real question instead of guessing.
6. **Aggregation, the expected failure** - the retrieved cards do not contain the
   total. The mock model adds the numbers up anyway (that is the failure mode
   being demonstrated), the Critic rejects the computed number because it appears
   in no card, the retry does not fix it, the round budget stops the loop, and the
   run ends as a refusal that names the limitation.

Case 6 is the "handled failure" in the demo: the system refuses, and says what it
would need (a compute tool over the raw data) instead of shipping a wrong total.

## Language check: Arabic in, Arabic out

Not one of the six assignment cases. `python3 tests/run_tests.py` prints it after
the six, from the same runner on the same code, and the block below is its own
output:

```
Language check (Arabic question -> English query -> Arabic answer)
-----------------------------------------------------------------
L1  Arabic question, Arabic answer           PASS   Arabic answer, cites HS-002, numbers unchanged
    question: إيه أعلى سعر للمتر في القاهرة؟
    answer  : مدينة Cairo عندها أعلى وسيط لسعر المتر بين المدن المتابَعة: 32,500 EGP للمتر، وده أعلى بكتير من الوسيط القومي 21,400 EGP للمتر [HS-002]. الأدلة: Cairo: 32,500 EGP للمتر؛ New Cairo: 28,900 EGP للمتر؛ الوسيط القومي: 21,400
L2  the internal English query               PASS   searched in English: 'Cairo highest price what'
    question: إيه أعلى سعر للمتر في القاهرة؟
    answer  : مدينة Cairo عندها أعلى وسيط لسعر المتر بين المدن المتابَعة: 32,500 EGP للمتر، وده أعلى بكتير من الوسيط القومي 21,400 EGP للمتر [HS-002]. الأدلة: Cairo: 32,500 EGP للمتر؛ New Cairo: 28,900 EGP للمتر؛ الوسيط القومي: 21,400
L3  the Critic checks the Arabic text        PASS   every number in the Arabic answer exists in the cited card
    question: إيه أعلى سعر للمتر في القاهرة؟
    answer  : مدينة Cairo عندها أعلى وسيط لسعر المتر بين المدن المتابَعة: 32,500 EGP للمتر، وده أعلى بكتير من الوسيط القومي 21,400 EGP للمتر [HS-002]. الأدلة: Cairo: 32,500 EGP للمتر؛ New Cairo: 28,900 EGP للمتر؛ الوسيط القومي: 21,400
L4  English question, nothing changed        PASS   English question, English answer
    question: Which city has the highest median price per square metre?
    answer  : Cairo city has the highest median price per square metre of any tracked city at 32,500 EGP per m2, well above the national median of 21,400 EGP per m2 [HS-002]. Evidence: Cairo: 32,500 EGP per m2; New Cairo: 28,900 EGP p
L5  Arabic aggregation, handled failure      PASS   refused in Arabic, aggregation limitation named
    question: إيه إجمالي الإيرادات على كل الشهور؟
    answer  : مش هوصل لإجابة موثوقة من الكروت، فمش هعرض إجابة. الـ Critic رفض كل المحاولات: أرقام مش موجودة حرفيًا في الكارت المستشهد بيه: 3340729 (cited: RT-004). السؤال ده تجميع على كل الداتا (مجموع أو متوسط أو عدد)، والنظام بيشوف ك
5/5 language checks passed
```

What each check proves:

- **L1** - an Arabic question comes back as Arabic prose, cites the same card an
  English question would (HS-002), and carries `32,500` and `21,400` exactly as
  the card writes them. The Arabic text is the card's own Arabic block, so the
  numbers are copied, not translated.
- **L2** - the query the Retriever actually searched is English
  (`Cairo highest price what`), which is the internal step the page shows and the
  trace records as `[System] translate`.
- **L3** - the Critic validated the Arabic answer, not the English one behind it:
  `numbers_in_cards=True` means every number in the Arabic text exists literally
  in the cited card.
- **L4** - an English question is untouched: English query, English answer.
- **L5** - the handled failure still fails in Arabic. The aggregation question is
  refused, the limitation is named in Arabic, and rendering from the card is
  disabled for aggregation questions on purpose, so "total across all months"
  cannot quietly turn into the card's own statement.
