# Data lifecycle: what must be cleaned up when something is deleted

**Status: a requirement for later phases. Nobody can delete a document or user yet.** Two
small parts exist: the `delete` method of the storage, used when an upload fails (Phase 3.1),
and the owner and document ID on every vector (Phase 3.2).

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

## Rules

1. **Never delete a user or document with SQL or a repository alone.** One service must
   do it, for both the user's own request and the admin page.
2. **Delete the PostgreSQL row last.** Clean ChromaDB first, then files, then the row. If
   a step fails, the row is still there and the job can try again.
3. **Run it as an arq job.** It can be slow and must survive a restart.
4. **Make every step repeatable.** "Already gone" counts as success.
5. **Hide the document at once.** Mark it as being deleted, and leave it out of lists,
   search and chat while the job runs.
6. **Filter by `owner_id` as well as `doc_id`** in ChromaDB, like every other query.
7. **Watch out for a running ingestion job.** It could write new vectors after the
   clean-up. It must check that the document still exists and is not being deleted, or be
   stopped first.

## Deleting a document

1. Check that the user owns it, mark it as being deleted, start the job.
2. ChromaDB: delete the vectors where `doc_id` and `owner_id` match.
3. Storage: delete the file at `storage_key` and everything derived from it: the thumbnail of an
   image is at `thumbnail_key(storage_key)`.
4. PostgreSQL: delete the row. `chunks` and `media_texts` follow by themselves.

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
| Not decided | A way to mark a document as being deleted, and the delete routes. Postponed on 2026-12-16. Needs a migration: a new column, or a new `status` value, because the database allows only the current four |
| 3.2 | Done: `doc_id` and `owner_id` on every vector. The ingestion job stops if its document is gone, and it removes the vectors of its own earlier attempts |
| Not decided | The document clean-up job. Not built in 3.2, as decided on 2026-12-16. It must also delete vectors of unfinished attempts, so it has to filter by `doc_id` and `owner_id`, not by the IDs in `chunks` |
| 3.3 | Done: search accepts only vectors whose ID is in `chunks` and whose document is `ready`. This also excludes unfinished and replaced attempts. Once documents can be marked as being deleted, `list_ready_indexes` and `find_ready` must leave them out |
| 6.1 | Done: the thumbnail has a key that follows from `storage_key`, so no extra column is needed to find it. The same text of an image is in two places, `media_texts` and ChromaDB |
| 6.2 | Done: the pictures and the sound of a video are never saved as files, so there is nothing new to delete. Their texts are in `media_texts`, `chunks` and ChromaDB |
| 9.1 | Remove cached answers of deleted users and documents |
| 9.2 | User deletion, and the safety-net job |

**Not in PLAN.md yet:** no phase lists deleting documents or users. It was
decided on 2026-12-16 to leave the plan as it is for now. It has to be settled before the
app has real users.

## Tests these phases need

- After a deletion, all three places are empty for that document.
- If ChromaDB or the storage fails, the row remains and a second attempt succeeds.
- Deleting one user's document leaves another user's copy of the same file alone.
- Deleting during ingestion leaves nothing behind.
