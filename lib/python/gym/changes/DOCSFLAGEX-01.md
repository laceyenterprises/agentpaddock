Docs contracts can enable `rejected_flag_examples` for parsers that reject
unknown arguments. Each mention of an unknown flag must appear in prose that
identifies it as a rejected argument or links it to an explicit error. An exit
status alone is insufficient. The check joins wrapped lines within each
paragraph, including paragraphs inside list items, and evaluates each sentence
independently. Usage lines, tables, and code blocks still count as ordinary flag
mentions. A rejection claim about an accepted flag fails the check, including a
unique abbreviation when enabled.

For `docs-gym-run-flags`, the checker uses a single list of flags from all
subcommands for both exact names and abbreviation matching. A flag declared for
any subcommand counts as accepted. A prefix shared by multiple names in the
combined list counts as ambiguous even if it is unique within a subcommand.
