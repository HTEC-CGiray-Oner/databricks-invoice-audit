# Calling Genie One from an agent

Notes from this case for anyone who wants an agent to use Genie One, the assistant that searches across a Databricks
workspace. They combine what the runs showed ([RESULTS.md](RESULTS.md)) with what the Databricks documentation and
Databricks staff confirmed afterwards. Checked in December 2026; the API is in Beta, so check the docs again.

## How this case uses it

The custom agent has an eighth tool, `ask_genie_one` ([src/agents/run.py](src/agents/run.py)). It sends one question
in plain words, opens a new conversation for each one, and returns Genie One's final answer as text. In the background
design, only the cases the agent could not explain go to a second job task that may use this tool:

```yaml
- task_key: agent        # custom agent, every open class
  spark_python_task: {python_file: ../src/agents/run.py}
- task_key: research     # Genie One only for what is left
  depends_on: [{task_key: agent}]
  spark_python_task:
    python_file: ../src/agents/run.py
    parameters: ["--after-run={{tasks.agent.values.run_id}}"]
```

The first task passes its run id on as a task value. The full job is in
[resources/logistics_agents.job.yml](resources/logistics_agents.job.yml).

## What worked

- **Ask Genie One to find, and let the agent decide.** Genie One alone scored 8 of 9 and then 5 of 9 with the same
  prompt. As a tool that fetches evidence for a custom agent, in the background design, the two runs together got 20
  of 22 right and none wrong.
- **One short, concrete question per case.** Name the carrier, the bill of lading or container, and what is missing.
  Questions like "whose shipment is this bill of lading?" found the sister company's bookings; giving Genie One the
  whole case kept it inside the tables its instructions named.
- **Ask for missing data, never for permission.** Questions like "is there a document that allows this surcharge?"
  came back empty and made the agent hesitate on charges it should have disputed. A charge with no contract term is a
  finding in itself.
- **Enforce the rule in code.** The prompt told the agent to ask Genie One before answering "unexplained", and it
  sometimes didn't. A check in code now sends such an answer back once ([src/agents/run.py](src/agents/run.py)).
- **Keep what it finds, after a person approves it.** A finding goes into an approved rule or source, which the judge
  and SQL reuse on every later run. Genie One is then asked once per case, not once per run.
- **Run it in the background.** The audit's answers were ready in about a minute; the research task followed. In the
  hybrid design, every run waited 3 to 4 minutes for Genie One.

## Things to know

- **Where it missed in the audit.** On its own it disputed a bill of lading the shipper had no record of, from a
  pattern rather than a source. Case by case, with the Genie Agent's misses: [GENIE_MISSES.md](GENIE_MISSES.md).
- **Memory carries across conversations.** A new conversation per question is not a clean slate: Genie One keeps a
  per-user personalization memory. In one test it recalled an answer from an hour earlier and repeated it. Delete the
  Genie One history before measured runs; conversations an agent has with a Genie Agent also appear in that history.
- **Its search varies.** It found the sister company's table in most runs, but not all, with equally good questions.
  The search for outside tables is ranked, so a table it can read is not always found.
- **It searches with the caller's own permissions.** Genie One sees only what the calling identity can read in Unity
  Catalog. In these tests that was a person's identity; in a job it should be a service principal with read grants on
  every source Genie One should find. What it can reach is then set by grants, not by the agent.
- **Approval does not grant access.** Approving an outside table as a source records the decision; the job still
  reads the table with its own identity.
- **Cost.** A short question cost about 7 DBU here; a whole case given to Genie One alone, about 14 to 16. Genie usage
  is billed under its own SKU, apart from model serving.

## The API

From the [Genie One API documentation](https://docs.databricks.com/aws/en/genie-one/api):

- **Status:** Beta. A workspace admin turns on the Genie One API preview. For a generally available route, use the
  Genie One MCP server ([docs](https://docs.databricks.com/aws/en/agents/mcp-tools/genie-mcp)).
- **Authentication:** for jobs and other automated use, a service principal with OAuth M2M and the `genie` scope. The
  caller needs SELECT on the data and CAN USE on any warehouse it names.
- **Endpoints:** create with `POST /api/2.0/genie/one/responses` (server-sent events); read one with
  `GET /api/2.0/genie/one/conversations/{conversation_id}/responses/{response_id}`.
- **Recovery:** save both ids from the `response.created` event. If the stream drops, poll with the GET; don't send
  the POST again, because each POST starts a new response.
- **Errors:** retry 429 with exponential backoff; on 409, wait for the active response in that conversation to
  finish; retry a failed response only if its error says it is retryable.

**In this repo:** `ask_genie_one` still calls an internal route (`/api/2.0/data-rooms/tools/onechat/responses`) and
retries 429 with backoff, but does not yet recover a dropped stream. Moving it to the documented endpoint is a known
follow-up.

## Where context belongs

The layering Databricks staff recommended for an agent that calls Genie One (answering a question in a Genie
webinar, December 2026), and where this case keeps each part:

| Layer | What it holds | In this case |
|---|---|---|
| Metric views | the math: KPI definitions, so every caller gets the same number | not needed: the audit decides charges, not totals |
| Pages in the Genie Ontology | the meaning: business terms, definitions, policies; used for every caller | the domain's Pages: concepts, approved rules, the carrier advisory ([src/ontology/](src/ontology/)) |
| Genie Agent | the use case: rules, joins, example SQL, trusted functions; Genie One looks for a relevant one first | the curated Genie Agent ([src/agents/genie_space.py](src/agents/genie_space.py)) |
| Skills | personal workflows in the Genie One chat; not for agent calls | not used |
| The calling agent | the output format and orchestration | the custom agent's prompt, tools and checks ([src/agents/](src/agents/)) |

That Genie One looks for a relevant Genie Agent first likely explains why, given the whole case, it stayed in the
audit's tables, and why a narrow question that the Genie Agent cannot answer pushes it to search wider.
