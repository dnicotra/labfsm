# Wrapping software

A program can be a machine just like an instrument: something you start, stop and configure, that
takes time and can fail. Wrapped, it gets a state that rules and coordinators can use, a panel in
the UI, and an entry in the log for everything that happens to it.

labfsm does the *operating*. The program does its work in its own process, and its data goes to its
own files.

## Which kind of program?

| the program... | the machine... | copy |
|---|---|---|
| runs, then ends (an analysis, a conversion, `rsync`) | starts it; the exit code ends the state | [Command-line program](../examples/program.md) |
| is always there, with an HTTP interface | calls it, and follows what others do to it | [Device with a web API](../examples/webapi.md) |
| is always there, with a socket or a library | the same, with another client class | [DAQ integration](../examples/daq.md) |
| is a quick Python function | calls it with [`run_blocking()`](instruments.md#blocking-calls-are-fine-in-the-right-places) | |
| is a slow Python function | runs it as a program | [Command-line program](../examples/program.md) |

Make a slow Python function a small program rather than calling it in the machine: a computation
holds Python's interpreter lock, and every machine in the process would wait for it. It can also be
stopped, which a thread cannot.

## Work is a state

Never let a command wait for the work. The callback starts it and returns, the machine sits in
`running`, and a rule ends that state when the program says so:

```python
start     = idle.to(running) | done.to(running) | failed.to(running)
succeeded = running.to(done).when(exit_code.equals(0))
crashed   = running.to(failed).when(~exit_code.equals(0) | exit_code.unreliable())
```

The machine stays responsive, `stop` works at once, and a coordinator writes
`analysis.is_("done")` like for any instrument.

The rule must not act on the *previous* result: see
[Readings from before the command](instruments.md#readings-from-before-the-command).

## Who owns the process?

- **The machine starts it** (a job): keep the `Popen` object, end the process in `stop` and in
  `fsm_shutdown()`, and send its output to a file.
- **Somebody else starts it** (a service, under systemd or by hand): the machine only talks to it.
  It can restart, and so can labfsm, without disturbing the other. Do this for anything that must
  survive a restart of labfsm, a data acquisition above all.

## Failures

Say what each of these does, as for an instrument:

- **it refuses a command**: raise in the callback, with the program's own words. The state does not
  change, and the sender gets the text;
- **it stops answering**: let the reader raise, and add `x.unreliable()` to the rule that leaves
  the state ([failing safe](rules.md#failing-safe-unreliable));
- **it hangs**: give every request a timeout. For a job, publish its progress, so that somebody can see
  that it stands still.

If a rule does not do what you expect, [`labfsm why`](../reference/cli.md#labfsm-why) shows what it is
waiting for.
