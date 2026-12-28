import asyncio
import math
import time

from labfsm import DistributedStateMachine, Monitored, Setting, SettingRejected, State, Tree


class SimulatedHeater:
    """Stands in for the real hardware: drifts towards the target, or the room temperature."""

    def __init__(self) -> None:
        self.target = 40.0
        self.power = False
        self._temp, self._t = 21.0, time.monotonic()

    def temperature(self) -> float:
        now = time.monotonic()
        dt, self._t = now - self._t, now
        goal = self.target if self.power else 21.0
        self._temp = goal + (self._temp - goal) * math.exp(-dt / 0.5)
        return round(self._temp, 2)


class Heater(DistributedStateMachine, domain="LAB"):
    off = State(initial=True)
    heating = State()

    switch_on = off.to(heating)
    switch_off = heating.to(off)

    temperature = Monitored(float, unit="°C", every=0.2, limits=(0, 80))
    target = Setting(float, unit="°C", range=(20, 70), default=40.0)

    def __init__(self) -> None:
        self.hw = SimulatedHeater()  # open the instrument first
        super().__init__()

    def read_temperature(self) -> float:
        return self.hw.temperature()

    def write_target(self, value: float) -> None:
        self.hw.target = value

    def on_switch_on(self) -> None:
        self.hw.power = True

    def on_enter_off(self) -> None:
        self.hw.power = False


async def main() -> None:
    async with Tree.local(Heater) as tree:
        heater = await tree.get("LAB::Heater")
        await heater.params.target.set(55)
        await heater.send("switch_on")
        t = await heater.wait_param("temperature", lambda v: v > 50)
        print(f"heating: {t:.1f} °C")
        try:
            await heater.params.target.set(90)
        except SettingRejected as err:
            print("rejected:", err)


if __name__ == "__main__":
    asyncio.run(main())
