# Author search concurrency

By default one AuthorSearch runs at a time. Set CHAPTARR_AUTHOR_SEARCH_LIMIT
to 2 to overlap different authors on an instance with fast database storage.
The value is read at application startup. Invalid values use 1, and the upper
bound is 4. The command pool also caps this at CHAPTARR_COMMAND_THREADS minus
one, with a minimum of one. The default pool has three workers.

Same-author searches, other library searches and disk work remain mutually
exclusive with an active author search. Higher-priority pending disk work
can drain active searches before a new author starts. Indexer limits and
download eligibility still apply. The limit is per instance.

Compare completed searches per hour, indexer backoff, database latency and
imports before increasing the limit. Restore 1 if contention increases.
