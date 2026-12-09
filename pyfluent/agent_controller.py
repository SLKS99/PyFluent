"""Safety-oriented controller for agentic PyFluent workflows.

The controller wraps :class:`FluentVisionX` with explicit lifecycle state,
input validation, serialized commands, and a two-part hardware interlock.
It contains no MCP dependency, which makes it straightforward to test.
"""

import asyncio
import os
from dataclasses import asdict, dataclass
from typing import Callable, Dict, List, Optional, Sequence

from .backends.fluent_visionx import FluentVisionX
from .constants import DEFAULT_FCA_WASTE, DEFAULT_LIQUID_CLASS
from .protocol import well_name_to_offset


HARDWARE_ENV_VAR = "PYFLUENT_ALLOW_HARDWARE"
HARDWARE_CONFIRMATION = "I CONFIRM THE TECAN DECK IS SAFE"
MAX_FCA_VOLUME_UL = 200.0


@dataclass
class ControllerState:
    connected: bool = False
    simulation_mode: bool = True
    channel_open: bool = False
    hardware_armed: bool = False
    method_name: Optional[str] = None
    command_count: int = 0
    last_command: Optional[str] = None


class AgenticFluentController:
    """Validated, serialized access to direct PyFluent commands."""

    def __init__(
        self,
        backend_factory: Callable[..., FluentVisionX] = FluentVisionX,
    ) -> None:
        self._backend_factory = backend_factory
        self._backend: Optional[FluentVisionX] = None
        # FastMCP imports this controller before its event loop exists on
        # Python 3.9, so create the loop-bound lock on first async use.
        self._lock: Optional[asyncio.Lock] = None
        self.state = ControllerState()

    def status(self) -> Dict[str, object]:
        result = asdict(self.state)
        result["hardware_environment_enabled"] = (
            os.getenv(HARDWARE_ENV_VAR, "").strip() == "1"
        )
        return result

    def arm_hardware(self, confirmation: str) -> Dict[str, object]:
        if os.getenv(HARDWARE_ENV_VAR, "").strip() != "1":
            raise PermissionError(
                f"Hardware is disabled. Set {HARDWARE_ENV_VAR}=1 on the robot PC "
                "only after completing the physical safety checklist."
            )
        if confirmation != HARDWARE_CONFIRMATION:
            raise PermissionError("The hardware confirmation phrase did not match.")
        self.state.hardware_armed = True
        return self.status()

    async def connect(self, simulation_mode: bool = True) -> Dict[str, object]:
        async with self._get_lock():
            if self.state.connected:
                raise RuntimeError("The controller is already connected.")
            if not simulation_mode and not self.state.hardware_armed:
                raise PermissionError("Arm hardware before connecting in physical mode.")
            self._backend = self._backend_factory(simulation_mode=simulation_mode)
            await self._backend.setup()
            self.state.connected = True
            self.state.simulation_mode = simulation_mode
            self._record("connect")
            return self.status()

    async def open_api_channel(
        self, method_name: str, timeout_seconds: int = 60
    ) -> Dict[str, object]:
        self._require_connected()
        if not method_name.strip():
            raise ValueError("method_name cannot be empty")
        if not 1 <= timeout_seconds <= 300:
            raise ValueError("timeout_seconds must be between 1 and 300")
        async with self._get_lock():
            backend = self._require_backend()
            await backend.run_method(method_name.strip())
            opened = await backend.wait_for_channel(timeout=timeout_seconds)
            if not opened:
                raise TimeoutError(
                    f"API channel did not open within {timeout_seconds} seconds"
                )
            self.state.channel_open = True
            self.state.method_name = method_name.strip()
            self._record("open_api_channel")
            return self.status()

    async def get_tips(self, tip_indices: Sequence[int]) -> Dict[str, object]:
        tips = self._validate_tip_indices(tip_indices)
        async with self._get_lock():
            self._require_ready().get_tips(tip_indices=tips)
            self._record("get_tips")
            return {"ok": True, "tip_indices": tips}

    async def drop_tips(
        self,
        tip_indices: Sequence[int],
        waste_labware: str = DEFAULT_FCA_WASTE,
    ) -> Dict[str, object]:
        tips = self._validate_tip_indices(tip_indices)
        self._validate_name(waste_labware, "waste_labware")
        async with self._get_lock():
            self._require_ready().drop_tips_to_location(
                waste_labware, tip_indices=tips
            )
            self._record("drop_tips")
            return {"ok": True, "tip_indices": tips, "waste": waste_labware}

    async def aspirate(
        self,
        volumes_ul: Sequence[float],
        labware: str,
        wells: Sequence[str],
        tip_indices: Sequence[int],
        liquid_class: str = DEFAULT_LIQUID_CLASS,
    ) -> Dict[str, object]:
        return await self._pipette(
            "aspirate", volumes_ul, labware, wells, tip_indices, liquid_class
        )

    async def dispense(
        self,
        volumes_ul: Sequence[float],
        labware: str,
        wells: Sequence[str],
        tip_indices: Sequence[int],
        liquid_class: str = DEFAULT_LIQUID_CLASS,
    ) -> Dict[str, object]:
        return await self._pipette(
            "dispense", volumes_ul, labware, wells, tip_indices, liquid_class
        )

    async def mix(
        self,
        labware: str,
        wells: Sequence[str],
        volume_ul: float,
        cycles: int,
        tip_indices: Sequence[int],
        liquid_class: str = DEFAULT_LIQUID_CLASS,
    ) -> Dict[str, object]:
        if not 1 <= cycles <= 20:
            raise ValueError("cycles must be between 1 and 20")
        for _ in range(cycles):
            await self.aspirate(
                [volume_ul] * len(wells),
                labware,
                wells,
                tip_indices,
                liquid_class,
            )
            await self.dispense(
                [volume_ul] * len(wells),
                labware,
                wells,
                tip_indices,
                liquid_class,
            )
        return {"ok": True, "wells": list(wells), "cycles": cycles}

    async def move_fca_safe(self) -> Dict[str, object]:
        async with self._get_lock():
            self._require_ready().fca_move_to_safe_position()
            self._record("move_fca_safe")
            return {"ok": True}

    async def disconnect(self) -> Dict[str, object]:
        async with self._get_lock():
            try:
                if self._backend is not None and self.state.connected:
                    await self._backend.stop()
            finally:
                self._backend = None
                self.state = ControllerState()
            return self.status()

    async def _pipette(
        self,
        operation: str,
        volumes_ul: Sequence[float],
        labware: str,
        wells: Sequence[str],
        tip_indices: Sequence[int],
        liquid_class: str,
    ) -> Dict[str, object]:
        volumes = self._validate_volumes(volumes_ul)
        tips = self._validate_tip_indices(tip_indices)
        well_names = self._validate_wells(wells)
        self._validate_name(labware, "labware")
        self._validate_name(liquid_class, "liquid_class")
        if not (len(volumes) == len(well_names) == len(tips)):
            raise ValueError(
                "volumes_ul, wells, and tip_indices must have equal lengths"
            )
        offsets = [well_name_to_offset(well) for well in well_names]
        async with self._get_lock():
            backend = self._require_ready()
            command = getattr(backend, f"{operation}_volume")
            command(
                volumes=volumes,
                labware=labware,
                liquid_class=liquid_class,
                well_offsets=offsets,
                tip_indices=tips,
            )
            self._record(operation)
            return {
                "ok": True,
                "operation": operation,
                "volumes_ul": volumes,
                "labware": labware,
                "wells": well_names,
                "tip_indices": tips,
            }

    def _require_backend(self) -> FluentVisionX:
        if self._backend is None:
            raise RuntimeError("No backend is connected.")
        return self._backend

    def _get_lock(self) -> asyncio.Lock:
        if self._lock is None:
            self._lock = asyncio.Lock()
        return self._lock

    def _require_connected(self) -> None:
        if not self.state.connected:
            raise RuntimeError("Connect to Fluent before using this command.")

    def _require_ready(self) -> FluentVisionX:
        self._require_connected()
        if not self.state.channel_open:
            raise RuntimeError("Open a FluentControl API channel first.")
        if not self.state.simulation_mode and not self.state.hardware_armed:
            raise PermissionError("Physical hardware is not armed.")
        return self._require_backend()

    def _record(self, command: str) -> None:
        self.state.command_count += 1
        self.state.last_command = command

    @staticmethod
    def _validate_name(value: str, field: str) -> None:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} cannot be empty")

    @staticmethod
    def _validate_tip_indices(values: Sequence[int]) -> List[int]:
        tips = list(values)
        if not tips or len(tips) > 8 or len(set(tips)) != len(tips):
            raise ValueError("tip_indices must contain 1-8 unique FCA indices")
        if any(not isinstance(tip, int) or tip < 0 or tip > 7 for tip in tips):
            raise ValueError("FCA tip indices must be integers from 0 through 7")
        return tips

    @staticmethod
    def _validate_volumes(values: Sequence[float]) -> List[float]:
        volumes = [float(value) for value in values]
        if not volumes:
            raise ValueError("At least one volume is required")
        if any(volume <= 0 or volume > MAX_FCA_VOLUME_UL for volume in volumes):
            raise ValueError(
                f"Each volume must be greater than 0 and at most {MAX_FCA_VOLUME_UL} uL"
            )
        return volumes

    @staticmethod
    def _validate_wells(values: Sequence[str]) -> List[str]:
        wells = [str(value).upper().strip() for value in values]
        if not wells:
            raise ValueError("At least one well is required")
        for well in wells:
            if len(well) < 2 or well[0] not in "ABCDEFGH":
                raise ValueError(f"Invalid 96-well position: {well}")
            try:
                column = int(well[1:])
            except ValueError as exc:
                raise ValueError(f"Invalid 96-well position: {well}") from exc
            if not 1 <= column <= 12:
                raise ValueError(f"Invalid 96-well position: {well}")
        return wells
