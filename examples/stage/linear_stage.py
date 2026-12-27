"""A motorised stage behind a vendor's library: calls that return at once while the hardware
is still moving, error codes instead of exceptions, and positions in motor steps.

It runs against a simulated library. Run it:

    python examples/stage/linear_stage.py
    labfsm run examples/stage/linear_stage.py --ui
"""

from __future__ import annotations

import asyncio
import time
from typing import Annotated

from statemachine import State

from labfsm import Arg, ArgumentRejected, DistributedStateMachine, Monitored, Setting, Tree


class SimulatedLibrary:
    """Stands in for the vendor's library (a Python package, or a DLL through ctypes). As
    with many of them, every function returns an error code first."""

    def __init__(self) -> None:
        self.homed = self.jammed = self._homing = False
        self.speed = 100_000  # steps/s
        self._start, self._target, self._t0 = 60_000, 60_000, 0.0

    def _now(self) -> tuple[int, bool]:
        travelled = int((time.monotonic() - self._t0) * self.speed)
        distance = self._target - self._start
        if travelled >= abs(distance):
            return self._target, False
        return self._start + (travelled if distance > 0 else -travelled), True

    def _go(self, target: int, homing: bool = False) -> int:
        self._homing = homing
        self._start, self._target, self._t0 = self._now()[0], target, time.monotonic()
        return 0

    def home(self) -> int:
        self.homed = self.jammed = False
        return self._go(0, homing=True)

    def move_absolute(self, steps: int) -> int:
        return self._go(steps) if self.homed else 12

    def stop(self) -> int:
        return self._go(self._now()[0])

    def set_speed(self, steps_per_s: int) -> int:
        self.speed = steps_per_s
        return 0

    def get_status(self) -> tuple[int, int, bool, bool]:
        """(error code, position in steps, moving, homed)"""
        position, moving = self._now()
        if self._homing and not moving:
            self.homed = True
        return (7 if self.jammed else 0), position, moving, self.homed


LIBRARY = SimulatedLibrary()  # with the real one: `import vendor_library as LIBRARY`


# --8<-- [start:adapter]
class StageError(Exception):
    """The library reported an error."""


ERRORS = {7: "motor stalled", 12: "not homed"}


class Stage:
    """The library with exceptions instead of error codes, and mm instead of steps."""

    STEPS_PER_MM = 2000

    @staticmethod
    def _check(code: int) -> None:
        if code != 0:
            raise StageError(ERRORS.get(code, f"error {code}"))

    def home(self) -> None:
        self._check(LIBRARY.home())

    def move(self, mm: float) -> None:
        self._check(LIBRARY.move_absolute(round(mm * self.STEPS_PER_MM)))

    def stop(self) -> None:
        self._check(LIBRARY.stop())

    def set_speed(self, mm_per_s: float) -> None:
        self._check(LIBRARY.set_speed(round(mm_per_s * self.STEPS_PER_MM)))

    def status(self) -> tuple[float, bool, bool]:
        code, steps, moving, homed = LIBRARY.get_status()
        self._check(code)
        return steps / self.STEPS_PER_MM, moving, homed


# --8<-- [end:adapter]
# --8<-- [start:machine]
class LinearStage(DistributedStateMachine, domain="MOTION", name="x"):
    """One axis. A move is a *state*, ended by what the hardware reports."""

    unhomed = State(initial=True)  # the position means nothing yet
    homing = State()
    ready = State()
    moving = State()
    fault = State()

    home = unhomed.to(homing) | ready.to(homing) | fault.to(homing)
    move = ready.to(moving)
    stop = moving.to(ready) | homing.to(unhomed)

    position = Monitored(float, unit="mm", every=0.1)
    # Read only while something should move. On entering `moving` the last value is not
    # used any more, so `arrived` cannot act on a "not busy" from before the move.
    busy = Monitored(bool, every=0.05, polled_in=["homing", "moving"])
    speed = Setting(float, unit="mm/s", range=(1, 50), default=50.0)

    homed = homing.to(ready).when(busy.equals(False))
    arrived = moving.to(ready).when(busy.equals(False))
    failed = (homing.to(fault) | moving.to(fault)).when(busy.unreliable())

    def __init__(self) -> None:
        self.stage = Stage()
        super().__init__()

    def read_position(self) -> float:
        return self.stage.status()[0]

    def read_busy(self) -> bool:
        return self.stage.status()[1]

    def write_speed(self, value: float) -> None:
        self.stage.set_speed(value)

    # These return at once, with the motor still running: a rule ends the move.
    def on_home(self) -> None:
        self.stage.home()

    def on_move(self, to: Annotated[float, Arg(unit="mm", range=(0, 100))]) -> None:
        self.stage.move(to)

    def on_stop(self) -> None:
        self.stage.stop()

    def on_enter_fault(self) -> None:
        self.stage.stop()

    def fsm_resume(self) -> str | None:
        # The controller remembers its reference when this program restarts.
        try:
            _, moving, homed = self.stage.status()
        except StageError:
            return None
        return "ready" if homed and not moving else None

    def fsm_shutdown(self) -> None:
        self.stage.stop()


# --8<-- [end:machine]
MACHINES = [LinearStage]


# --8<-- [start:session]
async def main() -> None:
    async with Tree.local(LinearStage, hb_interval=0.2) as tree:
        x = await tree.get("MOTION::x")
        print("home ->", await x.send("home"))
        await x.wait_for("ready")

        print("move to 25 mm ->", await x.send("move", to=25))
        await x.wait_for("ready")
        print(f"arrived at {await x.wait_param('position', lambda v: v == 25)} mm")

        try:
            await x.send("move", to=250)
        except ArgumentRejected as err:
            print("refused:", err)

        await x.send("move", to=100)
        await x.wait_param("position", lambda v: v > 40)
        print("stop on the way ->", await x.send("stop"))

        await x.send("move", to=0)
        LIBRARY.jammed = True
        await x.wait_for("fault")
        while x.params.position.error is None:  # the next failed read
            await asyncio.sleep(0.05)
        print("jammed -> fault |", x.params.position.error)

        await x.send("home")
        await x.wait_for("ready")
        await tree.kill("MOTION")  # the program crashes and restarts
        await tree.revive("MOTION")
        await x.wait_for("ready")
        print("restarted -> ready, no need to home again")


# --8<-- [end:session]
if __name__ == "__main__":
    asyncio.run(main())
