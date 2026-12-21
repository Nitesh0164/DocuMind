# Data lifecycle: what must be cleaned up when something is deleted

**Status (Phase 10.0): users can delete their own documents.** The row is deleted in the
request, and a worker removes the file and the vectors afterwards. Users cannot be deleted
yet: see "Before the public deployment" at the end.

One document is stored in three places. PostgreSQL can only clean up the first.

| Place | What it holds | Deleted by PostgreSQL? |
|---|---|---|
| PostgreSQL | `documents`, `chunks`, `media_texts` (descriptions of images and videos, and what is said in videos), chats, messages | Yes, through `ON DELETE CASCADE` |
| ChromaDB | Chunk texts and their vectors | **No** |
| File storage (disk, later S3) | The uploaded file, and a thumbnail for images | **No** |

## Why it matters

- **Privacy:** after a document is deleted, its text and file would still exist.
- **Lost for good:** the database row holds the only `storage_key`. Once the row is gone,
  nothing says which file to delete.
- **Wrong answers:** leftover vectors can be found by a search and cited, although the
  document no longer exists.

## Two different moments

Deleting a document has two parts, and they do not happen at the same time.

| | Removed from the app | Physically removed |
|---|---|---|
| What | The `documents` row, its `chunks` and `media_texts` (also saved summaries) | The vectors in ChromaDB, the file and the thumbnail in the storage |
| When | At once, in the transaction of the request `DELETE /api/v1/documents/{id}` | Afterwards, by a worker. Normally within seconds, checked again about a minute later, and then again and again |
| Effect | No list, search, chat, summary, preview or download can reach the document any more. Its place in the limit of 50 is free | The bytes are gone from the disk and from ChromaDB |
| If it fails | The request fails, and nothing has changed | The app is not affected. The clean-up is tried again, and a failure stays visible on the admin page |

Between the two moments the vectors and the file still exist, but nothing in the app can
reach them: search only accepts vectors that PostgreSQL confirms, and every file is found
through its row. If the worker is busy, or ChromaDB is down, that time can be minutes or
longer. So **"deleted" in the app does not yet mean "erased from every disk"**, and the
text in the confirmation dialog only promises the first.

What a deletion does **not** remove, on purpose:

- **Old answers.** The text of an answer and its citations (`messages.sources`: file name,
  page or time, and IDs, but no text of the passage) stay as they were written. The answer
  can still repeat what the document said. The chat history answer names the cited
  documents that are gone (`deleted_documents`), and the Sources panel shows "This document
  was deleted." Nothing of the document can be opened from there.
- **An answer that is being written at that moment.** Its passages were read before the
  deletion. It is finished and saved, like an old answer.
- **`usage_logs`.** Costs stay, so that totals remain correct.
- **Backups of the database and of the volumes.** Whoever runs the app decides how long
  those are kept.

## Rules

1. **Never delete a user or document with SQL or a repository alone.** One service must
   do it (`DocumentService.delete`), for both the user's own request and any later admin
   action.
2. **Delete the row and write a `document_deletions` row in the same transaction.** That
   row holds the owner, the document ID and the storage key, which only the document row
   had. (Until 10.0 this rule said "delete the row last". A mark on the row would need a
   filter in every query, and one forgotten filter shows a deleted document.)
3. **Run the clean-up as an arq job.** It can be slow and must survive a restart. The row
   in PostgreSQL is the memory, Redis is only the messenger: a worker looks for rows that
   are due every minute.
4. **Make every step repeatable.** "Already gone" counts as success.
5. **Name only the deleted document.** The clean-up filters ChromaDB by `owner_id` and
   `doc_id`, and deletes the file under a key that holds the document ID. The database
   refuses any other key. The same file, uploaded again, is a new document with a new ID.
   If a `documents` row exists for the ID of a clean-up, the clean-up touches nothing and
   logs `document_cleanup_refused`.
6. **Never trust a waiting time.** See the next section.
7. **Never retry forever, never give up in silence.** After 10 attempts without progress
   (1, 2, 4... minutes apart, at most an hour) the row becomes `failed` and stays, with a
   short reason, and an error line `document_cleanup_gave_up` is logged.
8. **The `document_deletions` row is never removed.** It holds two IDs and a key made of
   them, and nothing that the user wrote.

## How a late write is stopped, and found

A worker that processes a document writes to the storage (a thumbnail) and to ChromaDB
(vectors). The danger: it writes after the clean-up has run, and the file or the vectors
stay forever. No fixed delay can rule that out. A request that ChromaDB has received, or a
file copy in a thread, can finish after the process that started it has lost its lock or
has died. So four layers work together, and only the last one is a guarantee:

| Layer | What it does | What it cannot do |
|---|---|---|
| The lock of the document (`document_lock.py`, a PostgreSQL advisory lock) | Processing holds it for the whole attempt. The clean-up needs the same lock, so it never runs next to a living processing | The lock belongs to a database connection. If that connection breaks, the lock is gone while the worker still runs |
| The question before every write | "Does the row still exist, and do I still hold the lock?" No: nothing is written, and nothing is bought from OpenAI | The answer can be out of date a millisecond later |
| The question after every write | "Does the row still exist?" No: the worker removes what it has just written itself (`ingestion_write_undone`). It asks also after an error, a timeout and a stop | A worker that is killed at that moment asks nothing |
| The looks that never end | The clean-up comes back after 1 minute, then 5 minutes, 1 hour, 1 day, and from then on every 7 days, for ever. Whatever it finds for a deleted ID, it removes (`document_cleanup_found_again`) | Nothing: it only names deleted IDs, so it cannot hurt a living document, and it has no last time |

The status of a `document_deletions` row says how far it is:

| Status | Meaning | Next |
|---|---|---|
| `pending` | Not removed yet. Also: a file that an upload has announced (see below) | Remove the vectors, the file and the thumbnail, and check |
| `confirming` | Removed, and not looked at again yet. Also after something was found at a later look | Look again after a minute |
| `verified` | A later look found nothing. `checks` counts these looks | Look again: after 5 min, 1 h, 1 day, then weekly |
| `failed` | Given up after 10 attempts without progress | A person. See "If a clean-up has failed" |

## Files of uploads that never finished

An upload saves the file first and the `documents` row afterwards, because the file can
take minutes and a database transaction must not stay open that long. A server that loses
power in between would leave a file that no row knows.

So an upload **announces** its file: before it saves anything, it writes a
`document_deletions` row for the new document ID that is due in 15 minutes
(`UPLOAD_GRACE`). The transaction that saves the `documents` row removes this row again.
There is no moment at which a file exists and neither row does.

- Upload finishes: the announcement is taken back. Nothing is left.
- Upload dies: the announcement becomes due, and the worker removes the file and the parts
  of it.
- Upload is slower than 15 minutes (the server allows 5): the worker has started, so the
  announcement cannot be taken back. The upload answers 503 `upload_too_slow`, no document
  is saved, and the user can try again. Taking back and starting are decided by one row
  lock in PostgreSQL, so exactly one of them wins.

**Part files.** The local storage writes a file as `<name>.<random>.part` and renames it
when it is complete. `Storage.delete(key)` also removes the parts of that key, and
`Storage.anything_left(key)` counts them. So a copy that was interrupted is cleaned up with
its document.

## Embedding models

Each embedding model has its own collection in ChromaDB (`chunks-<model>`), because vectors
of different models cannot be compared. After a change of `EMBEDDING_MODEL`, a document
that is deleted may still have vectors in the old collection. The worker's clean-up
therefore looks in **every** collection whose name starts with `chunks-`, always filtered
by `owner_id` and `doc_id`.

## Deleting a document, step by step

1. `DELETE /api/v1/documents/{id}`: login, then the rate limit `document_delete` (30 per
   minute per user; 503 if Redis does not answer, because a change must not run uncounted).
2. One transaction: lock the row of this owner and this ID (`SELECT ... FOR UPDATE`),
   write the `document_deletions` row, delete the `documents` row. `chunks` and
   `media_texts` follow by themselves. A document of somebody else and a document that
   does not exist give the same 404 `document_not_found`.
3. Queue the clean-up job. If that fails, the worker finds the row within a minute.
4. First visit of the worker, under the lock of the document: delete the vectors where
   `doc_id` and `owner_id` match, the file at `storage_key` and the thumbnail at
   `thumbnail_key(storage_key)`, each with its parts. Check that all are gone.
5. Every later visit, under the lock: look again, as described above.

Any status can be deleted: `queued`, `processing`, `failed` and `ready`. A worker that is
processing the document notices at its next write and stops.

## The admin page

`GET /api/v1/admin/cleanups` (admins only, read only) gives the number of rows in each
status and the rows that are not `verified`, the failed ones first. It shows document ID,
owner ID, status, attempts, the code of the last problem and times. It never shows the
storage key or a file name. A running upload counts as one `pending` row until it is saved.

### If a clean-up has failed

```sql
SELECT document_id, owner_id, attempts, last_error, updated_at
FROM document_deletions WHERE status = 'failed';
```

`last_error` says why: `vectors_unavailable`, `storage_unavailable`, `document_busy` (a
worker held the lock all the time), `not_empty`, `found_again`, `document_exists`,
`too_slow`, `unexpected` or `worker_crashed`. After the cause is repaired, give the rows
their attempts back. The worker starts on them within a minute:

```sql
UPDATE document_deletions
SET status = 'pending', attempts = 0, last_error = NULL, next_attempt_at = now()
WHERE status = 'failed';
```

Never delete rows of this table by hand: a row is the only thing that still knows where
the file of a deleted document was.

## Deleting a user (not built)

1. Set `is_active` to false, so nobody can log in or upload.
2. Run `DocumentService.delete` for each of their documents.
3. Delete their cached answers in Redis.
4. Delete the `users` row last. Chats and messages follow by themselves.

**Kept on purpose:** `usage_logs` rows stay, with `user_id` set to NULL, so that cost
totals remain correct.

## Before the public deployment

These are the cases that 10.0 does not solve. Each one must be decided, or accepted in
writing, before the app has real users. What Phase 10.1 has changed for each case, and the
blockers that were added since, are in the table at the end of
[deployment.md](deployment.md).

| # | Open case | Why it is open | What to do |
|---|---|---|---|
| 1 | **Users cannot be deleted** | No route and no service. A person who asks for their account to be erased cannot be served by the app | Build it (steps above), or do it by hand with these steps and write that down |
| 2 | **One ChromaDB and one storage must belong to one database** | The clean-up and the search trust the `documents` table of *their* database. Two databases on one ChromaDB (as the tests and the dev stack share one server, with different collection names) are safe only while the collection names differ. The clean-up of all `chunks-` collections assumes that all of them belong to this database | In production: one ChromaDB, one volume, one database. Never point a second environment at them |
| 3 | **No sweep for things that no row knows** | Everything that is written since 10.0 is known to a `documents` row or a `document_deletions` row. Files or vectors from before, or from a restored backup, are not. A job that deletes "everything without a row" was not built: with case 2 it could delete the data of another environment | Before the first real users, start from empty volumes, or compare the three places once by hand |
| 4 | **Restoring a database backup brings deleted documents back as rows without files** | The backup holds the `documents` row, the storage no longer holds the file. The other direction: restoring old volumes brings files back that the newer database has deleted, and the weekly look removes them again | Back up and restore the database, ChromaDB and the files together, from the same moment |
| 5 | **A part file of a living document** | If a worker dies while it copies a thumbnail, or an upload dies while it restores a lost file, a `.part` stays next to a document that still exists. It is removed when that document is deleted, not before | Accepted: the bytes belong to a document the user still has. Size: at most one file |
| 6 | **Rows of `document_deletions` grow for ever** | They are never removed (rule 8), and each is looked at once a week | Fine up to about a million deleted documents (100 looks per minute). Beyond that, look less often |
| 7 | **`failed` needs a person** | No automatic alarm exists. The admin page shows it, and the log has `document_cleanup_gave_up` | Add an alert on that log line when the app is deployed (Phase 10.3) |
| 8 | **The answer cache is not emptied** | It does not need to be for correctness: the key of a cached answer contains the IDs of the ready documents, so it never fits after a deletion. The old entry stays in Redis until its hour is over | Accepted. It is found only by its own user with the same set of documents, which no longer exists |

## What each phase has added

| Phase | Work |
|---|---|
| 3.1 | `delete` in the storage interface |
| 3.2 | `doc_id` and `owner_id` on every vector. The ingestion job stops if its document is gone, and it removes the vectors of its own earlier attempts |
| 3.3 | Search accepts only vectors whose ID is in `chunks` and whose document is `ready`. A deleted document has no row, so `list_ready_indexes` and `find_ready` leave it out by themselves |
| 6.1 | The thumbnail has a key that follows from `storage_key`, so no extra column is needed to find it |
| 6.2 | The pictures and the sound of a video are never saved as files, so there is nothing new to delete |
| 9.1 | The key of a cached answer contains the ready documents (see case 8) |
| 10.0a | The `document_deletions` table, the lock of a document, and the clean-up job with its retries |
| 10.0b | The delete route with its rate limit, rows that are never removed and looked at again, the question after every write, upload announcements, part files, all `chunks-` collections, the admin view, the check before a summary |
| 10.0c | The delete button with its confirmation, "This document was deleted." on old sources, the clean-up part of the admin page |

## Tests

- `tests/integration/test_document_cleanup.py`, `test_document_lock.py`: the clean-up
  itself. Empty afterwards, retries, give up after 10, another user's copy and a new upload
  of the same file stay, deletion during processing, a killed or stopped worker, late
  vectors and thumbnails are undone by their writer, a late arrival is found at a later
  look, part files, other collections, a document with a row is never touched.
- `tests/integration/test_document_delete.py`: the route. Owner check, login, every
  status, the limit, lists, search, summaries and the cache key after a deletion, old
  answers stay, ten deletions at once, deletion during processing and during a repair
  upload, uploads that die or are overtaken.
- `tests/integration/test_chat_history.py`: `deleted_documents`.
- `tests/integration/test_admin.py`, `tests/test_admin_routes.py`: the admin view shows no
  storage key.
- `tests/test_rate_limit_routes.py`: the limit, and 503 without Redis.
- Frontend: `documents.test.tsx` (dialog, cancel, errors, one request), `history.test.tsx`
  (deleted sources), `admin.test.tsx` (clean-ups).

## The closed demo server (Phase 10.3)

For the demo server of [demo-server.md](demo-server.md) the owner has **deferred case 1
and accepted it in writing** (2026-12-20). The reasons that make this safe enough there,
and only there:

- Nobody can register. The owner makes every account by hand.
- The demo account is shared and holds only the made-up samples of `sample_data/`. It
  cannot upload, so no visitor can put personal data into a document.
- What a visitor types into the chat is kept apart from other visitors and removed by
  the server 7 days and 15 minutes after its last use.
- The owner can close an account at once (`app.manage set-active`), and removing the
  machine removes everything.

Before the app is open to the public, case 1 must be built.

### Update of 2026-12-21: the server runs open

The server at Azure does **not** run as the closed demo above. Registration is switched
on, and visitors upload their own files. So the first three reasons of the list do not
hold for it, and **case 1 is open again**: a visitor who wants their account erased cannot
do it in the app.

Until it is built, the owner does it by hand, in this order:

1. Close the account: `python -m app.manage set-active --email ... --active no`.
2. Remove its data with the steps of [Deleting a user](#deleting-a-user-not-built).

Nobody has done this on the server yet, and no tool does the steps 2 to 4 of that list.
The other way out is to switch registration off again.
