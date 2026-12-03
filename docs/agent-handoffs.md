# Durable task handoffs

This opt-in protocol records task cards beside workflows in the existing SQLite
Store. It does not dispatch agents or change workflow execution or evidence.
External workers claim a card, append progress receipts, and submit a structured
handoff. A designated reviewer explicitly accepts or rejects that submission.
Acceptance records a review decision, not independent verification of artifacts.

Implementation plan: add transactional cards and append-only receipts to Store;
fence mutations with an opaque claim token and increasing generation; require
explicit reviewer recovery to revoke abandoned claims; expose JSON CLI operations;
test concurrency, invalid transitions, restart and a two-worker synthetic example.
No lease or implicit timeout: recovery must be deliberate and records a reason.
Local identifiers are audit labels, not authentication. Protect database access.

## CLI and library

Use an explicit database outside the checkout. `card create ID --input card.json`
accepts exactly `title` (nonempty text), `criteria` (nonempty text array), and
`reviewer` (identifier). IDs are unique; duplicate creation is rejected.

```sh
quant-task --database /external/cards.sqlite card create synthetic-check --input card.json
quant-task --database /external/cards.sqlite card claim synthetic-check --actor worker-a
quant-task --database /external/cards.sqlite card progress synthetic-check --actor worker-a --token CLAIM_TOKEN --input progress.json
quant-task --database /external/cards.sqlite card submit synthetic-check --actor worker-a --token CLAIM_TOKEN --input handoff.json
quant-task --database /external/cards.sqlite card show synthetic-check
quant-task --database /external/cards.sqlite card accept synthetic-check --actor reviewer --generation 1 --reason 'Checked criteria'
```

Claim returns a secret token exactly once; ordinary card views and receipts omit
it. Protect CLI output and process arguments on shared hosts. Progress JSON contains
exactly `summary`. Handoff JSON contains exactly `summary`, `artifacts`, `checks`;
the latter two are nonempty arrays of nonempty text. Artifact references and checks
are declarations; this protocol does not read files or execute verification.
All text is bounded at 8192 characters and lists at 100 entries.

`reject` on a submitted card records a reason and reopens it. `recover` on a claimed
card records a reason, revokes the old token and reopens it. Only the designated
reviewer can perform these actions or accept; that reviewer cannot claim the card.
Submission revokes its token and freezes worker writes. Accepted cards are terminal.
A new claim increases the generation; old workers cannot write after recovery.
Review/recovery requires the exact positive integer generation observed in the
card or claim (`expected_generation` in the library, `--generation` in the CLI).
The transaction rejects delayed review/recovery from an earlier generation, so
a restarted reviewer must inspect the current submission before deciding.
`BEGIN IMMEDIATE` serializes competing claims and mutations across processes.
Receipt update/delete triggers prevent accidental modification through SQLite;
anyone with filesystem/database ownership can still tamper with the database.

Library methods are `Store.create_card`, `claim_card`, `card_action`, `review_card`,
and `card`. These use the same Store database and context manager as workflows,
but card review never changes workflow status or promotion/economic evidence.
Existing workflow callers do not need cards. Card reads from databases predating
this feature require one writable Store open to install the additive tables.
No network identity, multi-host database service, automatic lease expiry, worker
launcher, cancellation propagation, or delivery retry is included.

Run the restart demonstration with a fresh external database:

```sh
PYTHONPATH=src python examples/handoffs.py /external/synthetic-handoffs.sqlite
```

It records worker A preparing input, deliberate recovery, worker B submitting a
result, a fresh Store reopening that submission, and explicit reviewer acceptance.
