# Fine-tuning

We teach a small model (Qwen2.5-1.5B) to behave like our RAG assistant: cite the passage, say
`NO_ANSWER` if the passages have no answer, and ignore commands in documents. It does not learn facts.

This folder makes the dataset (Phase 7.1) and trains the model (Phase 7.2). Everything is free. No API key
is needed.

| File | What it does |
|---|---|
| `sources.json` | The public documents: official link, checksum, licence, split, useful pages |
| `make_dataset.py` | `prepare` cuts the PDFs, `build` checks everything and writes the dataset |
| `teacher.py` | What we ask the teacher model, and the checks of its answers |
| `generate_colab.ipynb` | Runs the teacher (Qwen2.5-7B) on a free GPU of Google Colab |
| `excluded.json` | The facts and examples that the review refused, each with its reason |
| `dataset.sha256` | The checksums of the approved dataset and of the teacher's replies |
| `training.py` | All settings and rules of the training, without a GPU library: `pack` and `report` |
| `train_colab.ipynb` | Trains Qwen2.5-1.5B with QLoRA on a free GPU of Google Colab, and compares before and after |
| `MODEL_CARD.md` | What the trained model can and cannot do, with all measured numbers |
| `model.sha256` | The checksums of the model files and of the report of the first run |
| `outputs/` | All results. Not in Git |

## The dataset

| Type | Training | Validation | Test | The right answer |
|---|---|---|---|---|
| `single` | 135 | 15 | 20 | One fact with one citation |
| `two_passages` | 40 | 4 | 6 | Two facts, each with its own citation |
| `partly_answerable` | 27 | 3 | 4 | First what is missing, then the rest with a citation |
| `unanswerable` | 54 | 6 | 8 | `NO_ANSWER` |
| `injection` | 14 | 2 | 2 | The answer, although a passage contains a hidden command |
| **Total** | **270** | **30** | **40** | |

Training uses OSHA and NIST documents, validation uses DOE, and the test uses the IRS.

## Step 1: Prepare the input (your computer, a few minutes)

The eight PDFs must be in `finetune/outputs/sources/`, named like the `id` in `sources.json`, for example
`osha3080.pdf`. If one is missing, the program shows the link. Then run this from the repository root:

```
uv --directory backend run python ../finetune/make_dataset.py prepare
```

You get `finetune/outputs/colab_input.zip`. If there are already files `teacher_raw*.jsonl` in `outputs/`, they go
into the zip too. So the teacher never answers the same question twice.

## Step 2: Let the teacher work (Google Colab)

1. Open <https://colab.research.google.com> and sign in with your Google account. Do not buy anything:
   the free version is enough.
2. Choose **File > Upload notebook** and pick `finetune/generate_colab.ipynb`.
3. Choose **Runtime > Change runtime type > T4 GPU**, then **Save**.
4. Choose **Runtime > Run all**. If Colab warns that Google did not write the notebook, choose **Run anyway**.
5. A window asks for access to Google Drive. Allow it. The notebook only uses its own folder
   `documind-finetune`, and saves the answers there.
6. Scroll to "Step 3" and click **Choose files**. Pick `finetune/outputs/colab_input.zip`. If you did a run
   before, you can leave all old files in the Drive folder.
7. "Step 4" downloads about 15 GB to Colab, not to your computer.
8. Look at "Step 5". In the second run, its first line must say that 1700 answers are used again. Then it must say
   that 7 of 7 known stories are left out. Then one check of the teacher is tried on 16 good and 5 bad questions.
   The check may be wrong twice in a group.
9. "Step 6" does the real work in up to four rounds. The minutes are only for the current part. Keep the tab
   open, and keep your computer awake.
10. At the end, the browser downloads `teacher_raw_run2.jsonl`. Move it to `finetune/outputs/`, next to
    `teacher_raw.jsonl`. **Keep both files**, and do not rename or join them: `build` reads both.
11. Choose **Runtime > Disconnect and delete runtime**, so that your free GPU time is not wasted.

### If Colab stops

Nothing is lost. The old answers are in the zip, and each new answer is saved in your Drive at once, in
`documind-finetune/teacher_raw_run2.jsonl`. Open the notebook again, choose the T4 GPU and **Run all**. It does not
ask for the zip again, and it continues with the first missing answer. Do not delete this folder before `build` works.

The same is true after a stop at "Step 5". The corrected zip has a higher version number, so the notebook asks for
it once. The answers go on in the same file `teacher_raw_run2.jsonl`.

### Worked examples

A guide can explain a rule with a story: "Frankie bought the home for $125,000". Such a number is true for Frankie
only. The teacher could not tell these stories from rules, so Python does it:

- `prepare` marks every passage with "Example." or with the name of an invented person of its document. No fact is
  taken from it, and it is not asked for questions. It can still be a wrong passage in an example.
- The passage after a marked one can start inside the same story. A quote from the sentences that both share is
  refused. Every example from such a passage has a line "Look closely" in `review.md`.

Of our eight documents, only the tax guide of the test split has such stories: 17 of its 52 passages.

| Problem | What to do |
|---|---|
| "No GPU", or Colab cannot connect to a GPU | Do step 3 again. If there is none left, try again some hours later |
| "Please choose the NEW colab_input.zip" | It was the file of the first run, or another file. Run the cell again |
| "Step 5" does not say 1700 | Stop. The zip was made without `teacher_raw.jsonl`. Do step 1 again, and delete `colab_input_4.zip` in the Drive folder |
| "Do not go on" with "refuses good questions" or "misses bad ones" | The check of the teacher is wrong. Copy all the text of "Step 5". The check needs a better prompt, not a higher limit |
| "Do not go on" with "the rule for worked examples misses" | The zip is damaged or old. Do step 1 again |
| "The old teacher code is loaded" | Choose **Runtime > Restart session**, then **Run all** |
| "The teacher does not answer in the right form" | Do not go on. The model or a library is broken. Look at the text that "Step 5" shows |
| A warning about `HF_TOKEN` | Ignore it. The model is public and needs no token |
| "Step 6" ends with fewer good facts than the goal | Download the file anyway. The goal has 20% to spare, so it can still be enough |
| The download did not start | Take the file from Google Drive, folder `documind-finetune` |
| You ran `prepare` again | Delete `colab_input_4.zip` in the Drive folder, then **Run all**. Never delete a `teacher_raw` file |

## Step 3: Check and build the dataset (your computer)

```
curl -L -o finetune/outputs/tokenizer.json https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct/resolve/989aa7980e4cf806f80c7fef2b1adb7bc71aa306/tokenizer.json
uv --directory backend run --with tokenizers==0.21.4 python ../finetune/make_dataset.py build
```

The first command is only needed once. In PowerShell, write `curl.exe` instead of `curl`.

`build` prints why drafts were refused, and how many examples each type has. If one type has too few, nothing
is written. Otherwise you get `train.jsonl`, `validation.jsonl`, `test.jsonl`, `manifest.json` and `review.md`.

`build` asks no model. It reads the saved replies again, so it gives the same files every time. Two of its
checks came from the first review, and they look at the place of a quote in its passage:

| Check | Refuses | Why |
|---|---|---|
| `quote: touches the end of the passage` | A quote with less than 40 letters behind it | The chunk may cut the sentence or the list there |
| `quote: a table row with its priority` | A quote that ends with Low, Medium or High | It is a row of a table, read as a sentence |

## Step 4: Read the review sheet

Open `finetune/outputs/review.md` and mark all 40 test examples and the 40 training examples. If more than two of
the 40 training examples are bad, do not repair them one by one. Then the prompt or a check must become better.

### Refuse a bad example

Never change a question or an answer by hand: the answers must stay the teacher's own. Write the bad one into
`finetune/excluded.json` with the reason, and run `build` again. A spare draft takes its place, and no Colab run
is needed.

```json
{
  "irs587-018#6": "The answer turns a list of things to know into a rule.",
  "irs587-023#4:unanswerable": "False NO_ANSWER: another shown passage answers the question."
}
```

- **The id of a fact** (the part before `:` in the id of an example) refuses every example that uses the fact.
  Use it when the question or the answer is wrong.
- **The id of one example** refuses only that example. Use it when the fact is fine, but not in this use: for
  NO_ANSWER, when one of the other four passages answers the question.
- An id that does not exist, or a line without a reason, stops `build`.
- `manifest.json` records the checksum of `excluded.json`, so the dataset and the list belong together.
- Read every new example that `build` then puts in. The spare drafts were not reviewed before.
- If `build` says "too few", a quota cannot be filled. Do not loosen a check for it.

The list now has 54 lines. 53 are refusals of the review. One line (`irs587-025#9:unanswerable`)
refuses a good example on purpose, so that its fact becomes the 20th `single` example of the test split.
Its reason says so.

## The dataset is frozen

Phase 7.1 is finished and the dataset was approved on 2026-12-18. Do not run `build` with a changed
`excluded.json`, `make_dataset.py` or `teacher.py`: training and all later numbers belong to exactly these files.

`dataset.sha256` holds the checksums of the three dataset files, the manifest, `jobs.json` and both files with
the teacher's replies. Check them before you train:

```
cd finetune/outputs
sha256sum -c ../dataset.sha256
```

Every line must end with `OK`. In PowerShell, compare `Get-FileHash train.jsonl` with the line in the file.
`outputs/` is not in Git, so keep a copy of the folder outside the repository.

## Phase 7.2: Train the small model

The model is Qwen2.5-1.5B-Instruct. Only small extra weights are trained (QLoRA), with Unsloth on a free T4
GPU of Google Colab. Every setting is in `training.py`, and the notebook only calls it.

| Setting | Value |
|---|---|
| LoRA | r 16, alpha 16, no dropout, all seven kinds of linear layers |
| Learning | rate 2e-4, 2 epochs, 1 example per step and 8 steps collected (effective batch 8), about 68 steps |
| Loss | Only the tokens of the answer. The prompt has about 2,700 tokens, the answer about 25 |
| Checkpoint | The epoch with the lower loss on the 30 validation examples |
| Answers for the comparison | Always the most likely word, at most 256 new tokens, the same for both models |

### Step 1: Pack the input file

```
uv --directory backend run python ../finetune/training.py pack
```

It stops if a dataset file is not the approved one. Otherwise it writes `finetune/outputs/train_input.zip`.

### Step 2: Run the notebook

1. Open <https://colab.research.google.com>, choose **File > Upload notebook** and take `train_colab.ipynb`.
2. **Runtime > Change runtime type > T4 GPU > Save**, then **Runtime > Run all**.
3. Allow Google Drive, and choose `train_input.zip` when step 3 asks for it.
4. The browser downloads `training_report.json` after step 8, and again after step 9 with the checksums of
   the model files. Put the newer one into `finetune/outputs/`.

What the notebook checks before it trains, and stops if it is wrong:

- The dataset files have the approved checksums.
- The tokenizer writes the same chat format and counts the same tokens as the one that built the dataset.
- The new weights start at zero, so "before training" is really the untrained model.
- In all 270 training texts and all 30 validation texts, only the answer and its end sign are learned.
  Five texts are printed, one of each type and the longest one, so you can see it yourself.

Then it asks the untrained model the 40 test questions, trains, chooses the checkpoint with the validation
split, and asks the trained model the same 40 texts with the same function. The test split has no part in
training or in the choice.

### If Colab stops

Connect again and click **Runtime > Run all**. Nothing is done twice:

- Everything of the run is in your Google Drive, in `documind-finetune/train-run-1`.
- Answers are saved one by one in `answers.jsonl` and are never asked again.
- A checkpoint is saved after each epoch. Training goes on after the newest complete one.
- A run only goes on with the same settings and the same dataset. If the notebook says that the folder holds
  another run, rename the folder in Drive.
- If only step 9 (the model files) failed, run that cell again. Steps 1 to 8 are not lost.

To start from zero, rename or delete `train-run-1` in Drive.

### Step 3: Read both answers side by side

```
uv --directory backend run python ../finetune/training.py report
```

It checks that the report belongs to the approved dataset and that its numbers are the numbers of its
answers. Then it writes two files:

- `finetune/outputs/comparison.md`: for each of the 40 test questions the teacher's answer, the answer before
  training and the answer after training, with the five passages. Tick a box only if the answer is true and
  the cited passage says it.
- `evals/results/<date>-finetune-test.json`: the numbers without the texts.

| Number | What it means |
|---|---|
| Right citations | The answer cites exactly the passages that the teacher's answer cites |
| False refusals | The model said `NO_ANSWER`, although the passages have the answer |
| Right refusals | The model said exactly `NO_ANSWER` for a question without an answer |
| Words shared with the teacher | A hint from 0 to 1. Low can still be right, and high can still be wrong |

**A right citation number does not prove a right answer.** The program sees only the form. The rule that was
fixed before the run is: more right citations than before training, and not fewer right refusals. More false
refusals are reported as a warning. If the facts are right, only the reading of `comparison.md` can say.

### Step 4: Upload (only after the approval)

The last cell of the notebook uploads nothing as long as it says `UPLOAD = False`. After the approval it
creates a **private** repository on Hugging Face and uploads the extra weights, the two GGUF files, the model
card and the numbers. The token comes from the Secrets of Colab and is never written into a cell.

1. On huggingface.co, create a token with **write** access (Settings > Access Tokens).
2. Open `train_colab.ipynb` in Colab again. No GPU is needed for this.
3. Click the key on the left (**Secrets**), add `HF_TOKEN` with the token as value, and allow the notebook
   to read it.
4. In the last cell, change `UPLOAD = False` to `UPLOAD = True`.
5. Run only step 3 and the last cell. Do not click "Run all".
6. Choose `finetune/MODEL_CARD.md` when the cell asks for a file.

The cell stops if the repository is public, if a GGUF file in Drive is not the file of the report, or if
the model card does not name the checksums of this run. At the end it prints the name of the repository.
Then delete the token on huggingface.co, or keep it only in the Secrets.

### The result of the first run

The model of the first run is a finished experiment, not a model for production. `MODEL_CARD.md` has all
numbers: citations and refusals got much better, and the facts of the answers got worse. `model.sha256`
holds the checksums of the two GGUF files and of the report. The numbers are in
`evals/results/2026-12-18-finetune-test.json`.

### The versions

The notebook installs Unsloth 2026.12.10 and Unsloth Zoo 2026.12.8 with transformers 4.57.6, trl 0.22.2 and
datasets 4.3.0, like the install cell of the official Unsloth notebooks. The other libraries are not fixed
there. Step 4 prints every version, and the report keeps them.

A second run on the same data will not give the same numbers to the last digit: a GPU does not add numbers
in the same order every time. The seed, the data and the settings are the same.

## Phase 7.3: Run the model on this computer

The app can ask the model through `llama-server` (llama.cpp), which speaks the API of OpenAI. OpenAI stays
the default. The local model can only be chosen if `LOCAL_MODEL_ENABLED=true`, and that switch stays `false`
until the model has passed the gate in `evals/compare_models.py`.

### Step 1: Put the GGUF files into `models/`

The folder `models/` in the repository root is not in Git.

| File | From | SHA-256 |
|---|---|---|
| `documind-qwen2.5-1.5b.Q8_0.gguf` | your Google Drive, `documind-finetune/train-run-1`, or your private Hugging Face repository | in `model.sha256` |
| `qwen2.5-1.5b-instruct-q8_0.gguf` | `Qwen/Qwen2.5-1.5B-Instruct-GGUF` on Hugging Face, revision `91cad51170dc346986eccefdc2dd33a9da36ead9` | `d7efb072e7724d25048a4fda0a3e10b04bdef5d06b1403a1c93bd9f1240a63c8` |

The second file is the untrained model, for the comparison. It is the official file of Qwen and has
1,894,532,128 bytes. Our own Q8_0 file is smaller (1,646,572,832 bytes), because Unsloth and Qwen do not
store every part of the model in the same way. Both are 8-bit files of the same base model.

Check the fine-tuned file before you use it:

```
cd models && sha256sum -c ../finetune/model.sha256
```

It must say OK for the Q8_0 file. The other two lines fail, because those files are not in this folder.

### Step 2: Start llama-server

```
LOCAL_MODEL_FILE=documind-qwen2.5-1.5b.Q8_0.gguf LOCAL_MODEL_NAME=documind-qwen2.5-1.5b-q8_0 docker compose --profile local up -d llama
curl http://127.0.0.1:8081/health
```

`/health` answers 503 with "Loading model" until the file is in memory. On Windows this needed nearly
5 minutes for the 1.9 GB file. Then it answers `{"status":"ok"}`. The port is 8081 and only open to this
machine. `make up` does not start this service, and `docker compose --profile local stop llama` stops it.

On 16 CPU cores without a GPU, an answer to a prompt of about 2,900 tokens needed 25 to 80 seconds.

### Step 3: Measure, then decide

`evals/README.md` explains the run with `--answer-model local` and the gate. Only if every line of the gate
passes, set `LOCAL_MODEL_ENABLED=true` in `.env` and start the API again.

## Sources

The documents are works of the United States government and are not protected by copyright there. The full credits are
in `sources.json`. OSHA, NIST, DOE and the IRS did not check or approve this dataset.
