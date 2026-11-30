# Processing Skill Git publication

## Current implementation boundary

`git_writer.py` implements deterministic candidate preparation, exact-tip HTTPS
push and read-only reconciliation. `git_publication.py` connects the durable
coordinator to Agent tools and the native plugin worker. The plugin injects the
Git publication page through its `skills.publish` contribution. Schema 35 stores
immutable request, approval, attempt and observation receipts. No production
installation or external repository operation is part of this change.

Git manifest 2.0.0 declares read and write separately. An existing 1.0.0
configuration is gated for manifest review, retains its old read grant, and never
automatically receives write access. Hermes and Trilium declarations do not change.
The simple read-settings form cannot silently drop a previously granted write
capability; those configurations must be edited through explicit plugin review.

## Candidate and branch protection

Only an immutable published processing Skill may become a publication request.
The intended path is `skills/<skill_id>/skill.json`. Preparation verifies the
existing branch tip against the selected native observation. The proof includes
the original commit and the selected ancestor trees. Validation proves that all
entries outside the selected path are unchanged, rejects executable targets,
symlinks and submodules, and requires a deterministic single-parent commit.
Existing release labels cannot be reused for different instructions.

The publication identity and fixed request timestamp determine the candidate
commit. Repeated preparation of the same request yields the same commit.
Credential changes must not generate a different logical publication identity.
The selected branch must already exist; empty repository initialization is not
implemented. Fetch has a timeout and selected objects have size limits, but a
whole-repository transfer quota is not implemented yet.

Push uses an exact-tip lease. Although Git calls the switch `force-with-lease`,
the independent candidate validator requires the target to be the direct child
of that exact expected tip. A concurrent branch update is rejected, including
one between preflight and the remote reference update. No checkout, repository
hook execution, global Git credentials or global Git configuration is used.
Credentials remain in the subprocess environment, not arguments or Git files.

## Durable coordination contract

1. Persist the published Skill snapshot and original repository identity.
2. Queue a trusted native preparation task; reading/preparation requires only
   the existing read grant. Store the prepared proof immutably.
3. Show the exact old/new document, base and target commit, repository identity
   and current credential reference. An administrator approves that plan and
   separately authorizes repository writes through plugin review.
4. Record the write attempt before starting the remote write. Use a task fencing
   token and an immutable attempt identity. Network work must not hold a database
   transaction open.
5. Confirm membership by reading the remote branch; atomically persist the
   confirmation and release linkage before marking the task successful.
6. A crash or ambiguous result requires a read-only reconciliation task. Do not
   automatically repeat the write. A check must target the specific attempt,
   rather than relying on timestamps that can collide.
7. If the branch remains at the base, explicit reapproval may retry the same
   candidate. An unrelated branch advance requires a newly observed base and
   a new reviewed proposal. Successful confirmation means membership in branch
   history at the observation time; it does not promise the file is still the
   latest version or that the commit is signed.

The receipt schema separates requests, trusted tasks, preparations, approvals,
issued attempts, attempt outcomes, read checks, confirmations and release links.
Update/delete triggers make receipts append-only. Database rows alone are not
proof of a remote write; the coordinator must validate native proofs and current
authority at every boundary.

## Local acceptance

`tests/test_git_writer.py` uses a disposable actual HTTPS Git server and private
test CA. Coverage includes deterministic preparation, repeated push without a
second write, new Skill paths, off-path tampering, branch changes before and
after preflight, acknowledgement loss, historical membership and malformed
proposal/content rejection. No production endpoint or credential is used.


`tests/test_git_publication.py` additionally covers exact approval/CAS, revoked
permissions, forged jobs, private principal ownership, restart after lost
acknowledgement, database rollback after an actual remote update, attempt-specific
reconciliation at the same clock tick, explicit preparation retry, native worker
logging, expired leases, branch-only first publication, all nine immutable receipt
tables, and Schema 34 to 35 upgrade without changing existing Skill IDs/content or
native observations. Six UI tests cover read-only viewing, exact approval,
reconciliation without write access, active-task blockers, stale response disposal,
and selection of published historical revisions.

The actual synthetic browser flow prepared a candidate with read permission,
showed the missing-write blocker, explicitly reviewed the write grant, separately
approved the same candidate, and completed a real HTTPS Git push. Native receipts
recorded exactly one issued attempt, one confirmation and one release link. Hermes
and Trilium retained their fixture grants. Screenshots: `artifacts/git-publication-blocked.jpg`
and `artifacts/git-publication-confirmed.jpg`. Disposable services, repositories,
certificates and credentials were cleaned up.

## Agent interface

- `git_publication_request`: exact published revision + own native branch baseline;
  persists one stable intent and queues read-only preparation.
- `git_publication_list/status`: own requests, task outcomes and historical receipt
  metadata; generic task success alone is not a native publication confirmation.
- `git_publication_preview`: exact old/new document, selected/current published
  revisions, repository identity, current credential reference and blockers.
- `git_publication_approve`: administrator, exact preview digest, current config
  revision and expected approval revision; queues one push after separate write grant.
- `git_publication_observe`: explicit read-only task tied to the unresolved attempt;
  a write grant is unnecessary. It never retries a push.
- `git_publication_prepare_retry`: explicit task/fence/configuration checks for a
  terminal failed preparation; does not retry remote writes.

`git_repository_request` accepts an empty path to observe only the exact branch
commit. This supports first publication to an existing branch with no Skill file.
It does not create repositories, branches, credentials or an initial commit.
Periodic automatic synchronization, SSH transport, signed-commit verification,
whole-repository transfer quotas and cross-administrator delegation remain outside
this completed explicit-publication flow. These limits also mean the overall
platform prototype goal remains open.
