# Evals

`questions.json` holds 20 questions about the PDFs in `sample_data/`, with the correct answers.
The eval runner of Phase 4.2 will use it to measure answer quality.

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
