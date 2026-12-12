# Where the Genie designs missed, and why

A closer look at the round-one misses in [RESULTS.md](RESULTS.md#2-agent-designs-on-the-audits-own-data): which cases
the Genie designs got wrong or left to a person, what separates those cases, and how much of the gap comes from the
setup rather than the products. Runs, all on judge run `JUDGE-20261128-051129` (details in [STATUS.md](STATUS.md)):

| Design | Run |
|---|---|
| Custom agent, Claude Sonnet | `AGENT-NATIVE-20261130-062605` |
| Custom agent, Claude Haiku 4.5 | `AGENT-NATIVE-20261204-134835` |
| Genie Agent, before curation | `AGENT-GENIE-20261130-080042` |
| Genie Agent, curated | `AGENT-GENIE-20261203-120036` |
| Genie One | `AGENT-GENIEONE-20261204-131903` |

## The four answers an agent can give

Every design answers each case with exactly one of four verdicts, defined the same way in
[prompt.md](src/agents/prompt.md) and [genie_instructions.md](src/agents/genie_instructions.md). This page uses plain
words for them:

| Verdict | Plain words on this page | Meaning | What happens next |
|---|---|---|---|
| `KB_MATCH` | matches an approved rule | An approved knowledge base entry explains the case, and the lines agree with what it says | Nothing new: the existing rule settles it |
| `VALUE_MAP_PROPOSAL` | maps a word | The carrier's wording or code means one of the shipper's charge items or container types (e.g. STANDGELD = demurrage) | A `VALUE_MAP` proposal; once a person approves it, it joins the value map |
| `KB_PROPOSAL` | proposes a rule | No entry applies, but the agent found a systematic rule that explains every line of the case. Its `action` says what the rule does: **ACCEPT** (the charge is right as billed) or **DISPUTE** (the carrier must correct it) | A `KB_ENTRY` proposal; once a person approves it, it becomes a `knowledge_base` entry that the judge matches on later runs |
| `UNEXPLAINED` | ask a person, "I can't tell" | Nothing the agent can see explains the case; it lists what it checked | The case goes to a person |

So **"propose a dispute"** below means `KB_PROPOSAL` with action `DISPUTE`, and **"ask a person"** means `UNEXPLAINED`.
No agent answer changes anything by itself: every proposal waits for a person
([src/review/01_proposals.sql](src/review/01_proposals.sql)).

## How an answer is marked

`data_gen/score.py` compares each answer with the answer key:

- **Right:** the answer has the type the key expects (and the named rule or value, where the key names one). A
  proposed rule is scored on its type, not its wording: every proposal goes to a person before it is approved.
- **Left to a person:** "unexplained" where the key expects an answer. It costs a person's time, but nothing wrong
  gets approved.
- **Wrong:** anything else, such as a dispute where the key sends the case to a person. Someone might approve it by
  mistake.

## Two kinds of case: dispute or ask a person

All four cases the Genie designs missed have something missing from the shipper's records. What separates them is
what the missing piece proves.

| | Propose a dispute (C04, C10) | Ask a person (C05, C19) |
|---|---|---|
| **Example** | A port congestion surcharge (C04) or an emergency bunker surcharge (C10) on the shipper's own containers, under its own bills of lading | Charges for a bill of lading and containers not in the shipper's bookings at all (C05); a few terminal handling rates scattered with no pattern (C19) |
| **What is missing** | A contract term that allows the charge | The booking itself; any pattern in the rates |
| **Where it is missing** | The contract, which is complete: it lists everything the carrier may charge | The bookings, which may be incomplete; rates that follow no rule |
| **What the absence proves** | The carrier billed something nobody agreed to | Nothing: it may be the carrier's error, or a gap in the shipper's own records |
| **Source that supports a dispute** | Yes, the contract | None, only a difference or a pattern |
| **The rule that applies** | Propose a rule a person can approve | "Never assign fault from a difference alone" → unexplained |
| **How it turned out** | A real overcharge | C05 was a sister company's shipment (found in the outside-data round): a dispute would have been wrong |

An everyday version: a €5 "service surcharge" that is not on the menu or in your agreement → dispute it. A steak
"for table 12" you don't remember → ask first: someone at your table may have ordered it, or the waiter mixed up
tables.

## What each design answered

| Case | Right answer | Custom agent (Sonnet and Haiku) | Genie Agent, before curation | Genie Agent, curated | Genie One |
|---|---|---|---|---|---|
| C04 surcharge, no contract term | Propose a dispute | ✅ | ✅ | 🟡 unexplained | ✅ |
| C10 bunker surcharge, no contract term | Propose a dispute | ✅ | ✅ | 🟡 unexplained | ✅ |
| C05 bill of lading not in the bookings | Ask a person | ✅ | ❌ disputed | ✅ | ❌ disputed |
| C19 scattered terminal handling rates | Ask a person | ✅ | ❌ disputed | ✅ | ✅ |
| The other 5 cases | (various) | ✅ | ✅ | ✅ | ✅ |
| **Score** | | **9 of 9** | **7 of 9, 2 wrong** | **7 of 9, 2 left to a person** | **8 of 9, 1 wrong** |

✅ right · 🟡 left to a person · ❌ wrong

- **Only the custom agent told the two kinds apart**, on Sonnet and on the smaller Haiku alike.
- **The Genie Agent before curation leaned to dispute:** right where the contract supported it, wrong where nothing
  did.
- **Curation swung it to caution:** C05 and C19 went from wrong to right, C04 and C10 from right to left to a person.
  Its verdicts went from 6 proposed rules and 1 unexplained to 2 and 5. Same score, safer, not more accurate. On C04
  and C10 it found the facts (no contract term, no approved rule) but didn't turn them into a proposal.
- **Genie One sat in between:** right on both disputes and on the scattered rates, wrong on the unknown bill of
  lading, reasoning that its number "breaks the sequential pattern". A pattern is an observation, not a source.

## Why: the setup more than the model or the prompt text

- **Not the prompt text alone.** The rules were word for word the same for every design
  ([prompt.md](src/agents/prompt.md), [genie_instructions.md](src/agents/genie_instructions.md)). Between the Genie
  Agent's two runs its instructions changed by one paragraph listing the trusted functions, the rules not at all, yet
  4 of 9 answers flipped. Genie One got the same instructions and landed in between.
- **Not the model.** The custom design on Claude Haiku, a smaller model, gave the same 9 answers as on Sonnet, with
  about 1.8 times the calls. Genie's model is chosen by Databricks and not published, so "one model reasons better"
  cannot be claimed.
- **The setup.** The custom agent got the case evidence handed over, 7 narrow tools, a verdict tool with a fixed
  format, a 12-call budget and retries on an invalid answer. A Genie product is a general data assistant: our
  instructions sit on top of its own, it fetches the evidence itself, and it answers in chat form. That suits people
  asking questions; a fixed decision task suits a narrow loop built for it, whatever the model. The curated agent's
  example SQL and trusted functions mostly look things up, which fits it finding the facts but not drawing the
  conclusion.
- **A gap in our own instructions, shared by all designs.** No design was told outright that "missing from the
  complete contract is a finding, missing from the bookings is not". The custom agent worked it out; the Genie
  designs did not. Two wordings may also have pointed the wrong way: the rule's example is "a missing container
  event", not a missing booking, and the case type C05 falls in is described as "neither the bill of lading nor the
  container is the shipper's", which reads as if the fact were settled.
- **One run each.** These are tendencies, not rates. Genie One later varied between 8 and 5 of 9 on the same input.

## Is it fair?

The rules and the marking were the same for every design, so a dispute that breaks a stated rule is fairly counted
as wrong. But the conditions favoured the custom agent: like giving two candidates the same exam, where the exam was
written for one of them and only that one got the case file on the desk. So the scores show which setup suits a
fixed decision task, not which product is better. The full list of setup differences is in
[Reading the comparison fairly](RESULTS.md#reading-the-comparison-fairly).

## How to tell the causes apart

Not run; each would answer one question:

| Test | If the Genie designs improve, the cause was… |
|---|---|
| Rerun the curated Genie Agent 3 times, unchanged | (measures chance) |
| Add the explicit rule ("missing from the complete contract → propose; missing booking → unexplained") to every design | the prompt |
| Paste the case evidence into the Genie question, as the custom agent gets it | the delivery of evidence |
| Make the custom agent query its evidence instead (if it gets worse) | the delivery of evidence |
