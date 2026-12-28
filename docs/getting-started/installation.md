# Installation

labfsm needs **Python 3.11 or later**. The tutorial uses the examples in the repository, so clone it, and
install labfsm from the clone into a virtual environment:

```console
$ git clone https://github.com/dnicotra/labfsm.git && cd labfsm
$ python -m venv .venv && . .venv/bin/activate
$ pip install -e ".[nats,ui]"
```

On Windows, activate the environment with `.venv\Scripts\activate` instead.

For your own project you don't need the clone. Install the latest release from
[PyPI](https://pypi.org/project/labfsm/):

```console
$ pip install "labfsm[nats,ui]"
```

!!! warning "These pages describe the development version"

    They follow the `main` branch, like the clone above. A feature that the latest release does not have
    is marked *after 1.0.0*{ .since }, and several examples need one. If something here is missing from
    your installation, install from the clone, or from GitHub:
    `pip install "labfsm[nats,ui] @ git+https://github.com/dnicotra/labfsm"`. The
    [changelog](../changelog.md) lists what changed.

Check that it works:

```console
$ labfsm --version
labfsm 1.0.0
```

(The development version still says 1.0.0.)

## Optional parts

The core has few dependencies (python-statemachine, pydantic, msgpack, typer, PyYAML). The
rest is optional:

| extra | gives you | needed for |
|---|---|---|
| `nats` | the NATS transport ([nats-py](https://github.com/nats-io/nats.py)) | running machines in several processes or on several PCs |
| `ui` | the web UI (FastAPI, uvicorn, Jinja2) | `labfsm run --ui` |
| `client` *after 1.0.0*{ .since } | `Tree.connect("http://...")`: Python programs and `labfsm` commands through a UI server | a client PC without NATS |
| `visa` | PyVISA and pyserial | talking to real instruments |
| `diagrams` | pydot, for Graphviz output | `labfsm diagram -o out.svg` with Graphviz |
| `all` | all of the above | |

## Run the example lab

The repository ships a simulated lab: a power supply, a chiller, a digitizer and four HV
channels, coordinated by a `Measurement` machine.

```console
$ labfsm run examples/lab/lab.py --ui
labfsm: UI on http://0.0.0.0:8080/ (local view: http://127.0.0.1:8081/local)
labfsm: hosting LAB::Measurement, PSU::PowerSupply, TEMP::Chiller, ... on memory://
```

Open <http://localhost:8080/>. Press **Configure**: the coordinator commands its children,
the chiller starts cooling, the power supply and the HV channels switch on. When the chiller
reports *stable*, **Start** becomes available. Press **Ctrl+C** in the terminal to stop.

Or drive it from Python:

```console
$ python examples/lab/drive.py
configure -> ready
chiller stable at 15.27 °C
start -> running
events so far: 698
stop -> ready
shutdown -> idle
```

## For the distributed part: a NATS server

Running machines in several processes needs a [NATS server](https://docs.nats.io/running-a-nats-service/introduction)
with JetStream enabled. It is a single binary:

=== "Download"

    Get `nats-server` from the [releases page](https://github.com/nats-io/nats-server/releases),
    put it on your `PATH`, and start it:

    ```console
    $ nats-server -js
    ```

=== "Docker"

    ```console
    $ docker run -p 4222:4222 nats -js
    ```

=== "Homebrew"

    ```console
    $ brew install nats-server
    $ nats-server -js
    ```

You won't need it until [step 3](distributed.md) of the tutorial.

To work on labfsm itself, see [Contributing](../contributing.md).

**Next:** [your first machine →](first-machine.md)
