# Guides

Each guide is about one task and assumes that you have done the [tutorial](../getting-started/index.md).

## Write machines

| I want to... | read |
|---|---|
| connect an instrument, share a serial line, reconnect after a cable is pulled | [Wrapping instruments](instruments.md) |
| run a command-line program, or follow a service | [Wrapping software](software.md) |
| control a data acquisition without moving its data through labfsm | [Integrating a DAQ](daq.md) |
| read values, validate settings, read several values in one call | [Parameters](parameters.md) |
| give an event values, such as a run number | [Event arguments](arguments.md) |
| react to other machines, build an interlock, make a trip fail safe | [Rules and interlocks](rules.md) |
| ramp or wait for a long time, and be able to stop | [Long commands and interruption](commands.md) |
| test all this without hardware | [Testing](testing.md) |

## Operate the lab

| I want to... | read |
|---|---|
| keep others from commanding what I am using, take a device out of the sequence | [Ownership and partitioning](ownership.md) |
| arrange the web pages, draw a synoptic | [Panels and synoptics](panels.md) |
| write my own web page, script, or Python interface | [Your own interface](custom-ui.md) |

## Run it for real

| I want to... | read |
|---|---|
| spread the machines over PCs, start them at boot, secure them | [Deployment](deployment.md) |
| keep a history in InfluxDB or Prometheus | [Exporting data](exporters.md) |
| find out what is wrong | [Troubleshooting](troubleshooting.md) |
