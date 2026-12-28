"""Every example runs as documented (the docs quote their output)."""

from __future__ import annotations

import asyncio
import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from labfsm import instance
from labfsm.testing import TreeFactory

from .conftest import ROOT, _free_port

EXAMPLES = {
    "quickstart/quickstart.py": [
        "configure -> ready | supply: on",
        "supply: fault -> measurement: error",
    ],
    "tutorial/heater1.py": [
        "state: off | events allowed: ['switch_on']",
        "switch_on -> heating",
        "switch_off -> off",
    ],
    "tutorial/heater2.py": [
        "heating: 5",
        "rejected: target: 90.0 is outside range [20, 70]",
    ],
    "hello/heater.py": [
        "state: off | events allowed: ['switch_on']",
        "switch_on -> heating",
        "rejected: target: 90.0 is outside range [20, 70]",
        "state: overheated",
        "reset -> off",
    ],
    "interlock/vacuum_hv.py": [
        "ramp_up refused while vented: Can't Ramp up when in Off.",
        "HV on at 1000 V",
        "vacuum lost -> HV tripped",
        "gauge DEAD -> HV tripped",
    ],
    "ramp/hv_ramp.py": [
        "ramp_up -> ramping",
        "on at 1000 V",
        "ramp_down during the ramp -> off",
        "ramp_up raised CommandInterrupted",
        "spark -> tripped: the ramp stopped at 600 V, output 0 V",
        "abort -> True",
        "held in ramping at",
    ],
    "crate/crate.py": [
        "crate on | 16 on",
        "ch03 tripped -> crate partial",
        "ch03 excluded -> crate on | excluded: ['HV::ch03']",
        "three more trips -> crate fault | 12 on, 4 tripped",
        "power_off -> crate off | 15 off, 1 tripped",
    ],
    "instrument/bench_psu.py": [
        "connected to SIMCO,PSU-3005,0001,1.2",
        "output on: 12.0 V, 1.5 A",
        "state offline | voltage: error - OSError: write failed: device disconnected",
        "link back -> state off",
        "after a crash and a restart -> state on (resumed from OUTP?)",
        "stopped normally -> output off",
    ],
    "daq/daq_machine.py": [
        "ready",
        "run 1: ",
        "run_000002.dat",
        "header of run 1: {'bias_V': 80.0, 'bias_state': 'on'",
    ],
    "stage/linear_stage.py": [
        "home -> homing",
        "move to 25 mm -> moving",
        "arrived at 25.0 mm",
        "refused: move: to: 250.0 is outside range [0, 100]",
        "stop on the way -> ready",
        "jammed -> fault | StageError: motor stalled",
        "restarted -> ready, no need to home again",
    ],
    "serial_bus/heaters.py": [
        "three setpoints, one line: zone1 stable, zone2 stable, zone3 stable",
        "unplugged: zone1 stable, zone2 offline, zone3 stable | TimeoutError: no answer from",
        "plugged in again: zone1 stable, zone2 off, zone3 stable",
    ],
    "stream/flow_meter.py": [
        "flowing: 3.0 L/min, the mean of ",
        "the filter clogs -> blocked",
        "cable pulled -> silent | TimeoutError: the flow meter is silent",
        "cable back -> flowing",
    ],
    "webapi/outlet.py": [
        "switch_on -> on",
        "it draws 42.0 W",
        "somebody pressed the button -> off",
        "the breaker is open: reset it on the device",
        "state: off",
        "unplugged -> offline",
        "plugged in again -> off",
    ],
    "program/job.py": [
        "start run 7 -> running",
        "on its way: progress ",
        'done: run_000007.json {"run": 7, "tracks": 1234}',
        "run 13 -> failed, exit code 1: error: run 13 has no calibration",
        "stop run 8 -> idle",
        "still running: False",
    ],
    "lab/drive.py": [
        "configure -> ready",
        "start -> running",
        "shutdown -> idle",
    ],
}


@pytest.mark.parametrize("script", sorted(EXAMPLES))
def test_example_runs(script: str) -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "examples" / script)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    for line in EXAMPLES[script]:
        assert line in proc.stdout, (line, proc.stdout)


def test_the_readme_shows_the_quickstart() -> None:
    """GitHub and PyPI cannot include a file, so the README has a copy."""
    code = (ROOT / "examples" / "quickstart" / "quickstart.py").read_text(encoding="utf-8")
    assert f"```python\n{code}```" in (ROOT / "README.md").read_text(encoding="utf-8")


MACHINE_FILES = [
    "quickstart/quickstart.py",
    "hello/heater.py",
    "interlock/vacuum_hv.py",
    "crate/crate.py",
    "ramp/hv_ramp.py",
    "instrument/bench_psu.py",
    "daq/daq_machine.py",
    "stage/linear_stage.py",
    "serial_bus/heaters.py",
    "stream/flow_meter.py",
    "webapi/outlet.py",
    "program/job.py",
    "lab/lab.py",
]


@pytest.mark.parametrize("script", MACHINE_FILES)
def test_example_loads_for_fsm_run(script: str) -> None:
    """`labfsm diagram` loads the file the way `labfsm run` does."""
    proc = subprocess.run(
        [sys.executable, "-m", "labfsm.cli", "diagram", str(ROOT / "examples" / script)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert "stateDiagram-v2" in proc.stdout


def load(script: str) -> Any:
    """An example as a module."""
    path = ROOT / "examples" / script
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None and spec.loader is not None
    example = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(example)
    return example


def start_daq(port: int, out: Path) -> subprocess.Popen[bytes]:
    script = str(ROOT / "examples" / "daq" / "daq_server.py")
    server = subprocess.Popen(
        [sys.executable, script, "--port", str(port), "--out", str(out)],
        stdout=subprocess.PIPE,
    )
    assert server.stdout is not None
    server.stdout.readline()  # listening
    return server


async def test_the_daq_example_waits_for_every_configuration(
    tree_factory: TreeFactory, tmp_path: Path
) -> None:
    """The READY of the first configuration must not end the second one."""
    example = load("daq/daq_machine.py")
    port = _free_port()
    server = start_daq(port, tmp_path)
    try:
        tree = await tree_factory(instance(example.Digitizer, port=port))
        daq = await tree.get("DAQ::digitizer")
        await daq.wait_param("daq_state", lambda s: s == "IDLE")
        for _ in range(3):
            assert await daq.send("configure") == "configuring"
            await daq.wait_for("ready", timeout=10)
            status = await asyncio.to_thread(tree.machine("DAQ::digitizer").daq.call, "status")
            assert status["state"] == "READY"
    finally:
        server.kill()
        server.communicate()


async def test_the_outlet_example_follows_only_the_device(tree_factory: TreeFactory) -> None:
    """Our own commands are not undone, or cut short, by the rules that follow the device."""
    example = load("webapi/outlet.py")
    tree = await tree_factory(example.Outlet)
    pump = await tree.get("POWER::pump")
    await pump.wait_param("output", lambda v: v is False)
    for _ in range(10):
        assert await pump.send("switch_on") == "on"
        assert await pump.send("switch_off") == "off"
    fired = [r.message for r in tree.host("POWER::pump").local_log if "rule fired" in r.message]
    assert fired == []


async def test_the_daq_example_fails_safe(tree_factory: TreeFactory, tmp_path: Path) -> None:
    """The DAQ guide's "Failure behaviour": the DAQ process disappears during a run."""
    example = load("daq/daq_machine.py")
    port = _free_port()
    server = start_daq(port, tmp_path)
    try:
        tree = await tree_factory(
            example.RunControl, example.Bias, instance(example.Digitizer, port=port)
        )
        control, daq = await tree.get("RUN::control"), await tree.get("DAQ::digitizer")
        await daq.wait_param("daq_state", lambda s: s == "IDLE")
        await control.send("configure")
        await control.wait_for("ready", timeout=10)
        await control.send("start")
        await daq.wait_param("event_count", lambda n: n > 0)
        server.kill()
        await control.wait_for("error", timeout=10)
        assert daq.state == "error"
        health = [daq.params[n] for n in ("daq_state", "event_count", "rate", "current_file")]
        assert [p.quality for p in health] == ["error"] * 4
        assert health[1].value > 0 and health[3].value.endswith("run_000001.dat")  # kept
    finally:
        server.kill()
        server.communicate()
