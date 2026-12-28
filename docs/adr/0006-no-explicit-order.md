# 0006 Paging without an explicit $order

**Context.** `$order=:id` makes offset paging deterministic but forces Socrata to sort the whole
window; on 348k rows that pushed a page request past the client timeout.

**Decision.** `landing.order_by` is empty by default. The landing records a sha256 per page and
I8 checks that the pages add up to the landed row count, so an unstable page shows up as a count
mismatch or as duplicate keys in the typed layer.

**Alternatives rejected.** Keyset paging on `unique_key` (correct and fast, but it needs a
different query shape and a cursor, which is more machinery than this pack needs).

**Consequences.** If a future window shows duplicates, set `order_by: ":id"` in config and pay
the sort. The measurement that would tell you is already on the Run sheet.
