# Contributing

How to work on labfsm itself. To report a problem or suggest something, open an
[issue](https://github.com/dnicotra/labfsm/issues).

## Set up

The project uses [uv](https://docs.astral.sh/uv/):

```console
$ git clone https://github.com/dnicotra/labfsm.git && cd labfsm
$ pip install uv
$ uv sync --all-extras --group dev
```

The tests that need NATS look for `nats-server` on `PATH` or in `NATS_SERVER_BIN`, and skip themselves
without it.

## Run the tests

```console
$ uv run pytest -n auto --dist worksteal          # in parallel (pytest-xdist), ~30 s
$ uv run pytest -n auto --dist worksteal --slow   # and the chaos test, like CI, ~45 s
$ uv run pytest -m "not nats"                     # in-process only; NATS tests also skip
                                                  # by themselves without nats-server
$ uv run pytest tests/test_interrupt.py           # one file while you work on it
$ FSM_CHAOS_SECONDS=120 uv run pytest tests/test_chaos.py   # a named file always runs
```

Tests marked `slow` — the chaos test — are skipped unless you pass `--slow` or name their
file. Most tests wait on timers (heartbeats, polls, ramps) rather than compute, so running
them in parallel helps more than the number of cores suggests: about 2 minutes serially,
30 s with four workers. `--dist worksteal` keeps the long tests (the CLI test, the
examples) from piling up on one worker.

CI runs the in-process tests on every supported Python version and on Windows, and
everything — NATS, the browser, the chaos test (`--slow`, 20 s) — on the newest Python on
Linux, where most of the time goes.

The chaos test runs the lab across three processes while killing, restarting and
disconnecting them at random, and checks that dead machines show DEAD in time, that every
view converges after recovery, and that no rule ever fires on stale state.

Before a pull request, also run what CI checks:

```console
$ uv run ruff check src tests examples && uv run ruff format --check src tests examples
$ uv run mypy
```

## Work on the documentation

```console
$ uv run --only-group docs mkdocs serve             # http://127.0.0.1:8000, reloads as you write
$ uv run --only-group docs mkdocs build --strict    # what CI runs: a broken link is an error
```

Each kind of page answers one kind of question. Before adding something, decide which it is
([more on this division](https://diataxis.fr/start-here/)):

| section | the reader wants to | so the page |
|---|---|---|
| Getting started | learn, by doing | goes step by step, every step works, few choices |
| Guides | get something done | starts from the task, assumes the tutorial |
| Concepts | understand | explains how and why |
| Reference | look something up | is complete, exact and dry |
| Examples | copy something that works | is a whole program, run by the tests |

- **Code comes from files that the tests run**, included with `--8<-- "examples/..."`. Quoted output is what
  the program prints: `tests/test_examples.py` checks it.
- **Say a thing in one place** and link to it from the others.
- **Mark a new feature** where it is described with `*after X.Y.Z*{ .since }`, X.Y.Z being the latest
  release. A release turns these into *new in* marks.
- **The Python API page is generated from the docstrings.** They use roles such as
  ``:class:`~labfsm.Tree```, which `tools/griffe_roles.py` turns into links.
- **A term with a precise meaning** goes in the [glossary](reference/glossary.md).

## Design notes

Why things are as they are is recorded in the [design decisions](notes/decisions.md). Add one when you make
a choice that somebody could later question. The [python-statemachine notes](notes/statemachine-api.md) say
what labfsm relies on in the library it extends.
