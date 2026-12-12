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

| Design | Run | Right | Left to a person | Wrong | Time for the 9 | DBU |
|---|---|---|---|---|---|---|
| Custom agent (Claude Sonnet, 7 SQL tools) | `AGENT-NATIVE-20261130-062605` | 9 of 9 | 0 | 0 | 60 s, 4 at a time (~18 s per case) | 10.71 |
| The same, built with LangChain | `AGENT-LANGCHAIN-20261130-070118` | 9 of 9 | 0 | 0 | 56 s, 4 at a time | 10.71 |
| The same, on Claude Haiku 4.5 | `AGENT-NATIVE-20261204-134835` | 9 of 9 | 0 | 0 | 89 s, 4 at a time (~29 s per case) | 9.80 |
| Genie Agent, before curation | `AGENT-GENIE-20261130-080042` | 7 of 9 | 0 | 2 | 482 s, one at a time (~54 s per case) | 26.78 |
| Genie Agent, curated | `AGENT-GENIE-20261203-120036` | 7 of 9 | 2 | 0 | 487 s, one at a time (~54 s per case) | 24.10 |
| Genie One alone | `AGENT-GENIEONE-20261204-131903` | 8 of 9 | 0 | 1 | 823 s, one at a time (63–102 s per case) | about 14–16 per class |

For three of the nine cases the expected answer is "unexplained": the evidence doesn't settle them, so a person
decides. *Right* includes those.

- **The design carries the accuracy, not the model:** the smaller Haiku model also got 9 of 9, with about 1.8 times
  the calls and tokens. One run, so not proof that any small model is enough.
- **Curation made the Genie Agent safer, not more accurate:** its two wrong rules became cases left to a person. See
  [How the Genie Agent was curated](README.md#how-the-genie-agent-was-curated).
- **Genie One's DBU** is an upper range: the billing hours also held short test calls.
- **Before reading the gap between the custom agent and the Genie designs,** see
  [Reading the comparison fairly](#reading-the-comparison-fairly): the setup favoured the custom agent.

### Reading the comparison fairly

All designs got the same rules. The custom agent's system prompt ([src/agents/prompt.md](src/agents/prompt.md), 55
lines) and the Genie Agent's instructions ([src/agents/genie_instructions.md](src/agents/genie_instructions.md), 40
lines) share the same constraints, investigation steps and four verdicts. Genie One got the Genie Agent's instructions
followed by the same case question. Two of the shared rules matter most for the results:

> - Never assign fault from a difference alone. Incomplete data on the shipper's side (for example a missing
>   container event) is a reason for UNEXPLAINED, not for a dispute.
> - A few scattered lines with unrelated values and nothing else: UNEXPLAINED.

Each Genie case started with this question, after the instructions ([src/agents/genie.py](src/agents/genie.py)):

```text
Class {class_id} ({class_label}): {finding_count} lines. The judge (run {judge_run_id}) left it unexplained;
it said: {judge}.
Research this class and give one verdict for it, ending with the verdict as one JSON object on its own line.
```

The rules were the same, but the setup was not neutral, and it favoured the custom agent:

| | Custom agent | Genie Agent | Genie One |
|---|---|---|---|
| Case evidence | handed over in the prompt: the case, the judge's view, rule candidates, sample lines | in a table it has to query (`class_evidence`) | the same table, if it finds it |
| Tools | 7 read-only SQL tools, 12 calls at most | the same 7 as trusted functions (after curation), plus its own SQL | its own choice across the workspace |
| Answer checks ([verdict.py](src/agents/verdict.py)) | during the run: an invalid answer goes back, up to 2 retries | the same checks, after the run, no retry | the same checks, after the run, no retry |
| Model | Claude Sonnet, chosen for the task | Genie's own | Genie One's default at the time |
| Who shaped the prompt | written for it first | adapted from it | adapted from it, written for a Genie Agent |
| Cases at a time | 4 | 1 | 1 |

So the gap says less about the Genie products than the scores alone suggest:

- **The prompt was written for the custom agent first** and adapted for Genie. A prompt written for Genie from the
  start might score differently.
- **The answer key encodes one audit policy.** All three wrong Genie answers were disputes on cases the key sends to
  a person: twice a bill of lading the shipper had no record of (once from each Genie design), and once terminal
  handling rates scattered with no pattern. The key and the instructions say missing data on the shipper's side goes
  to a person. Genie One reasoned that the bill of lading number "breaks the sequential pattern" and disputed it.
  That breaks the stated rule, but a different auditor could defend the dispute.
- **The curated Genie Agent's two "left to a person" cases** were surcharges with no contract basis. It found the
  facts (no contract term, no approved rule) but didn't turn them into a proposed dispute: cautious rather than wrong.
- **One run per design** in this round. Later rounds showed Genie One varying between 8 and 5 of 9 with the same
  prompt, so a single run is a sample, not a rate.
- **Genie is built for questions, not for verdicts in a fixed JSON format.** The task asked for something closer to
  what a custom agent is designed for.
- **The run times aren't like for like:** the custom agent ran four cases at a time, the Genie designs one at a time.
  Compare the time per case.

The misses case by case, what separates a supported dispute from one with no source, and how curation changed
the Genie Agent's answers: [GENIE_MISSES.md](GENIE_MISSES.md).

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
