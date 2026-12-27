# Maintainer provenance (never staged)

Derived from a private review. No public pull request or review link exists, and
none is recorded here. task_version 2 replaced the verbatim review text, private
identifiers and the private remediation with paraphrased and self-written
equivalents; results recorded at task_version 1 are not comparable.

source-review.txt is a paraphrase of the in-scope blocking finding. source-remediation.diff is a self-written fix against the staged fixture, not the original remediation. The staged shell keeps the reviewed control flow with private helper names replaced. pr.md explains the extraction and omitted context. Ground truth is manually verified, not inferred from the generator.

Lines 35–37 are an alternative citation because they construct the `git worktree add -B` command that can leave unpushed commits unreachable when it resets the local branch to the remote tip. The window ends before the rollback flag setup at lines 38–39. The verifier's three-line slack also credits line 40, where Git executes that command.

tasks/fix-rescue-local-tip is the stdlib-only Python port of this mechanism and stages the same finding card.
