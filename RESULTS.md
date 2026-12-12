# Results

The measured results on one page. Every figure comes from a run recorded in [STATUS.md](STATUS.md), the lab notebook,
where each run id, time and detail is kept. Costs are in DBU, read from `system.billing.usage`.

**How runs are scored.** `data_gen/score.py` compares each answer with the answer key of the 22 planted causes.
*Right* means it matches the key. For a few classes a second answer was accepted, and STATUS.md records each of those
decisions (`ALSO_RIGHT` in `data_gen/outside_sources.py`). *Wrong* means a rule or mapping that contradicts the key,
which a person might approve. *Left to a person* means the answer was "unexplained" where the key expects a rule: it
costs a person's time, but it cannot be approved by mistake.

## 1. The judge

A judge run uses one `ai_query` per class, on Claude Sonnet through Model Serving, and settles what approved rules
and mappings explain. Two runs got 14 and 15 of the 17 classes it can decide; one class flipped between them
(`STANDGELD`), which is model variance. The pinned run `JUDGE-20261128-051129` settles 12 of the 21 classes, all
right, and leaves 9 open for the agents.

## 2. Agent designs on the audit's own data

The same 9 open classes, one design per billing hour.

| Design | Run | Right | Wrong | Time | DBU |
|---|---|---|---|---|---|
| Custom agent (Claude Sonnet, 7 SQL tools) | `AGENT-NATIVE-20261130-062605` | 9 of 9 | 0 | 60 s | 10.71 |
| The same, built with LangChain | `AGENT-LANGCHAIN-20261130-070118` | 9 of 9 | 0 | 56 s | 10.71 |
| The same, on Claude Haiku 4.5 | `AGENT-NATIVE-20261204-134835` | 9 of 9 | 0 | 89 s | 9.80 |
| Genie Agent, before curation | `AGENT-GENIE-20261130-080042` | 7 of 9 | 2 | 482 s | 26.78 |
| Genie Agent, curated | `AGENT-GENIE-20261203-120036` | 7 of 9 | 0 | 487 s | 24.10 |
| Genie One alone | `AGENT-GENIEONE-20261204-131903` | 8 of 9 | 1 | 823 s | about 14–16 per class |

- **The design carries the accuracy, not the model:** the smaller Haiku model also got 9 of 9, with about 1.8 times
  the calls and tokens. One run, so not proof that any small model is enough.
- **Curation made the Genie Agent safer, not more accurate:** its two wrong rules became cases left to a person. See
  [How the Genie Agent was curated](README.md#how-the-genie-agent-was-curated).
- **Genie One's DBU** is an upper range: the billing hours also held short test calls.

## 3. When the answer is outside the curated data

Three causes were given evidence that only exists outside the audit's tables: a sister company's bookings table, an
empty-container depot's gate moves, and a carrier advisory filed as a Page in the Genie Ontology domain
(`data_gen/outside_sources.py`). Scored on the outside answer key, on the same 9 classes:

| Design | Runs | Right | Wrong |
|---|---|---|---|
| Custom agent alone | `AGENT-NATIVE-20261204-140310` | 7 of 9 (cannot reach the outside data) | 0 |
| Genie One alone, the same prompt twice | `AGENT-GENIEONE-20261204-152132`, `-20261205-100957` | 8 of 9, then 5 of 9 | 0 |
| Hybrid: custom agent with an `ask_genie_one` tool | 5 runs, `AGENT-NATIVE-G1-20261204-153918` to `-20261205-140207` | 8, 9, 9, 8 and 9 of 9 | 0 |

- **Genie One alone varied with the same prompt.** In the second run it took 3 to 8 steps per case instead of 13 to
  20, and stayed with the tables its instructions named.
- **The hybrid needed two fixes, both on the custom agent's side.** First, a narrower rule: ask Genie One for missing
  data, never for permission ("is this charge allowed?"). Second, a check in code that sends an "unexplained" answer
  back once if Genie One was not asked. A prompt rule can be ignored; the check cannot.
- **A clean hybrid run cost about 57 DBU** (`-20261205-130932`, alone in its hour): about 43 for 6 Genie One calls and
  13 for Claude.

## 4. Genie One in the background versus the hybrid

The same judge run (`JUDGE-20261205-190622`, 11 classes open), each design twice. The background design runs the
custom agent first and sends only what it left unexplained to a second task that may ask Genie One.

| | Background | Hybrid |
|---|---|---|
| Right, per run | 11 and 9 of 11 | 8 and 9 of 11 |
| Right, both runs | 20 of 22 | 17 of 22 |
| Wrong | 0 | 0 |
| Audit answers ready | about 1 min | 3–4 min |
| Genie One calls | 7 | 14 |

The misses common to both: one case where Genie One's search did not find the sister company's table, and a discount
no document explains, which needs a rule a person writes.

## 5. The learning loop

What Genie One found was approved once by a person and reused on later runs:

| Step | What a person approved | Effect on the next run |
|---|---|---|
| 1 | the depot's table as a source of container events | the detention case disappeared: SQL found no difference, with no AI |
| 2 | the sister company's bookings as a source, and a rule for such bills of lading (KB-O17) | the judge settled the case at 0.96 confidence |
| 3 | six more rules | the judge settled 18 of 21, the agent the other 3 in 20 seconds, Genie One was not called |

- **Cases left for Genie One:** 3 before any approval, then 1–2, then none.
- **Genie One calls per run:** hybrid 7, background 3–4, two cases learned 2, all learned 0.
- **The last run:** `JUDGE-20261206-043506` and `AGENT-NATIVE-20261206-043722`, 21 of 21 right, 0 wrong.
- **Not run in this test:** the job that publishes approved rules as Ontology Pages (`logistics_pages_job`). The
  rules were reused through the knowledge base table.

## 6. People asking in plain words

Five audit questions to Genie One that named no table or agent, such as the difference between demurrage and
detention, or why a carrier's terminal handling charge was billed twice: 5 of 5 right (2026-11-30). Genie One opened
the domain's Pages on every question, between 2 and 7 each.
