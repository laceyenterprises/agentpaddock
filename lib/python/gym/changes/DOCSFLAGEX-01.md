Docs contracts can enable `rejected_flag_examples` for parsers that reject
unknown arguments. Each mention of an unknown flag must appear in prose that
identifies it as a rejected argument. The check joins wrapped lines and
evaluates each sentence independently. Usage lines, tables, and code blocks
still count as ordinary flag mentions. A rejection claim about an accepted
flag fails the check, including a unique abbreviation when enabled.
