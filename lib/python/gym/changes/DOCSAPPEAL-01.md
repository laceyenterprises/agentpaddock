The docs fact judge prompt asks for the shortest contiguous verbatim passage
within 12 to 600 characters after whitespace normalization. The grader verifies
that limit and records any quote rejection alongside the judge's verdict.

An exception, invalid verdict, timeout, or busy judge gets one retry during
the appeal. A busy judge returns immediately while its earlier call runs. If a
judge still has no verdict, the fact's `fact_judgments` record has
`complete: false` and the failed judge's attempt reasons. Exception reasons
include the class name and any `safe_reason` supplied by the adapter. Adapters
may set that attribute only for messages free of document text, prompts,
response bodies, and credentials.

Incomplete appeals cannot upgrade a fact and are asked again on regrade. A
cell gets `error` when incomplete appeals account for every remaining required
miss. The cache uses prompt version 2 and stores only complete judgments.

The `flag_abbreviations` docs contract option accepts a proper prefix of exactly
one declared long flag. Both argparse tasks opt in. Contracts without the
option still require full flag names.
