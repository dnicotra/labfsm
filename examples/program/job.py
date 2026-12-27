"""A command-line program as a state machine: start it with arguments, follow its progress,
know whether it worked, stop it.

Run it:

    python examples/program/job.py
    labfsm run examples/program/job.py --ui
"""

from __future__ import annotations

import asyncio
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Annotated

from statemachine import State

from labfsm import Arg, DistributedStateMachine, Monitored, Setting, Tree, instance, reads

PROGRAM = Path(__file__).with_name("reconstruct.py")


# --8<-- [start:machine]
class Reconstruction(DistributedStateMachine, domain="ANALYSIS", name="reconstruction"):
    """Runs the program once per `start`."""

    idle = State(initial=True)
    running = State()
    done = State()
    failed = State()

    start = idle.to(running) | done.to(running) | failed.to(running)
    stop = running.to(idle)

    # Read only while it runs: on entering `running` the previous run's exit code is not used
    # any more. While the program runs there is no exit code (None), and no rule fires.
    exit_code = Monitored(int)
    progress = Monitored(int, unit="%")
    message = Monitored(str, description="last line the program printed")
    result = Monitored(str, every=None, description="file with the last result")
    seconds = Setting(float, unit="s", range=(0.1, 3600), default=1.0)

    succeeded = running.to(done).when(exit_code.equals(0))
    crashed = running.to(failed).when(~exit_code.equals(0) | exit_code.unreliable())

    def __init__(self, folder: str = "") -> None:
        self.folder = Path(folder or tempfile.mkdtemp(prefix="labfsm-job-"))
        self.log = self.folder / "reconstruction.log"
        self.process: subprocess.Popen[bytes] | None = None
        super().__init__()

    def on_start(self, run: Annotated[int, Arg(range=(1, 999_999), description="Run")]) -> None:
        self.output_file = self.folder / f"run_{run:06d}.json"
        # A list, not a string for a shell: no quoting, and `terminate()` reaches the program.
        command = [sys.executable, str(PROGRAM), "--run", str(run)]
        command += ["--out", str(self.output_file), "--seconds", str(self.seconds)]
        # Output goes to a file, not to a pipe: a pipe that nobody empties fills up and
        # blocks the program. And the log is still there tomorrow.
        with self.log.open("wb") as log:
            self.process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT)

    @reads(exit_code, progress, message, every=0.1, polled_in=["running"])
    def read_process(self) -> tuple[int | None, int, str]:
        assert self.process is not None
        code = self.process.poll()  # before the log: then the log is complete if it ended
        text = self.log.read_text(errors="replace")
        steps = re.findall(r"progress (\d+)%", text)
        lines = text.splitlines()
        return code, int(steps[-1]) if steps else 0, lines[-1] if lines else ""

    def on_succeeded(self) -> None:
        self.result = str(self.output_file)

    def on_stop(self) -> None:
        self._end()

    def fsm_shutdown(self) -> None:
        self._end()  # don't leave it behind

    def _end(self) -> None:
        if self.process is None or self.process.poll() is not None:
            return
        self.process.terminate()  # ask...
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()  # ...then insist
            self.process.wait()


# --8<-- [end:machine]
MACHINES = [Reconstruction]


# --8<-- [start:session]
async def main(folder: str) -> None:
    async with Tree.local(instance(Reconstruction, folder=folder), hb_interval=0.2) as tree:
        job = await tree.get("ANALYSIS::reconstruction")

        print("start run 7 ->", await job.send("start", run=7))
        await job.wait_param("progress", lambda p: 0 < p < 100)
        print("on its way:", job.params.message.value)
        await job.wait_for("done", timeout=20)
        result = Path(await job.wait_param("result", bool))
        print("done:", result.name, result.read_text())

        await job.send("start", run=13)
        await job.wait_for("failed", timeout=20)
        print(f"run 13 -> failed, exit code {job.params.exit_code.value}:", end=" ")
        print(job.params.message.value)

        await job.params.seconds.set(60)
        await job.send("start", run=8)
        print("stop run 8 ->", await job.send("stop"))
        process = tree.machine("ANALYSIS::reconstruction").process
        print("still running:", process.poll() is None)


# --8<-- [end:session]
if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        asyncio.run(main(tmp))
