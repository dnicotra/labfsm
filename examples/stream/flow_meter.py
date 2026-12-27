"""An instrument that talks by itself: a flow meter that sends a line a hundred times a
second, whether anybody asks or not. A thread listens; the machine reads a summary.

It runs against a simulated port. Run it:

    python examples/stream/flow_meter.py
    labfsm run examples/stream/flow_meter.py --ui
"""

from __future__ import annotations

import asyncio
import collections
import random
import statistics
import threading
import time
from typing import Protocol

from statemachine import State

from labfsm import DistributedStateMachine, Monitored, Tree, reads


class Port(Protocol):
    """What we use of ``serial.Serial``."""

    def readline(self) -> bytes: ...
    def close(self) -> None: ...


class SimulatedPort:
    """Sends ``FLOW 3.02`` every 10 ms. Like pyserial with a timeout, ``readline()``
    returns ``b""`` when nothing comes."""

    def __init__(self) -> None:
        self.flow, self.unplugged = 3.0, False
        self._first = True

    def readline(self) -> bytes:
        time.sleep(0.01)
        if self.unplugged:
            return b""
        if self._first:  # we started listening in the middle of a line
            self._first = False
            return b"W 3.0\n"
        return f"FLOW {random.gauss(self.flow, 0.05):.3f}\n".encode()

    def close(self) -> None:
        pass


SIMULATOR = SimulatedPort()


def open_port(resource: str) -> Port:
    """``sim`` for the simulator, else a serial device such as ``/dev/ttyUSB0``."""
    if resource == "sim":
        return SIMULATOR
    import serial  # pip install "labfsm[visa]"

    port: Port = serial.Serial(resource, baudrate=115200, timeout=0.5)
    return port


# --8<-- [start:listener]
class Listener:
    """Reads the port in a thread of its own and keeps what came since the last ``take()``."""

    def __init__(self, resource: str) -> None:
        self.port = open_port(resource)
        self._values: collections.deque[float] = collections.deque(maxlen=10_000)
        self._closed = threading.Event()
        # a daemon thread: it never keeps the program from ending
        self._thread = threading.Thread(target=self._listen, name="flow-meter", daemon=True)
        self._thread.start()

    def _listen(self) -> None:
        while not self._closed.is_set():
            try:
                word, value = self.port.readline().split()
                if word == b"FLOW":
                    self._values.append(float(value))
            except ValueError:
                continue  # nothing came, or half a line
            except OSError:
                return  # the port is gone: take() will say that nothing comes

    def take(self) -> list[float]:
        """The values received since the last call."""
        return [self._values.popleft() for _ in range(len(self._values))]

    def close(self) -> None:
        self._closed.set()
        self._thread.join(timeout=1)
        self.port.close()


# --8<-- [end:listener]
# --8<-- [start:machine]
class FlowMeter(DistributedStateMachine, domain="COOLING", name="flow"):
    """Has no commands: its state is what the readings say."""

    silent = State(initial=True)
    flowing = State()
    blocked = State()

    flow = Monitored(float, unit="L/min")  # the mean over half a second...
    noise = Monitored(float, unit="L/min")  # ...its spread...
    lines = Monitored(int)  # ...and how many lines it comes from

    # two thresholds, so that a flow around one of them does not flicker
    flows = (silent.to(flowing) | blocked.to(flowing)).when(flow.above(2.0))
    blocks = (silent.to(blocked) | flowing.to(blocked)).when(flow.below(1.0))
    lost = (flowing.to(silent) | blocked.to(silent)).when(flow.unreliable())

    def __init__(self, port: str = "sim") -> None:
        self.resource = port
        self.listener = Listener(port)
        super().__init__()

    @reads(flow, noise, lines, every=0.5)
    def read_stream(self) -> tuple[float, float, int]:
        values = self.listener.take()
        if len(values) < 2:
            # Without this the last flow would stay there, looking good, for ever.
            raise TimeoutError("the flow meter is silent")
        return statistics.fmean(values), statistics.stdev(values), len(values)

    def reconnect(self) -> None:
        self.listener.close()
        self.listener = Listener(self.resource)

    def fsm_shutdown(self) -> None:
        self.listener.close()


# --8<-- [end:machine]
MACHINES = [FlowMeter]


# --8<-- [start:session]
async def main() -> None:
    async with Tree.local(FlowMeter, hb_interval=0.2) as tree:
        meter = await tree.get("COOLING::flow")
        await meter.wait_for("flowing")
        lines = await meter.wait_param("lines", lambda n: n > 20)
        print(f"flowing: {meter.params.flow.value:.1f} L/min, the mean of {lines} lines")

        SIMULATOR.flow = 0.4
        await meter.wait_for("blocked")
        print("the filter clogs -> blocked")

        SIMULATOR.unplugged = True
        await meter.wait_for("silent")
        print("cable pulled -> silent |", meter.params.flow.error)

        SIMULATOR.unplugged, SIMULATOR.flow = False, 3.0
        await meter.wait_for("flowing")
        print("cable back -> flowing")


# --8<-- [end:session]
if __name__ == "__main__":
    asyncio.run(main())
