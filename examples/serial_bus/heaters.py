"""Several instruments on one serial line: three heater controllers on an RS-485 pair, told
apart by their address. One machine each, one line shared between them.

It runs against a simulated line. Run it:

    python examples/serial_bus/heaters.py
    labfsm run examples/serial_bus/heaters.py --ui
"""

from __future__ import annotations

import asyncio
import math
import threading
import time
from typing import ClassVar

from labfsm import (
    DistributedStateMachine,
    Monitored,
    Setting,
    State,
    Tree,
    instance,
    predicate,
    reads,
)


class SimulatedWire:
    """An RS-485 pair with three heater controllers. Like the real one, it carries one
    conversation at a time and says nothing if nobody has the address."""

    TEMPERATURE, SETPOINT, OUTPUT = 0, 1, 2  # register numbers

    def __init__(self) -> None:
        self.registers = {a: {0: 21.0, 1: 21.0, 2: 0.0} for a in (1, 2, 3)}
        self.updated = dict.fromkeys(self.registers, time.monotonic())
        self.unplugged: set[int] = set()
        self.transactions = 0
        self._talking = False

    def exchange(self, address: int, register: int, value: float | None) -> float:
        if self._talking:
            raise OSError("collision on the line")
        self._talking = True
        try:
            self.transactions += 1
            if address not in self.registers or address in self.unplugged:
                time.sleep(0.05)
                raise TimeoutError(f"no answer from address {address}")
            time.sleep(0.004)
            unit = self.registers[address]
            now = time.monotonic()
            goal = unit[1] if unit[2] else 21.0
            unit[0] = goal + (unit[0] - goal) * math.exp(-(now - self.updated[address]) / 0.2)
            self.updated[address] = now
            if value is not None:
                unit[register] = value
            return unit[register]
        finally:
            self._talking = False


WIRE = SimulatedWire()


# --8<-- [start:line]
class Line:
    """One serial line, shared by every machine in this process that uses it."""

    _lines: ClassVar[dict[str, Line]] = {}
    _guard: ClassVar[threading.Lock] = threading.Lock()

    def __init__(self, port: str) -> None:
        self.port = port
        self.lock = threading.Lock()
        self.wire = WIRE  # real hardware: open `port` here, once

    @classmethod
    def shared(cls, port: str) -> Line:
        """The line on ``port``: the same object for everybody."""
        with cls._guard:
            if port not in cls._lines:
                cls._lines[port] = cls(port)
            return cls._lines[port]

    def read(self, address: int, register: int) -> float:
        with self.lock:  # question and answer: nobody else may talk in between
            return self.wire.exchange(address, register, None)

    def write(self, address: int, register: int, value: float) -> None:
        with self.lock:
            self.wire.exchange(address, register, value)


# --8<-- [end:line]
# --8<-- [start:machine]
TEMPERATURE, SETPOINT, OUTPUT = 0, 1, 2  # from the controller's manual


class Heater(DistributedStateMachine, domain="HEAT"):
    """One controller on the line."""

    off = State(initial=True)
    heating = State()
    stable = State()
    offline = State()

    switch_on = off.to(heating)
    switch_off = heating.to(off) | stable.to(off)

    temperature = Monitored(float, unit="°C")
    output = Monitored(bool)
    setpoint = Setting(float, unit="°C", range=(20, 150), default=60.0)

    on_target = predicate(
        lambda m: abs(m.temperature - m.setpoint) < 1, "on target", uses=["temperature"]
    )
    settled = heating.to(stable).when(on_target)
    drifted = stable.to(heating).when(~on_target)
    lost = (off.to(offline) | heating.to(offline) | stable.to(offline)).when(
        temperature.unreliable()
    )
    back = offline.to(off).when(~temperature.unreliable())

    def __init__(self, address: int = 1, port: str = "sim") -> None:
        self.address = address
        self.line = Line.shared(port)
        super().__init__()

    @reads(temperature, output, every=0.1)
    def read_registers(self) -> tuple[float, bool]:
        return (
            self.line.read(self.address, TEMPERATURE),
            self.line.read(self.address, OUTPUT) != 0,
        )

    def write_setpoint(self, value: float) -> None:
        self.line.write(self.address, SETPOINT, value)

    def on_switch_on(self) -> None:
        self.line.write(self.address, SETPOINT, self.setpoint)
        self.line.write(self.address, OUTPUT, 1)

    def on_switch_off(self) -> None:
        self.line.write(self.address, OUTPUT, 0)

    def on_back(self) -> None:  # it may have kept heating while nobody could reach it
        self.line.write(self.address, OUTPUT, 0)


MACHINES = [instance(Heater, name=f"zone{a}", address=a) for a in (1, 2, 3)]
# --8<-- [end:machine]


# --8<-- [start:session]
async def main() -> None:
    async with Tree.local(*MACHINES, hb_interval=0.2) as tree:
        zones = [await tree.get(f"HEAT::zone{a}") for a in (1, 2, 3)]

        def states() -> str:
            return ", ".join(f"{z.name.split('::')[1]} {z.state}" for z in zones)

        for zone, target in zip(zones, (50, 60, 70), strict=True):
            await zone.params.setpoint.set(target)
            await zone.send("switch_on")
        for zone in zones:
            await zone.wait_for("stable", timeout=10)
        print("three setpoints, one line:", states())

        WIRE.unplugged.add(2)
        await zones[1].wait_for("offline")
        print("unplugged:", states(), "|", zones[1].params.temperature.error)

        WIRE.unplugged.clear()
        await zones[1].wait_for("off")
        print("plugged in again:", states())


# --8<-- [end:session]
if __name__ == "__main__":
    asyncio.run(main())
