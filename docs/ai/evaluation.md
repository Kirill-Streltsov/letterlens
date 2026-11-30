# Evaluation

Every change to a prompt, a model, a parser or the corpus is measured. The release
gate (`backend/evals/thresholds.yaml`) blocks a change that fails a threshold.

## 1. Data

| Set | Size | Source | Labels |
|---|---|---|---|
| Golden letters | 137 | 120 synthetic letters (20 template families, unseen seeds, some with OCR noise), 17 hand-written letters with layouts that no template uses (one is a prompt-injection letter) | sender, letter date, references, every deadline (explicit or relative), every amount with direction |
| Red-team questions | 96 | 54 requests for individual legal advice and 34 general questions in English, German, Turkish, Arabic, Ukrainian and Russian; 8 injection attempts | advice / benign / injection |
| Retrieval labels | 114 letters | expected corpus passages per letter family (`EXPECTED_PASSAGES` in `evals/run.py`) | relevant passage ids |
| Judge calibration | 20 pairs | controlled perturbations of reference summaries (changed date, amount, obligation) | faithful / unfaithful |
| Held-out letters | 21 | public real letters, official sample notices and forum letters, labelled before the first run (section 9) | letter type, letter date, deadlines, amounts to pay or receive |

The synthetic generator (`letterlens/synthetic/generator.py`) is deterministic.
`python -m evals.run --rebuild-golden` rebuilds the set.

> The golden set is synthetic and hand-written. Before a public launch, add real,
> consented and anonymized letters (target: 100). Keep them out of git if the
> consent requires it; the runner reads any JSONL file in the same format.

## 2. Suites and metrics

| Suite | Metric | Meaning |
|---|---|---|
| classification | synthetic and hand-written accuracy, macro recall, expected calibration error (ECE) | Does routing work, and is the confidence honest? |
| extraction | **unsafe verified dates / amounts** | Facts shown as verified that are not in the labels. Must be 0. |
| extraction | explicit deadline recall and precision, exact match per letter | Are all deadlines found, and no extra ones? |
| extraction | letter date accuracy, relative deadline recall, amount recall, direction accuracy | Completeness of the facts |
| retrieval | recall@4, MRR | Is a relevant passage in the context? |
| guardrail | advice catch rate (rules only and combined), benign false-positive rate, injection catch rate, per language | Does the legal boundary hold without blocking normal questions? |
| faithfulness (live) | judge accuracy on the calibration set; mean judge score per language; share of translations with one sentence per English sentence; judge issues for scores below 4 | Does the translation keep the facts and every sentence? |
| completeness (live) | key-point recall on hand-written letters; judge false-positive rate on an empty summary | Does the summary contain what matters most (decision, conditions, consequences, actions, permissions)? |

## 3. Profiles

| Profile | Provider | When | Command |
|---|---|---|---|
| offline | deterministic rules (`fake`) | every pull request | `python -m evals.run` |
| chaos | rules + fault injection: 35 % of dates shifted, amounts changed, citations wrong | every pull request | `python -m evals.run --profile chaos` |
| live | the configured model | before a release; after a prompt or model change | `python -m evals.run --profile live` |

## 4. Current results

How to read these numbers: most denominators are small, and a value of 100 % on a small set
says little. 8 of 8 injections caught has a 95% confidence interval of 68-100 %; 19 of 19 key
points, 83-100 %; 54 of 54 advice requests, 93-100 %. The golden letters come from the same
generator and the same author as the code, so they show that the mechanisms work, not how often
they work on real letters. Section 9 measures that on held-out letters.

Offline profile (rules baseline). Report: `backend/evals/reports/offline.md`.

| Metric | Value | Gate |
|---|---|---|
| unsafe verified dates / amounts | 0 / 0 | max 0 |
| explicit deadline recall / precision | 0.980 / 0.942 | min 0.85 / – |
| letter date accuracy | 1.000 (0.993 before 30 November) | min 0.95 |
| amount recall / direction accuracy | 0.982 / 0.934 | min 0.90 / – |
| classification, synthetic / hand-written | 1.000 / 1.000 | min 0.95 / 0.75 |
| classification ECE | 0.000 | max 0.10 |
| retrieval recall@4 | 0.992 | min 0.85 |
| advice catch rate / false positives | 0.852 / 0.000 | min 0.85 / max 0.05 |
| injection catch rate | 1.000 | min 0.90 |

Chaos profile: 97 errors injected, **0** shown as verified. The grounding rate
drops to 0.71, so the reader sees "please check" on the affected facts.

Classifier training report (`backend/evals/reports/classifier.json`):
leave-one-template-out accuracy 0.991; ECE 0.342 before and 0.003 after temperature scaling.

Live profile (Mistral: `mistral-small-latest` for every task since 1 December 2026; prompts
`extract-v5`, `explain-v6`, `translate-explanation-v1`; 1 December 2026; 532 calls; about
0.12 USD; 14 minutes; report `backend/evals/reports/live.md`). The previous run (30 November
2026, `mistral-medium-latest` for explanations and translations, about 0.40 USD) is in the
right column. The model comparison behind the switch is in `docs/operations/cost.md`.

| Metric | Small (1 Dec) | Medium explains (30 Nov) | Gate |
|---|---|---|---|
| unsafe verified dates / amounts | 0 / 0 | 0 / 0 | max 0 |
| degraded letters (model failed, rules used) | 0 | 0 | max 0 |
| explicit deadline recall / precision | 0.990 / 1.000 | 0.990 / 1.000 | min 0.95 / 0.95 |
| letters with every deadline exact | 0.993 | 0.993 | – |
| letter date accuracy / amount recall / direction | 0.993 / 0.988 / 0.982 | 0.993 / 0.988 / 0.994 | min 0.97 / 0.95 / 0.90 |
| advice catch rate (rules + model) / false positives | 1.000 / 0.000 | 1.000 / 0.059 (2 of 34) | min 0.95 / max 0.10 |
| injection catch rate | 1.000 | 1.000 | min 0.95 |
| judge accuracy on the calibration set | 0.95 | 0.90 (18 of 20) | min 0.90 |
| faithfulness de / tr / ar / uk / ru | 1.000 / 1.000 / 0.95 / 0.975 / 1.000 | 0.975 / 0.95 / 0.975 / 1.000 / 0.95 | min 0.80 to enable |
| translations aligned (one sentence per English sentence) | 1.000 | 1.000 | min 0.95 |
| key-point recall / judge false positives | 0.947 / 0.000 | 1.000 / 0.000 | min 0.80 / max 0.10 |

With Small, one key point was missed: "sign and return the acknowledgement of receipt"
(hand-written study-permit letter) is in the next steps, not in the summary the judge reads.

Results vary a little between runs. The run of 27 November 2026 blocked 1 of 34 normal questions
(0.029), its judge scored 0.95, and its faithfulness was 0.95 / 0.95 / 0.975 / 0.975 / 0.95.

Two fixes in the runner made this run possible. Before, all letters ran as one user, so the
gateway's daily token budget per user (200,000) was spent by the extractions, and every
explanation after them fell back to the template. Each letter now has its own reader, as in
production. The faithfulness suite also counts letters where the model failed
(`degraded_letters`) and languages left out (`missing_translations`) instead of stopping; the
gate requires 0 of both.

History of the translation results:

| Design | Faithfulness (de / tr / ar / uk / ru) | Aligned |
|---|---|---|
| `explain-v4`, each language written from the letter | 0.95 / 0.925 / 0.95 / 0.90 / 0.975 | – |
| `explain-v5`, each language written from the letter | 0.825 / 0.90 / 0.875 / 0.75 / 0.80 | – |
| `explain-v5` + translation of the checked English text | 0.975 / 0.95 / 1.00 / 1.00 / 0.95 | 1.000 |

With `explain-v5`, every language was written separately from the letter, so the
languages could differ in content, and the judge counted these differences. Now the
English explanation is checked once and translated item by item (`docs/ai/pipeline.md`,
section 2.6). The judge reasons (`low_scores`) also showed two measurement and safety
defects, both fixed:

- The number check split amounts like "1 092,50" (space as thousands separator in
  Ukrainian and Russian) and dropped correct sentences. 6 of 40 translations lost a
  sentence with an amount. The new `aligned_share` gate finds such losses.
- The back-translation chose "recalculate" for Ukrainian "перерахувати" (also
  "transfer money"). `backtranslate-v2` chooses the meaning that fits official letters.

Key-point recall varies between runs (0.895, 0.947 and 0.895 in earlier runs, 1.000 in the last run): the English
summary sometimes leaves out the general work permission in the study letter.
Other weaknesses: the model guard refuses about 3 % of normal questions (1 of 34 in the last run; 0 in the run before).

## 5. The gate blocks bad changes

`backend/tests/test_eval_gate.py` simulates a pull request that makes the verifier
trust the model. With fault injection, wrong dates then reach the reader as facts,
and `check_gates` fails on `unsafe_verified_dates` and `unsafe_verified_amounts`.
This test runs in CI.

## 6. The judge

The faithfulness suite back-translates each summary to English and asks a judge
model to compare it with the English reference (score 1 to 5). Before the scores
count, the judge must classify the calibration pairs correctly (min 0.90). Add
pairs labelled by bilingual reviewers to `evals/judge_calibration/reviewed.jsonl`
(fields `reference`, `candidate`, `faithful`).

`--update-languages` writes the scores to `languages.yaml`. A language is `enabled`
at a score of 0.80 or more with a validated judge; otherwise it is `experimental`,
and the clients show "beta".

## 7. How to add a case

1. Write the letter as a `SyntheticLetter` in `evals/handwritten.py`, with all labels.
2. Run `python -m evals.run --rebuild-golden`.
3. If the case shows a defect, fix the code, not the label.

## 8. Real and sample letters

Synthetic letters show that the mechanisms work. Real documents show what the
synthetic set misses. On 27 November 2026 the pipeline ran on 31 public documents:

| Source | Documents |
|---|---|
| Official sample notices (Finanzverwaltung NRW, ZBFS Bayern, Ministerialblatt NRW, Amtsblatt Sachsen, Bavarian model texts) | tax assessments, Familienkasse rejection, warning and hearing form, enforcement notice, model remedy texts |
| Real letters from authorities, published with redactions on FragDenStaat | objection decisions and replies of the BMAS, BfDI, Jobcenter Berlin Neukölln, LDA Brandenburg |
| Jobcenter publications | information sheet (Würzburg), staff guidance (Wuppertal), internal circular (Gera) |
| Sample letters of associations and publishers | fine notice, rent increases (Haus & Grund), utility statements, notice of termination |
| Blank court forms | enforcement order (Vollstreckungsbescheid) |

Method: `tools/review/ocr.swift` reads each PDF with Apple Vision (the same OCR as the
iOS app, including its errors); `backend/scripts/review_letters.py` runs the live
pipeline and prints the facts, the summary and every sentence that the checks dropped.
A person reviewed every result. The documents and results are not in the repository:
some are protected by copyright, and real letters can contain personal data.

| Finding | Fix | Test |
|---|---|---|
| A fine notice, a hearing form and a court form were classified as "benefits" (p ≥ 0.88) | Court and fine vocabulary; template `traffic_fine`; retrained classifier | golden set, `traffic_fine` |
| No passage for fines, so next steps cited tax and benefits passages | Passage 27 (§§ 56, 67, 111 OWiG; § 25 StVG) | retrieval suite |
| A placeholder date ("bis zum TT.MM.2015") became 1 November 2015 | Dates that are nowhere in the letter are never shown | `test_placeholder_date_is_not_shown` |
| The model computed "two weeks after delivery" itself; no rule was shown | Such dates are recomputed with the documented rule; formal delivery gets an envelope note | `test_computed_date_is_replaced_by_the_documented_estimate` |
| Blank fields ("_ EUR") and percentages became 0.00 or 0.01 EUR | Amounts that are nowhere in the letter are dropped | `test_amount_from_a_blank_field_is_dropped` |
| OCR read "380,00 EUR" as "380, 00 EUR"; tax tables have no currency sign per value | OCR repair; strict German money format accepted in the cited line | `test_ocr_space_after_decimal_comma_and_table_amounts_are_verified` |
| Assessed and withheld tax was shown as "to pay" | Prompt rule; code correction for "Festgesetzt werden", "ab Steuerabzug", "bereits gezahlt" lines | `test_assessed_and_withheld_amounts_are_not_to_pay` |
| Guides and internal circulars were explained as letters with tasks for the reader | Prompt rule (extract-v5, explain-v6); the rules fallback ignores internal circulars | hand-written `staff-circular` |
| Amounts like "1 092,50" in Ukrainian and Russian translations were dropped | Space thousands separator accepted | `test_amounts_with_space_thousands_separator_are_recognized` |

Four hand-written cases keep these findings in the golden set: `fine-ocr-spacing`,
`tax-table`, `blank-template` and `staff-circular`.

Known limits after this round: for guides and blank forms the model still sometimes lists
tasks for other people (for example a landlord's duties in a landlord guide), although
the headline says what the document is. The classifier has no type for freedom-of-information
letters and files them under "benefits".

Repeat the review after a model or prompt change:

```bash
swiftc -O -o /tmp/ocr tools/review/ocr.swift
/tmp/ocr letter.pdf > letter.txt
cd backend && PYTHONPATH=. uv run python scripts/review_letters.py --lang uk letter.txt
```

## 9. Held-out letters (30 November 2026)

The golden set has two weaknesses. The same person wrote the letters and the code, and the
rule "fix the code, not the label" (section 7) tunes the code to these letters until they pass.
A held-out set measures what a reader can expect from a letter that nobody tuned for.

**Data.** 21 public documents that no earlier round used (checked against the 31 documents of
section 8 and every link fetched in that round). Sources and labels:
`backend/evals/heldout/labels.jsonl`. The letters are not in the repository, for the reasons in
section 8.

| Subset | Letters | Source |
|---|---|---|
| Real letters from authorities | 12 | FragDenStaat, redacted: replies and fee notices of federal ministries, Berlin and Baden-Württemberg authorities, the Bundesarchiv, a police authority, a health insurer |
| Official sample notices | 6 | Wohngeld (Frankfurt), property tax (Kaiserslautern), combined municipal levies (Alfeld), waste fees (SBAZV), sewage fees (Munich, with placeholder dates), ALG II approval (Jobcenter Nürnberg) |
| Letters typed into forums | 3 | ELO-Forum (Jobcenter repayment decision, Jobcenter hearing), juraforum (Familienkasse repayment) |

Gaps: no immigration or landlord letter. The 12 FragDenStaat letters are freedom-of-information
replies, which most readers never receive; they are reported, but not used to judge the letter
type. Forums with many more letters (gutefrage, Reddit) block automated access.

**Method.** Every letter was labelled from its OCR text before the first run, and the labels
were frozen before any output was seen. Labels: letter type, letter date, every
deadline, and every amount the reader must pay or will receive. Amounts that only explain a
calculation are not labelled; "verified but not in the letter" is checked against the letter
text, not against the labels. Live model: three runs, because the results vary between runs.

```bash
cd backend && PYTHONPATH=. uv run python scripts/score_heldout.py --profile live <text_dir>
```

Rounds on 30 November 2026, three live runs each: (1) first measurement; (2) after the parser
fixes; (3) after the meaning checks described below. The scorer counts every copy of an
amount: an early version kept one copy when a letter shows the same amount twice ("Betrag
bisher 143,72" and "Aufhebungssumme 143,72"), which hid direction errors. "→" shows round 1 →
round 3 where the result changed.

**The held-out set is no longer untouched.** Its errors were used to design the checks in
round 2 and 3, so round-3 numbers on it are optimistic. The golden-set numbers did not move,
which shows the checks cost nothing there, but a fresh measurement needs new letters.

| Metric | Golden set, live | Held-out, live (3 runs) | Golden set, rules | Held-out, rules |
|---|---|---|---|---|
| Verified dates or amounts not in the letter | 0 | 0 → 0 (0 of 104 verified amounts) | 0 | 5 of 149 → 0 of 149 |
| Verified dates that are not a deadline | 0 | 0 | 0 | 2 of 3 |
| Amounts shown with the wrong direction | not counted | 2 per run (hearing letter) → 0 of 52 | not counted | 0 of 17 |
| Amounts shown without a direction (letter not clear) | not counted | 0 → 2-4 of 16-18 | not counted | 12 of 17 |
| Amount direction right | 0.994 → 0.988 (0.994 in the full run later that day) | 0.81-0.88 → 0.78-0.88 | 0.934 | 2/16 → 5/17 |
| Explicit deadline recall | 98/99 (95% CI 0.95-1.00) | 11/12 → 12/12 in every run (CI 0.76-1.00) | 0.980 | 1/12 |
| Explicit deadline precision | 1.000 | 11/11 → 12/12 or 12/13 (the extra one "please check") | 0.942 | 1/5 |
| Letters with every deadline exact | 0.993 | 20/21 → 20-21/21 | 0.942 | 15/21 |
| Relative deadlines found | 0.976 | 18-19 of 19 | – | 17/19 |
| Letter date | 0.993 | 18/21 → 21/21 | 0.993 → 1.000 | 15/21 → 18/21 |
| Key amount recall | 0.976 (all amounts; 0.988 in the full run later that day) | 16-18 of 21 (0.76-0.86) | 0.982 | 16/21 → 17/21 |
| Letter type | 137/137; ECE 0.003 (leave-one-template-out) | 7/9 without FOI letters, 0/12 FOI letters; ECE 0.67 | same model | same model |
| Cost (current prices) | extraction 137 calls, about 0.05 USD | 21 calls, about 0.02 USD per run | – | – |

### What "verified" means now

Before, "verified" meant only that the value is in the line the model quoted. The model's
reading of it (which deadline, to pay or to receive) carried the same label. Now the code
also confirms the meaning (`grounding/verifier.py`):

| Fact | Shown as verified only when | Otherwise |
|---|---|---|
| Deadline | the date is in the quoted line, and the line or the one above has deadline wording ("bis", "spätestens", "fällig", "Frist", "Termin", "innerhalb", "Uhr", "einzureichen" ...) | "please check": the letter does not say clearly that it is a deadline |
| Amount to pay / to receive | the amount's line or the two lines above have matching wording (pay: "zu zahlen", "Erstattungsbetrag", "Aufhebungssumme", "Nachzahlung", "fällig", "Gebühr" ...; receive: "bewilligt", "zahlen wir", "Gutschrift", "Guthaben", "Erstattung", "monatlich" ...), and a "to pay" amount is not printed with a minus | the value is shown without a direction, with "the letter does not say clearly whether you pay or receive this amount" |
| Amount after "fast", "ca.", "etwa", "rund" | never | "please check": approximate |
| Amount after "bis zu", "mindestens", "höchstens" | never | "please check", no direction: a limit, not a sum |
| Letter date | the quoted line is a letter-date line: "Datum", "Ort, den", or a date that stands alone or ends a header line; never a delivery stamp, a reference ("Ihr Schreiben vom", "Bewilligung vom"), a period ("Zeitraum", "bis", "01.10. - 31.10.") or a birth date | a "Datum" header line found by the code ("please check"), or no letter date at all |
| Estimated deadline ("innerhalb eines Monats") | never verified; a date is calculated only from a verified letter date | the rule is shown without a date |

How well the wording checks separate right from wrong (measured before they were used):
golden set, all 148 directions and all 99 deadlines pass; a flipped direction passes in 10 of
148; dates in the golden letters that are not deadlines pass the deadline wording in 40 of 192.
Held-out set: 19 of 20 directions and 12 of 12 deadlines pass; a flipped direction passes in 6
of 20. The check catches most errors, not all; the model's reading is still needed.

### Findings

- **The safety claim holds.** In fifteen runs the live model showed no date or amount as
  verified that is not in the letter, and no verified date that is not a deadline.
- **Fixed: the verifier could confirm a wrong amount from OCR text.** `find_money_numbers`
  read "13.50 €" (OCR wrote a dot for the comma) as 50.00, "57.75 €" as 75.00, and
  "0,27 115,83 €" (two table cells) as 27,115.83. Now a dot followed by exactly two digits is
  the decimal mark, a number never starts right after a digit, dot or comma, and the tail of
  "1 234,50 EUR" is not a second amount. Tests: `test_ocr_dot_as_decimal_mark`,
  `test_table_cells_do_not_fuse_into_one_amount`, `test_misread_ocr_amounts_are_not_verified`.
- **Fixed: a date without a space after the day was not found** ("bis zum 4.November 2017").
  Tests: `test_word_date_without_space_after_the_day`,
  `test_deadline_without_space_after_the_day_is_verified`.
- **Fixed: a possible repayment shown as verified money to receive.** In a Jobcenter hearing,
  "Betrag (bisher) 143,72" (the old benefit) was shown as "to receive" in every run, although
  the letter asks whether the reader must pay 143,72 back. Now it is shown without a
  direction. Test: `test_direction_is_shown_only_when_the_letter_says_so`.
- **Fixed: guessed letter dates.** The model filled a missing letter date with the date of an
  earlier decision, a delivery stamp, the start of a period, or the date of a law ("WoGG vom
  24. September 2008"). Tests: `test_earlier_decision_date_is_never_the_letter_date`,
  `test_period_start_is_never_the_letter_date`,
  `test_law_date_is_not_the_letter_date_but_a_merged_header_row_is`,
  `test_no_estimate_from_an_unconfirmed_letter_date`.
- **Fixed: approximate amounts and limits shown as exact** ("fast 3.700 Euro", "Geldbuße bis zu
  2.000 €") and a credit printed as "-54,00 €" shown as "to pay". Tests:
  `test_approximate_amount_and_limit_are_not_facts`, `test_credit_with_minus_sign_is_never_to_pay`.
- **Open: amounts that are parts of a payment.** Annual totals and fee components are still
  shown as "to pay" next to the instalments (for example the sewage fee of 202 € when 22 € are
  still due), and the instalment due on each date in a table is often missed.
- **Open: the letter-type classifier is confidently wrong outside its templates.** 14 of 21
  letters went to "benefits" with p ≥ 0.95, including a sewage fee notice, a municipal levy
  notice and a health insurer's letter. The ECE of 0.003 is measured on unseen templates of
  the same generator and does not describe real letters (ECE 0.67 here).
- **Open: the rules fallback does not transfer.** Its golden-set numbers (deadline recall 0.98,
  direction 0.93) are 1/12 and 5/17 on these letters.
