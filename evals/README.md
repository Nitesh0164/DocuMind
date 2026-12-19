# Evals

`questions.json` holds 20 questions about the PDFs in `sample_data/`, with the correct answers.
`run_evals.py` asks them, scores the answers and saves the result in `results/`.

The three PDFs are fictional: an employee handbook, a product manual and a security policy of
the invented company "Tavrel Instruments".

| Type | Number | What it tests |
|---|---|---|
| `single` | 8 | One fact from one page |
| `reworded` | 4 | The question uses other words than the document |
| `multi` | 3 | The answer needs two pages |
| `unanswerable` | 5 | The app must refuse. Here `answer` is `null` and `sources` is empty |

Each source has the `file`, the `page` and an exact `quote` that proves the answer. `page` is
the position in the file, starting at 1. In a quote from a table, the cells of a row follow each
other.

The PDFs are built from the Markdown files in `sample_data/source/`. If you change a source or a
question, run these from the folder `backend`:

```
uv run python ../sample_data/build_pdfs.py
uv run pytest tests/test_eval_questions.py
```

The test proves that each quote is on its page, and on no other. It cannot prove that an answer is
correct, or that an unanswerable question really has no answer. A person has to check that.

## Run the evals

Start the Docker stack with `make up`, and commit your changes: each result names the Git commit
it belongs to. Then, from the folder `backend`:

```
uv run python ../evals/run_evals.py --name baseline
uv run python ../evals/run_evals.py --name top-k-3 --top-k 3 --compare-to ../evals/results/<baseline file>
```

This only shows the estimated cost. **With `--yes`, it asks the real OpenAI and costs money.**

| Metric | Meaning |
|---|---|
| Correctness | The model compares the answer with the expected one and gives 1 to 5. 4 and 5 are good. A wrong refusal gets 1 |
| Citation hits | Every expected page was cited |
| Retrieval hits | Every expected page was among the passages that the model got |
| Refusal accuracy | It refused when it should, and answered when it should |
| Latency | From the question to the complete answer. With 20 questions, p95 is nearly the slowest one |
| Cost | From the usage rows, for the app and the judge separately |

- **Separate data:** the evals use the database `documind_eval`, their own ChromaDB collection
  and temporary files. The data of the app is never read or changed.
- **Daily limit:** all runs use one user, so they share `DAILY_COST_LIMIT_USD`. It covers
  embeddings, answers and the judge. A run that does not fit any more does not start.
- **Comparing:** only top-k may differ from the baseline. The code, questions, models, prompts
  and the index must be the same.
- **Incomplete runs:** after the first failed call, the run stops and is saved as `incomplete`,
  without metrics. It cannot be a baseline.
- **Trial:** if `OPENAI_BASE_URL` leads to a fake OpenAI, the run uses yet another database and
  saves its result in the temporary folder of the system.

## Testing the local model (Phase 7.3)

`--answer-model local` lets the model in llama-server write the answers. It goes through the
same `ChatService` as in the app, so the citation filter, the cost guard and the refusal rule
are the same. The search (one embedding for each question) and the judge stay with OpenAI, so
a local run still costs a little, and the estimate shows how much.

```
# from the repository root: start the model. LOCAL_MODEL_FILE is a file in the folder models/
LOCAL_MODEL_FILE=<file>.gguf LOCAL_MODEL_NAME=<name> docker compose --profile local up -d llama
# from backend/: the same name, so that the result is saved under the right model
LOCAL_MODEL_NAME=<name> uv run python ../evals/run_evals.py --name local-<name> --answer-model local
```

The runner asks llama-server which model it runs and stops if the name is another one. It never
falls back to OpenAI: if llama-server does not answer, the run is saved as incomplete.

`compare_models.py` reads result files, which is free. It puts the runs side by side, checks
that they did the same work (same questions, PDFs, index, prompts, judge, top-k, and the same
retrieved pages for every question) and decides the gate:

```
uv run python ../evals/compare_models.py --base <untrained>.json --tuned <fine-tuned>.json \
    --reference results/2026-12-16-baseline.json --out ../evals/results/<name>.md
```

| Requirement | Measure | Bar |
|---|---|---|
| Factual correctness | Answers with a judge score of 4 or 5, of 15 | At least 12, and not fewer than the untrained model |
| Citation grounding | Answers that cite every expected page, of 15 | At least 12, and more than the untrained model |
| Citation grounding | Citations that do not support their sentence | At most 1 |
| Refusal quality | Right refusals, of the 5 questions without an answer | At least 4 |
| Refusal quality | False refusals, of the 15 questions with an answer | At most 1 |
| Refusal quality | Right decisions to answer or refuse, of 20 | Not fewer than the untrained model |

A program cannot count the third line. A person reads the answers and the cited passages in the
output file and gives the number with `--unsupported`. Until then the gate is not passed. If one
line fails, `LOCAL_MODEL_ENABLED` stays `false`. The bars were fixed before the first run and
must not be changed afterwards to let a model pass.

### Result of 2026-12-18: incomplete, and the gate is not passed

The fine-tuned model (Q8_0) was asked twice. Both runs stopped, so `compare_models.py` refuses them and
there is no gate report. Nothing was repeated after that.

| File in `results/` | What happened |
|---|---|
| `2026-12-18-local-tuned-incomplete-19815b5c.json` | Stopped at the first question: llama-server did not answer (`llm_unavailable`). No answers |
| `2026-12-18-local-tuned-incomplete-22021286.json` | 8 answers (q01 to q08), then q09 failed with `llm_unavailable` |

The 8 answers of the second file, next to the default model in `2026-12-16-baseline.json`. All 8
questions are of the type `single`, and for each of them the search gave both models the same pages:

| | Fine-tuned Qwen, Q8_0 | gpt-6-luna |
|---|---|---|
| Good answers (score 4 or 5) | 4 of 8 | 8 of 8 |
| Citation hits | 5 of 8 | 8 of 8 |
| Retrieval hits | 8 of 8 | 8 of 8 |
| False refusals | 2 (q01, q04) | 0 |
| Time for one answer | 20.2 to 123.6 s | 1.4 to 6.3 s |
| Cost of the judge | $0.00026410 | |

What the 4 bad answers were: q01 and q04 were refused, although the right page was among the passages.
q06 and q07 say "The passages do not say ..." and cite the page that says it. These two count as citation
hits, because that measure only compares page numbers. q02 is right, but cites page 5 for a fact of page 4.

Two lines of the gate cannot pass any more, whatever the other 12 questions would have given. This is
arithmetic on the incomplete file, not an output of `compare_models.py`:

- **False refusals:** 2 already, and the bar is at most 1.
- **Good answers:** 4 of the first 8. With all 7 other answerable questions right, that is 11, and the bar
  is 12.

So `LOCAL_MODEL_ENABLED` stays `false`. The model can only be tried by a developer, see "Try the model as
a developer" in `finetune/README.md`.

Limits of this result:

- **8 of 20 questions.** No `reworded`, `multi` or `unanswerable` question was asked. Right refusals were
  not measured at all.
- **No run of the untrained model.** The lines of the gate that compare with it have no number, and nobody
  can say from these files if training helped on these questions.
- **No person counted the unsupported citations.** That line of the gate is open.
- **One run, one judge.** The baseline of gpt-6-luna was judged on another day.
- **Only Q8_0.** The Q4_K_M file was never asked.
- **Why it stopped is not proven.** The log of llama-server shows that reading a prompt fell from about
  100 tokens per second to 12, and writing from 17 tokens per second to 1. Then the app gave up
  waiting (its limit is 120 seconds by default). Too little free memory would fit this pattern, but nobody
  measured the memory at that time.

## The agent with the real model (Phase 8.1g)

`run_evals.py` does not ask the agent. On 2026-12-19 the agent was asked five questions by hand, each
exactly once, against the real gpt-6-luna and the real Tavily. All numbers below are from
`results/2026-12-19-agent-manual.json`, which also holds each question, answer, step and usage row.

Configuration of these runs (commit `33da978`):

| Setting | Value |
|---|---|
| Model, prompt | gpt-6-luna, `agent@2` |
| Embeddings | text-embedding-3-small |
| Model calls in one run | at most 5, a summary counts as one |
| Cost of one run | at most $0.01 (`AGENT_MAX_COST_USD`), reservations included |
| Cost of one user in one day | at most $0.025 (`DAILY_COST_LIMIT_USD`) |
| Time of one run | at most 60 seconds |
| Web search | Tavily, depth `basic`, off unless the user allows it for this one question |
| Documents | the three PDFs of `sample_data/`, 45 chunks, one new user |

| Case | Question about | Tools the model chose | Model calls | Time | Cost | Result |
|---|---|---|---|---|---|---|
| T1 | Two deadlines after a stolen laptop | `search_documents` | 2 | 5.64 s | $0.00045674 | partial |
| T2 | A price that no document has | `search_documents` | 2 | 5.27 s | $0.00044287 | pass with a note |
| T3 | A report on annual leave, with one fact that is missing | `search_documents`, `generate_report` | 2 | 7.49 s | $0.00051819 | pass |
| T4 | A summary of the security policy | `summarize_document` | 3 | 7.14 s | $0.00076133 | pass |
| T5 | A public fact from the web | `web_search` | 2 | 5.47 s | $0.00025612 | pass |

- **Cost:** $0.00243525 for the five runs and $0.00032616 for indexing the PDFs, $0.00276141 in all.
  No usage row is an estimate. Tavily: 1 credit. Before the search, 0 of the 1,000 free credits of
  the month were used.
- **T1, partial:** the answer gives the deadline for the Service Desk, with the right page. The
  deadline for the police is missing. The model wrote 74 more characters without a valid citation,
  and the citation check removed them. In this run, the user was not told.
- **T2, pass with a note:** no price was invented and the web was not used. The answer is not the
  fixed refusal: it says, with a citation, that the manual names the part but no price. This is
  accepted, because the cited page supports it.
- **T3:** all three findings are on the pages they cite. The cost of the dental plan is listed under
  "Not found in the sources". The downloaded file is byte-equal to the saved answer.
- **T4:** the tool read 6 of the 12 parts of the document, and the step and the answer both say so.
- **T5:** the answer (2018) cites three web pages. Two of them were read afterwards and state it.
  The third answered HTTP 403 and is **not verified**.
- **Every run:** the saved conversation equals the live answer, and the cost in the `done` event
  equals the sum of the usage rows of the run.

After these runs, one thing was changed: an answer that lost text to the citation check now says
"Part of this answer named no source and was removed. The answer may be incomplete." The check
itself is as strict as before. This was tested with a fake model only. T1 was not asked again, so
no number above includes this change.

Limits of this result:

- **One run per case.** It shows that a case can work, not how often it does.
- **No real run reached a limit.** The longest took 7.49 of 60 seconds, the most expensive
  $0.00076133 of $0.01. Timeout, budget and the fifth model call are covered by tests with a fake
  model only.
- **T1:** nobody knows if the search found the passage with the police deadline.
- **T5:** one cited web page is not verified.
- **Recorded cost, not billed cost.** The costs are the usage rows of DocuMind: tokens that the
  API reported, times the list prices. The bill of OpenAI was not read.
- **Small documents,** written for this project.
