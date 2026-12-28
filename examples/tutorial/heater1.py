import asyncio

from labfsm import DistributedStateMachine, State, Tree


class Heater(DistributedStateMachine, domain="LAB"):
    off = State(initial=True)
    heating = State()

    switch_on = off.to(heating)
    switch_off = heating.to(off)

    def on_switch_on(self) -> None:
        print("  (power on)")

    def on_enter_off(self) -> None:
        print("  (power off)")


async def main() -> None:
    async with Tree.local(Heater) as tree:
        heater = await tree.get("LAB::Heater")
        print("state:", heater.state, "| events allowed:", heater.allowed_events)
        print("switch_on ->", await heater.send("switch_on"))
        print("switch_off ->", await heater.send("switch_off"))


if __name__ == "__main__":
    asyncio.run(main())
