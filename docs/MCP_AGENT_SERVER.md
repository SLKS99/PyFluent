# Tecan PyFluent MCP server

The PyFluent MCP server exposes direct VisionX commands to an agent while
keeping connection state, validation, command serialization, and physical
hardware authorization in one process. It does not use Tecan worklists.

## Architecture

An MCP client calls the tools in `pyfluent.mcp_server`. Those tools delegate to
`AgenticFluentController`, which validates every input and invokes the existing
`FluentVisionX` backend. FluentControl must already contain a method with an
API Channel action. The API channel remains the boundary between Python and
the robot.

The server exposes these tool groups:

- Lifecycle: `get_status`, `connect`, `open_api_channel`, and `disconnect`.
- FCA primitives: `get_tips`, `aspirate`, `dispense`, `mix`, `drop_tips`, and
  `move_fca_safe`.
- Mn workflow: `plan_mn_dropcasting` and `execute_mn_dropcasting`.
- Physical interlock: `arm_physical_hardware`.

All command-producing tools require a connected backend and an open API
channel. Calls are serialized with an asynchronous lock so two agent requests
cannot issue simultaneous robot commands.

## Windows installation

On the computer with FluentControl and VisionX:

```powershell
py -m pip install -e ".[visionx,mcp]"
```

Use Python 3.10 or newer for the MCP process. Core PyFluent functionality can
still be used with the broader Python versions declared by the package.

Start the server over standard input/output:

```powershell
pyfluent-mcp
```

An MCP client can launch the same server with this command configuration:

```json
{
  "mcpServers": {
    "tecan-pyfluent": {
      "command": "py",
      "args": ["-m", "pyfluent.mcp_server"]
    }
  }
}
```

The process must run in the Python environment where PyFluent, `mcp`,
`pythonnet`, and `comtypes` are installed.

## Safety model

Simulation is the default. Physical connection requires both controls below:

1. The operator starts the MCP host process with
   `PYFLUENT_ALLOW_HARDWARE=1`.
2. After inspecting the deck, the operator supplies the exact phrase
   `I CONFIRM THE TECAN DECK IS SAFE` to `arm_physical_hardware`.

The agent must never infer the confirmation. Arming is cleared on disconnect.
The controller also rejects empty labware names, invalid 96-well positions,
duplicate or out-of-range FCA tips, mismatched vector lengths, volumes outside
0–200 µL, and mixing outside 1–20 cycles.

This software interlock is supplementary. FluentControl collision checking,
labware definitions, liquid classes, deck inspection, emergency-stop access,
and trained operator supervision remain mandatory.

## Mn agent workflow

The included workflow starts an MCP server as a child process:

```powershell
py examples\mn_dropcasting_agent.py
```

That command defaults to FluentControl simulation. The workflow:

1. Calls `plan_mn_dropcasting` and prints the validated plan.
2. Requires the operator to type `RUN`.
3. Connects to VisionX in simulation mode.
4. Opens the named FluentControl API method.
5. Calls `execute_mn_dropcasting`.
6. Disconnects even if execution fails.

Physical mode is intentionally explicit:

```powershell
$env:PYFLUENT_ALLOW_HARDWARE = "1"
py examples\mn_dropcasting_agent.py --hardware
```

Before either mode, replace the example worktable names and liquid classes
with exact, validated FluentControl values.

## Recommended validation sequence

1. Run unit tests on any development computer.
2. Review the 96-well formulation plan and required stock volumes.
3. Run the agent workflow in FluentControl simulation.
4. Perform a water-only plate test using the production labware definitions.
5. Measure gravimetric or photometric transfer performance across the volume
   range, especially 1–12.5 µL Mn additions.
6. Validate mixing recovery and absence of carryover.
7. Only then enable supervised physical execution with experimental reagents.

The MCP protocol is local stdio by design. Do not expose unrestricted robot
control over a network without authentication, authorization, audit logging,
and an equivalent local operator interlock.
