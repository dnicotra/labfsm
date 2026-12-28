import asyncio

from labfsm import Child, DistributedStateMachine, Monitored, Setting, State, Tree


class PowerSupply(DistributedStateMachine, domain="PSU"):
    off = State(initial=True)
    on = State()
    fault = State()

    switch_on = off.to(on)
    switch_off = on.to(off)
    reset = fault.to(off)

    current = Monitored(float, unit="A", every=0.2)  # polled: calls read_current()
    v_set = Setting(float, unit="V", range=(0, 30), default=0.0)  # checked before it is written

    trip = on.to(fault).when(current.above(2.0))  # a rule: fires by itself

    def read_current(self) -> float:  # your driver call goes here
        return self.v_set / 10  # this one pretends to feed a 10 ohm load


class Measurement(DistributedStateMachine, domain="LAB"):
    idle = State(initial=True)
    ready = State()
    error = State()
    psu = Child("PSU::PowerSupply")  # may run on another PC

    configure = idle.to(ready)
    recover = error.to(idle)
    to_error = ready.to(error).when(psu.is_("fault") | psu.is_dead())

    async def on_configure(self) -> None:
        await self.psu.params.v_set.set(12)  # commands go down...
        await self.psu.send("switch_on")


async def main() -> None:
    async with Tree.local(Measurement, PowerSupply) as tree:  # both in this process
        lab = await tree.get("LAB::Measurement")
        psu = await tree.get("PSU::PowerSupply")
        print("configure ->", await lab.send("configure"), "| supply:", psu.state)

        await psu.params.v_set.set(25)  # 2.5 A: too much
        await lab.wait_for("error")  # ...states come up
        print("supply:", psu.state, "-> measurement:", lab.state)


if __name__ == "__main__":
    asyncio.run(main())
