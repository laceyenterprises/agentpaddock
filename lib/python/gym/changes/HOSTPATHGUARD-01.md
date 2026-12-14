Verifiers can use `gym_commands.single_unredirected_command` to require a
single normalized command without shell operators. It checks the command body
through nested shell, boundary steer and output limit wrappers and treats the
host-path placeholder as part of a word.
