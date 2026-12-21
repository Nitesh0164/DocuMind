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
the default. Two switches in `.env` decide who can choose the local model, and both are `false`:

| Switch | Who can choose the local model | When to switch it on |
|---|---|---|
| `LOCAL_MODEL_ENABLED` | Every user | Only after the model has passed the gate in `evals/compare_models.py`. It has not |
| `LOCAL_MODEL_EXPERIMENTAL` | Only users with the role `admin`, and the model is marked "experimental" | On your own computer, to try the model |

With both switches off, nothing connects to llama-server and nobody sees a model selector.

### Step 1: Put the GGUF files into `models/`

The folder `models/` in the repository root is not in Git.

| File | From | SHA-256 |
|---|---|---|
| `documind-qwen2.5-1.5b.Q4_K_M.gguf` (0.99 GB) | your Google Drive, `documind-finetune/train-run-1`, or your private Hugging Face repository | in `model.sha256` |
| `documind-qwen2.5-1.5b.Q8_0.gguf` (1.65 GB) | the same places | in `model.sha256` |
| `qwen2.5-1.5b-instruct-q8_0.gguf` | `Qwen/Qwen2.5-1.5B-Instruct-GGUF` on Hugging Face, revision `91cad51170dc346986eccefdc2dd33a9da36ead9` | `d7efb072e7724d25048a4fda0a3e10b04bdef5d06b1403a1c93bd9f1240a63c8` |

Q4_K_M and Q8_0 are the same fine-tuned model in two sizes. Q4_K_M stores most weights in about 4 bits. It
is smaller and less exact, and it is the one to try on a laptop with little free memory. Q8_0 is the file
that the eval run of 2026-12-18 used. **The Q4_K_M file was never loaded or measured**, on no machine: on
2026-12-18 it was only in Google Drive.

The third file is the untrained model, for the comparison. It is the official file of Qwen and has
1,894,532,128 bytes. Our own Q8_0 file is smaller (1,646,572,832 bytes), because Unsloth and Qwen do not
store every part of the model in the same way. Both are 8-bit files of the same base model.

Check the fine-tuned files before you use them:

```
cd models && sha256sum -c ../finetune/model.sha256
```

It must say OK for each GGUF file that is in the folder. The line of `training_report.json` fails here,
because that file is in `finetune/outputs/`.

### Step 2: Start and stop llama-server (Q4_K_M)

**Before you start it, check the memory.** llama-server reads the whole file into memory and adds the
memory for 8,192 tokens of context. For the Q4_K_M file that is about 1.5 GB. This number is an estimate
from the file size and was not measured. Start it only if Windows has at least 4 GB of free memory, so that
Docker, the browser and Windows itself keep enough.

```
# PowerShell: free memory of Windows in GB, and what the containers use
(Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB
docker stats --no-stream
```

If it is less, close programs first (the browser and the editor use the most), or do not start it.

Set these three values in `.env` (the first two are already there, with the Q8_0 names). Docker Compose
reads them for llama-server and for the API, so both use the same name:

```
LOCAL_MODEL_FILE=documind-qwen2.5-1.5b.Q4_K_M.gguf
LOCAL_MODEL_NAME=documind-qwen2.5-1.5b-q4_k_m
LOCAL_MODEL_EXPERIMENTAL=true
```

Start, from the repository root:

```
docker compose --profile local up -d llama
docker compose --profile local ps llama
curl.exe http://127.0.0.1:8081/health
docker compose up -d api
```

- `/health` answers 503 with "Loading model" until the file is in memory, and then `{"status":"ok"}`. The
  Q8_0 file of 1.9 GB needed nearly 5 minutes on Windows. The Q4_K_M file was not timed.
- `docker compose up -d api` creates the API container again with the new values of `.env`. Without it, the
  API still has the old switch.
- In PowerShell, write `curl.exe`: plain `curl` is another program there.
- The port is 8081 and only open to this machine. `make up` does not start this service.

Stop, and switch the experiment off again:

```
docker compose --profile local stop llama
```

Then set `LOCAL_MODEL_EXPERIMENTAL=false` in `.env` and run `docker compose up -d api`. `stop` gives the
memory back and keeps the container. `docker compose --profile local rm -f llama` also removes it. The
model file stays in `models/`.

If the laptop gets slow while the model runs, stop llama-server first. An answer that needs more than 120
seconds ends with the error "llm_unavailable", and no other model answers in its place.

### The version of llama-server

`docker-compose.yml` names the image of llama-server by its checksum. The tag `server` is a nightly build:
it has no version number and changes every day. Dependabot is told to leave this image alone
(`.github/dependabot.yml`), because CI never starts llama-server, so a green check would say nothing about
a new build.

Update it by hand, and only when the local model is evaluated again:

1. Read the checksum of the newest build, without downloading it:
   `docker buildx imagetools inspect ghcr.io/ggml-org/llama.cpp:server`
2. Put that checksum into the `image:` line of the service `llama` in `docker-compose.yml`.
3. Start llama-server (Step 2) and run the comparison of Step 4 again. A new build can read the chat
   template or the settings differently, so the old numbers do not count for it.
4. Commit the new checksum together with the new results.

### Step 3: Try the model as a developer

`LOCAL_MODEL_EXPERIMENTAL=true` offers the model only to users with the role `admin`. The app has no page
for roles yet (that is Phase 9.2), so give your own account the role in the database:

```
docker compose exec postgres psql -U documind -d documind -c "UPDATE users SET role = 'admin' WHERE email = 'you@example.com';"
```

Then load the app again. Below the question field there is now a selector "Model". It shows OpenAI first
and selected, and the local model with "(experimental)". If you choose it, a red line says that the model
has not passed the quality check. Each answer names the model that wrote it.

What the switch does not change:

- Other users see no selector. If they send `"model": "local"` to the API themselves, they get the error
  409 `model_not_available`, the same as with the switch off. The server decides this, not the browser.
- OpenAI stays the default for admins too. The local model answers only a question for which it was chosen.
- The gate and `LOCAL_MODEL_ENABLED` stay as they are.

To take the role away again: the same command with `role = 'user'`.

On 16 CPU cores without a GPU, the Q8_0 file needed 20 to 124 seconds for one answer in the eval run of
2026-12-18. Speed and quality of the Q4_K_M file are not measured.

### Step 4: Measure, then decide

`evals/README.md` explains the run with `--answer-model local`, the gate, and the result of 2026-12-18:
the run stopped after 8 of 20 questions, and the gate is not passed. Only if every line of the gate passes
in a complete run, set `LOCAL_MODEL_ENABLED=true` in `.env` and start the API again.

## Sources

The documents are works of the United States government and are not protected by copyright there. The full credits are
in `sources.json`. OSHA, NIST, DOE and the IRS did not check or approve this dataset.
