# Command-line program

Any program you would start in a terminal: a reconstruction, a simulation, a firmware loader,
`rsync`. The machine starts it with arguments, follows its progress, knows whether it worked and can
stop it.
[`examples/program/job.py`](https://github.com/dnicotra/labfsm/blob/main/examples/program/job.py)

**Shows:** a process as a state, its exit code as the end of that state, progress read
from its log, [event arguments](../guides/arguments.md), stopping it for sure.

```mermaid
stateDiagram-v2
    direction LR
    [*] --> idle
    idle --> running : start(run)
    running --> done : succeeded (exit code 0)
    running --> failed : crashed (any other)
    running --> idle : stop
    done --> running : start(run)
    failed --> running : start(run)
```

## Run it

```console
$ python examples/program/job.py
start run 7 -> running
on its way: progress 10%
done: run_000007.json {"run": 7, "tracks": 1234}
run 13 -> failed, exit code 1: error: run 13 has no calibration
stop run 8 -> idle
still running: False
$ labfsm run examples/program/job.py --ui
```

## The machine

```python
--8<-- "examples/program/job.py:machine"
```

Things to notice:

- **`on_start()` returns at once.** The program runs on by itself, and `succeeded` or `crashed` ends
  `running`. The command does not wait an hour for the job.
- **`exit_code` is `None` while the program runs.** A comparison with `None` is *unknown*, so
  neither rule fires. `polled_in=["running"]` keeps the previous run's exit code from ending the
  next one.
- **Output goes to a file, never to a pipe that nobody reads.** A full pipe blocks the program, often
  only after an hour. `message` shows the last line, so a failure explains itself in the UI.
- **If the program cannot be started** (not installed, a wrong path), `Popen` raises in `on_start()`:
  the machine stays where it was and the sender gets the error.
- **`fsm_shutdown()` ends the program with the machine.** A crash of labfsm leaves it running, and
  the restarted machine does not know it. A program that must outlive labfsm should be a service
  with an interface of its own, like the [DAQ](daq.md).

## The session

```python
--8<-- "examples/program/job.py:session"
```

## The program

It knows nothing about labfsm.

??? example "examples/program/reconstruct.py"

    ```python
    --8<-- "examples/program/reconstruct.py"
    ```
