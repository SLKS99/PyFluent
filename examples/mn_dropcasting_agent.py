#!/usr/bin/env python3
"""A small guarded MCP workflow for the Mn dropcasting protocol.

The workflow behaves like a constrained laboratory agent: it asks the MCP
server to plan and validate, pauses for operator approval, opens the robot
session, executes the approved plan, and always disconnects in a ``finally``
block. It intentionally does not let a language model invent pipetting steps.
"""

import argparse
import asyncio
import os
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from pyfluent.agent_controller import HARDWARE_CONFIRMATION


def tool_arguments(args: argparse.Namespace) -> dict:
    return {
        "destination_plate": args.destination_plate,
        "tube_rack": args.tube_rack,
        "host_liquid_class": args.host_liquid_class,
        "mn_liquid_class": args.mn_liquid_class,
        "mix_liquid_class": args.mix_liquid_class,
        "mix_volume_ul": args.mix_volume_ul,
        "mix_cycles": args.mix_cycles,
    }


async def run(args: argparse.Namespace) -> None:
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "pyfluent.mcp_server"],
        env=os.environ.copy(),
    )
    async with stdio_client(server) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            plan_args = {"method_name": args.method, **tool_arguments(args)}
            plan = await session.call_tool("plan_mn_dropcasting", plan_args)
            print("Validated plan:")
            print(plan)

            approval = input("Type RUN to approve this exact plan: ").strip()
            if approval != "RUN":
                raise SystemExit("Execution cancelled by operator.")

            connected = False
            try:
                if args.hardware:
                    phrase = input(
                        "Physical mode requested. Enter the local hardware "
                        "confirmation phrase: "
                    )
                    if phrase != HARDWARE_CONFIRMATION:
                        raise SystemExit("Hardware confirmation did not match.")
                    await session.call_tool(
                        "arm_physical_hardware", {"confirmation": phrase}
                    )

                await session.call_tool(
                    "connect", {"simulation_mode": not args.hardware}
                )
                connected = True
                await session.call_tool(
                    "open_api_channel",
                    {"method_name": args.method, "timeout_seconds": 60},
                )
                result = await session.call_tool(
                    "execute_mn_dropcasting", tool_arguments(args)
                )
                print(result)
            finally:
                if connected:
                    await session.call_tool("disconnect", {})


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method", default="Mn Doping API")
    parser.add_argument("--destination-plate", default="Mn Doping Plate")
    parser.add_argument("--tube-rack", default="15 mL Tube Rack")
    parser.add_argument("--host-liquid-class", default="Water Free Single")
    parser.add_argument("--mn-liquid-class", default="Water Free Single")
    parser.add_argument("--mix-liquid-class", default="Water Free Single")
    parser.add_argument("--mix-volume-ul", type=float, default=40.0)
    parser.add_argument("--mix-cycles", type=int, default=3)
    parser.add_argument(
        "--hardware",
        action="store_true",
        help="Use physical hardware; the default is FluentControl simulation.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    asyncio.run(run(parse_args()))
