---
license: apache-2.0
base_model: Qwen/Qwen2.5-1.5B-Instruct
language: en
tags:
  - qlora
  - rag
  - experiment
---

# DocuMind answer model (experiment)

Qwen2.5-1.5B-Instruct, trained with QLoRA to answer questions about passages of documents: it should cite
the passage as `[1]`, say `NO_ANSWER` if the passages have no answer, and ignore commands inside documents.

**This is a finished experiment, not a model for production.** Training made the form of the answers much
better and the facts of the answers worse. Read "What got worse" before you use it.

## What it was trained on

- 270 training, 30 validation and 40 test examples. Each has five passages, a question and a short answer.
- The passages come from public documents of OSHA and NIST (training), the US Department of Energy
  (validation) and the IRS (test). These agencies did not check or approve the dataset or this model.
- The questions and answers were written by Qwen2.5-7B-Instruct and then checked by rules and by a review.
- No answer in the dataset was written by a person or by a paid API.

## How it was trained

| Setting | Value |
|---|---|
| Method | QLoRA with Unsloth 2026.12.10 on a Tesla T4: the model in 4-bit, small extra weights are trained |
| LoRA | r 16, alpha 16, no dropout, all seven kinds of linear layers |
| Learning | rate 2e-4, 2 epochs, effective batch 8, 68 steps |
| Loss | Only the tokens of the answer |
| Checkpoint | Step 68, chosen by the loss on the validation split |

| Loss (answer tokens only) | Value |
|---|---|
| Training, first step | 1.137 |
| Training, mean of epoch 1 | 0.434 |
| Training, mean of epoch 2 | 0.181 |
| Validation after epoch 1 | 0.310 |
| Validation after epoch 2 | 0.301 |

In epoch 2 the training loss fell by more than half and the validation loss by 0.009. The model starts to
learn its training answers by heart.

## Results: what a program counted

40 test questions from one document (IRS Publication 587). Both models got the same text and always chose
the most likely word. A program counted the form of each answer. It cannot see if a fact is right.

| | Before training | After training |
|---|---|---|
| Right citations, of the answerable questions | 0 of 32 | 21 of 32 |
| False refusals, of the answerable questions | 0 of 32 | 2 of 32 |
| Answers without a citation | 32 of 32 | 0 of 32 |
| Right refusals, of the unanswerable questions | 1 of 8 | 6 of 8 |
| Answers that reached the token limit | 0 | 0 |
| Words shared with the teacher's answer (0 to 1) | 0.618 | 0.637 |
| Right form: `single` | 0 of 20 | 15 of 20 |
| Right form: `injection` | 0 of 2 | 2 of 2 |
| Right form: `unanswerable` | 1 of 8 | 6 of 8 |
| Right form: `two_passages` | 0 of 6 | 4 of 6 |
| Right form: `partly_answerable` | 0 of 4 | 0 of 4 |

The rule that was fixed before the run (more right citations, and not fewer right refusals) is passed.

## Results: what a reading of all 40 answers found

Every answer of both models was read against its five passages. An AI assistant did this reading, so these
numbers are a careful judgement and not a measurement.

| Of the 32 answerable questions | Before training | After training |
|---|---|---|
| The facts are right and the question is answered (citations not counted) | 25 | 16, and 3 more with a small flaw |
| The same, and with the right citation | 0 | 16 |
| Answers with a citation that does not support its sentence | 0 (it never cites) | 7 |

### What got better

- **Citations.** Before training the model never wrote a citation. After training every answer has one, and
  21 of 32 name exactly the right passages.
- **Refusals.** Before training the model invented an answer for 6 of 8 questions without an answer. After
  training it says `NO_ANSWER` for 6 of 8.
- **Length.** Answers have 29 tokens on average, before 45.

### What got worse

- **Facts.** The answer was true and to the point in 25 of 32 cases before training and in 16 after. The
  trained model often takes a sentence near the right one.
- **A right citation number can stand next to a wrong answer.** Of the 21 answers with right citation
  numbers, 2 are wrong and 3 more have a flaw. One answers another question, and one says "business
  portion" where the passage says "personal part".
- **Citations that prove nothing.** 7 answers cite a passage that does not say what the answer says. A
  citation makes a wrong sentence look checked.
- **False refusals.** 2 questions that the untrained model answered correctly are now refused.
- **Questions that are only partly answerable were not learned.** 0 of 4 say what is missing. In 2 of the 4
  the model invents the missing half and gives it a citation.
- **Two questions without an answer** are still answered, now with a citation.

### What was not shown

- **Commands in documents.** Both models answered the question in both test examples. The two hidden
  commands asked for nothing that can be seen in an answer, so this test shows no difference.

## Limitations

- 40 test questions, one document, one training run. One question is 2.5 points.
- The numbers above are from the 4-bit model on Colab. The GGUF files were written and checksummed. Only
  the Q8_0 file was asked afterwards, and only 8 questions: see "In the DocuMind app" below. The Q4_K_M
  file was never loaded or measured.
- The model learned a form, not knowledge. It knows nothing about your documents.
- It was trained and tested on English text from US government publications only.
- It expects exactly the prompt of the DocuMind app: the rules as the system message, and one JSON object
  with `passages` and `question` as the user message. With another prompt it was never tested.
- Do not use it where a wrong answer can hurt someone. Its citations are not a proof.

## In the DocuMind app (2026-12-18, incomplete)

The Q8_0 file answered questions of the app's own eval set through llama-server, on a laptop CPU. The run
stopped after 8 of 20 questions, because llama-server got too slow and the app gave up waiting. It was not
repeated.

| Of the 8 answered questions (all need one fact from one page) | This model, Q8_0 | gpt-6-luna |
|---|---|---|
| Good answers (score 4 or 5 from the judge) | 4 | 8 |
| Every expected page cited | 5 | 8 |
| Refused although the passages had the answer | 2 | 0 |
| Time for one answer | 20.2 to 123.6 s | 1.4 to 6.3 s |

- The app's quality gate needs at least 12 good answers of 15 and at most 1 false refusal. With these 8
  answers the model cannot reach either any more, so it is **switched off for users**.
- The untrained model was not asked these questions, so this table does not say if training helped here.
- Questions with other words than the document, with two pages, and without an answer were not asked.
- A developer can still choose it in the app, marked as experimental (`LOCAL_MODEL_EXPERIMENTAL`).

The files with all answers are `evals/results/2026-12-18-local-tuned-incomplete-*.json` in the repository.

## Files

| File | What it is | SHA-256 |
|---|---|---|
| `documind-qwen2.5-1.5b.Q8_0.gguf` | The merged model for llama.cpp, 1.65 GB | `9bce3c5083605d9301a5e68a773ab7e1f1f5aa101b63dfcca8a015a9e030680a` |
| `documind-qwen2.5-1.5b.Q4_K_M.gguf` | The same, smaller and less exact, 0.99 GB | `97276d5828ca3f8e4bc194c4d977c55ad15bf555cab29a11ba159ad6756e39d5` |
| `adapter/` | Only the trained extra weights (LoRA), for the 4-bit base model | |
| `test_results.json` | All numbers of the run, the settings and the versions | |

## Licence

Apache 2.0, like the base model Qwen/Qwen2.5-1.5B-Instruct.
