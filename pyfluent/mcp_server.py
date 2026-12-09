"""MCP server exposing guarded direct-control tools for Tecan PyFluent.

Run with ``pyfluent-mcp`` or ``python -m pyfluent.mcp_server`` on the Windows
computer that has FluentControl, VisionX, and the optional dependencies.
"""

from typing import List

try:
    from mcp.server.fastmcp import FastMCP
except ImportError as exc:  # pragma: no cover - depends on optional package
    raise ImportError(
        "The MCP SDK is required. Install PyFluent with: pip install -e .[mcp]"
    ) from exc

from .agent_controller import AgenticFluentController
from .constants import DEFAULT_FCA_WASTE, DEFAULT_LIQUID_CLASS
from .mn_dropcasting import MnDropcastingConfig, execute_plan, validate_plan


mcp = FastMCP("Tecan PyFluent")
controller = AgenticFluentController()


@mcp.tool()
def get_status() -> dict:
    """Return connection, simulation, API-channel, and safety-interlock state."""
    return controller.status()


@mcp.tool()
def arm_physical_hardware(confirmation: str) -> dict:
    """Arm physical control after the operator completed the deck checklist.

    The robot process must also have PYFLUENT_ALLOW_HARDWARE=1. Obtain the
    exact confirmation phrase from the local server documentation; an agent
    must never invent or submit it without a human operator.
    """
    return controller.arm_hardware(confirmation)


@mcp.tool()
async def connect(simulation_mode: bool = True) -> dict:
    """Connect to VisionX. Simulation is the safe default."""
    return await controller.connect(simulation_mode=simulation_mode)


@mcp.tool()
async def open_api_channel(method_name: str, timeout_seconds: int = 60) -> dict:
    """Start a FluentControl method and wait for its API Channel action."""
    return await controller.open_api_channel(method_name, timeout_seconds)


@mcp.tool()
async def get_tips(tip_indices: List[int]) -> dict:
    """Load disposable FCA tips, using indices 0 through 7."""
    return await controller.get_tips(tip_indices)


@mcp.tool()
async def aspirate(
    volumes_ul: List[float],
    labware: str,
    wells: List[str],
    tip_indices: List[int],
    liquid_class: str = DEFAULT_LIQUID_CLASS,
) -> dict:
    """Aspirate validated FCA volumes from named 96-well positions."""
    return await controller.aspirate(
        volumes_ul, labware, wells, tip_indices, liquid_class
    )


@mcp.tool()
async def dispense(
    volumes_ul: List[float],
    labware: str,
    wells: List[str],
    tip_indices: List[int],
    liquid_class: str = DEFAULT_LIQUID_CLASS,
) -> dict:
    """Dispense validated FCA volumes to named 96-well positions."""
    return await controller.dispense(
        volumes_ul, labware, wells, tip_indices, liquid_class
    )


@mcp.tool()
async def mix(
    labware: str,
    wells: List[str],
    volume_ul: float,
    cycles: int,
    tip_indices: List[int],
    liquid_class: str = DEFAULT_LIQUID_CLASS,
) -> dict:
    """Mix wells by repeated direct aspirate/dispense commands."""
    return await controller.mix(
        labware, wells, volume_ul, cycles, tip_indices, liquid_class
    )


@mcp.tool()
async def drop_tips(
    tip_indices: List[int], waste_labware: str = DEFAULT_FCA_WASTE
) -> dict:
    """Drop selected FCA tips into the configured waste location."""
    return await controller.drop_tips(tip_indices, waste_labware)


@mcp.tool()
async def move_fca_safe() -> dict:
    """Move the FCA to its safe position."""
    return await controller.move_fca_safe()


@mcp.tool()
async def disconnect() -> dict:
    """Stop the backend connection and clear the active session."""
    return await controller.disconnect()


def _mn_config(
    method_name: str,
    destination_plate: str,
    tube_rack: str,
    tip_waste: str,
    host_liquid_class: str,
    mn_liquid_class: str,
    mix_liquid_class: str,
    mix_volume_ul: float,
    mix_cycles: int,
) -> MnDropcastingConfig:
    return MnDropcastingConfig(
        method_name=method_name,
        destination_plate=destination_plate,
        tube_rack=tube_rack,
        tip_waste=tip_waste,
        host_liquid_class=host_liquid_class,
        mn_liquid_class=mn_liquid_class,
        mix_liquid_class=mix_liquid_class,
        mix_volume_ul=mix_volume_ul,
        mix_cycles=mix_cycles,
    )


@mcp.tool()
def plan_mn_dropcasting(
    method_name: str = "Mn Doping API",
    destination_plate: str = "Mn Doping Plate",
    tube_rack: str = "15 mL Tube Rack",
    tip_waste: str = DEFAULT_FCA_WASTE,
    host_liquid_class: str = "Water Free Single",
    mn_liquid_class: str = "Water Free Single",
    mix_liquid_class: str = "Water Free Single",
    mix_volume_ul: float = 40.0,
    mix_cycles: int = 3,
) -> dict:
    """Validate and summarize the fixed 96-well Mn dropcasting plan.

    This tool performs no robot motion and should always be called before the
    execution tool.
    """
    return validate_plan(
        _mn_config(
            method_name,
            destination_plate,
            tube_rack,
            tip_waste,
            host_liquid_class,
            mn_liquid_class,
            mix_liquid_class,
            mix_volume_ul,
            mix_cycles,
        )
    )


@mcp.tool()
async def execute_mn_dropcasting(
    destination_plate: str = "Mn Doping Plate",
    tube_rack: str = "15 mL Tube Rack",
    tip_waste: str = DEFAULT_FCA_WASTE,
    host_liquid_class: str = "Water Free Single",
    mn_liquid_class: str = "Water Free Single",
    mix_liquid_class: str = "Water Free Single",
    mix_volume_ul: float = 40.0,
    mix_cycles: int = 3,
) -> dict:
    """Execute the validated Mn plan after connect and open_api_channel.

    Physical execution is rejected unless the server's hardware interlock was
    explicitly armed by a human operator.
    """
    config = MnDropcastingConfig(
        method_name=controller.state.method_name or "",
        destination_plate=destination_plate,
        tube_rack=tube_rack,
        tip_waste=tip_waste,
        host_liquid_class=host_liquid_class,
        mn_liquid_class=mn_liquid_class,
        mix_liquid_class=mix_liquid_class,
        mix_volume_ul=mix_volume_ul,
        mix_cycles=mix_cycles,
    )
    return await execute_plan(controller, config)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
