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

