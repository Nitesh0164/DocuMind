# Data lifecycle: what must be cleaned up when something is deleted

**Status (Phase 10.0a): the clean-up after a deleted document is built and tested. The route
that deletes a document comes in 10.0b, so nobody can delete one yet.** Users cannot be
deleted yet.

One document is stored in three places. PostgreSQL can only clean up the first.

| Place | What it holds | Deleted by PostgreSQL? |
|---|---|---|
| PostgreSQL | `documents`, `chunks`, `media_texts` (descriptions of images and videos, and what is said in videos), chats, messages | Yes, through `ON DELETE CASCADE` |
| ChromaDB | Chunk texts and their vectors | **No** |
| File storage (disk, later S3) | The uploaded file, and a thumbnail for images | **No** |

## Why it matters

- **Privacy:** after a user is deleted, their text and files would still exist.
- **Lost for good:** the database row holds the only `storage_key`. Once the row is gone,
  nothing says which file to delete.
- **Wrong answers:** leftover vectors can be found by a search and cited, although the
  document no longer exists.

## Two different moments

Deleting a document has two parts, and they do not happen at the same time.

| | Removed from the app | Physically removed |
|---|---|---|
| What | The `documents` row, its `chunks` and `media_texts` (also saved summaries) | The vectors in ChromaDB, the file and the thumbnail in the storage |
| When | At once, in the transaction of the request | Afterwards, by a worker. Normally within seconds, and confirmed about a minute later |
| Effect | No list, search, chat, summary, preview or download can reach the document any more. Its place in the limit of 50 is free | The bytes are gone from the disk and from ChromaDB |
| If it fails | The request fails, and nothing has changed | The app is not affected. The clean-up is tried again, and a failure stays visible |

Between the two moments the vectors and the file still exist, but nothing in the app can
reach them: search only accepts vectors that PostgreSQL confirms, and every file is found
through its row. If the worker is busy, or ChromaDB is down, that time can be minutes or
longer. So "deleted" in the app does not yet mean "erased from every disk".

## Rules

1. **Never delete a user or document with SQL or a repository alone.** One service must
   do it, for both the user's own request and the admin page.
2. **Delete the row and write a `document_deletions` row in the same transaction.** That
   row holds the owner, the document ID and the storage key, which only the document row
   had. It stays until the clean-up is done. (Until 10.0 this rule said "delete the row
   last". A mark on the row would need a filter in every query, and one forgotten filter
   shows a deleted document.)
3. **Run the clean-up as an arq job.** It can be slow and must survive a restart. The row
   in PostgreSQL is the memory, Redis is only the messenger: a worker looks for rows that
   are due every minute.
4. **Make every step repeatable.** "Already gone" counts as success.
5. **Name only the deleted document.** The clean-up filters ChromaDB by `owner_id` and
   `doc_id`, and deletes the file under a key that holds the document ID. The database
   refuses any other key. The same file, uploaded again, is a new document with a new ID.
6. **No file and no vector may appear after the clean-up.** Three things make sure:
   - The worker that processes a document holds the lock of that document
     (`document_lock.py`). The clean-up needs the same lock. If it gets it, no processing
     is running. This is known from PostgreSQL, not guessed from a clock or an expired claim.
   - Right before every write to the storage or to ChromaDB, the processing asks if the
     row still exists and if it still has the lock. No row, no write.
   - The clean-up looks twice. After removing everything it comes back a minute later,
     which is longer than any single write can take. Only if it finds nothing then, under
     the lock, the `document_deletions` row is removed.
7. **Never retry forever, never give up in silence.** After 10 attempts without progress
   (1, 2, 4... minutes apart, at most an hour) the row becomes `failed` and stays, with a
   short reason, and an error line `document_cleanup_gave_up` is logged.

## Deleting a document

1. In one transaction (10.0b): check that the user owns it, write the `document_deletions`
   row, delete the `documents` row. `chunks` and `media_texts` follow by themselves.
2. Queue the clean-up job. If that fails, the worker finds the row within a minute.
3. First visit of the worker, under the lock of the document: delete the vectors where
   `doc_id` and `owner_id` match, the file at `storage_key` and the thumbnail at
   `thumbnail_key(storage_key)`. Check that all three are gone.
4. Second visit, a minute later, under the lock: look again. Something there: remove it
   and come back. Nothing there: delete the `document_deletions` row.

### If a clean-up has failed

```sql
SELECT document_id, owner_id, attempts, last_error, updated_at
FROM document_deletions WHERE status = 'failed';
```

`last_error` says why: `vectors_unavailable`, `storage_unavailable`, `document_busy` (a
worker held the lock all the time), `not_empty`, `found_again`, `too_slow`, `unexpected`
or `worker_crashed`. After the cause is repaired, give the rows their attempts back. The
worker starts on them within a minute:

```sql
UPDATE document_deletions
SET status = 'pending', attempts = 0, last_error = NULL, next_attempt_at = now()
WHERE status = 'failed';
```

Known limits: a worker that is killed in the middle of writing a file can leave a part
file with a random name, which no clean-up knows. Vectors are only looked for in the
collection of the current embedding model.

## Deleting a user

1. Set `is_active` to false, so nobody can log in or upload.
2. Run the steps above for each of their documents.
3. Delete their cached answers in Redis (from Phase 9.1).
4. Delete the `users` row last. Chats and messages follow by themselves.

**Kept on purpose:** `usage_logs` rows stay, with `user_id` set to NULL, so that cost
totals remain correct.

**Good to know:** deleting only a *document* keeps the citations in old answers
(`messages.sources`): file name, page or time, and IDs, but no text of the passage. The answer itself
can still repeat what the document said. They go when the chat or the user
is deleted.

## Safety net

A regular job should compare the three places and report, then remove, vectors and files
that have no row in `documents`. It should ignore very new ones, because an upload may
still be running.

## What each phase has to add

| Phase | Work |
|---|---|
| 3.1 | Done: `delete` in the storage interface |
| 3.2 | Done: `doc_id` and `owner_id` on every vector. The ingestion job stops if its document is gone, and it removes the vectors of its own earlier attempts |
| 3.3 | Done: search accepts only vectors whose ID is in `chunks` and whose document is `ready`. This also excludes unfinished and replaced attempts. A deleted document has no row, so `list_ready_indexes` and `find_ready` leave it out by themselves |
| 6.1 | Done: the thumbnail has a key that follows from `storage_key`, so no extra column is needed to find it. The same text of an image is in two places, `media_texts` and ChromaDB |
| 6.2 | Done: the pictures and the sound of a video are never saved as files, so there is nothing new to delete. Their texts are in `media_texts`, `chunks` and ChromaDB |
| 9.1 | Remove cached answers of deleted users and documents |
| 9.2 | User deletion, and the safety-net job |
| 10.0a | Done: the `document_deletions` table, the lock of a document, and the clean-up job with its retries |
| 10.0a | Done: the clean-up deletes the vectors of all attempts, because it filters by `doc_id` and `owner_id`, not by the IDs in `chunks` |
| 10.0b | The delete route and its service: the two rows in one transaction, and the rate limit |

**In PLAN.md:** deleting documents is item 10.0. Deleting users is in no phase yet. It
has to be settled before the app has real users.

## Tests these phases need

Written in 10.0a (`tests/integration/test_document_cleanup.py`, `test_document_lock.py`):

- After a clean-up, ChromaDB and the storage are empty for that document.
- If ChromaDB or the storage fails, the `document_deletions` row remains and a later
  attempt succeeds. After 10 failures the row is `failed` and an error is logged.
- A clean-up leaves another user's copy of the same file alone, and also the same file
  that its owner has uploaded again.
- Deleting during ingestion leaves nothing behind: the clean-up waits for the lock, and
  the ingestion writes nothing once the row is gone.
- A worker that is killed, or stopped, in the middle of a clean-up loses nothing.

Still to write in 10.0b: the route (owner check, rate limit), and that lists, search,
chat, summaries, previews and downloads cannot reach a deleted document.
