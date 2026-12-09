"""MnBr2 dropcasting formulation plan and direct PyFluent execution."""

from dataclasses import asdict, dataclass
from typing import Dict, Iterator, List

from .agent_controller import AgenticFluentController
from .constants import DEFAULT_FCA_WASTE


HOST_VOLUMES_UL = (
    50, 49, 48, 47.5, 47, 46.5, 46, 45.5, 45, 44.5, 44, 43.5,
    43, 42.5, 42, 41.5, 41, 40.5, 40, 39.5, 39, 38.5, 38, 37.5,
)
MN_VOLUMES_UL = tuple(50.0 - value for value in HOST_VOLUMES_UL)
ROWS = "ABCDEFGH"
HOST_SOURCE_BY_ROW = {
    "A": "A1", "B": "A1", "C": "B1", "D": "B1",
    "E": "C1", "F": "C1", "G": "A2", "H": "A2",
}
MN_SOURCE_BY_ROW = {
    "A": "B2", "B": "B2", "C": "C2", "D": "C2",
    "E": "A3", "F": "A3", "G": "B3", "H": "B3",
}


@dataclass(frozen=True)
class MnDropcastingConfig:
    method_name: str = "Mn Doping API"
    destination_plate: str = "Mn Doping Plate"
    tube_rack: str = "15 mL Tube Rack"
    tip_waste: str = DEFAULT_FCA_WASTE
    host_liquid_class: str = "Water Free Single"
    mn_liquid_class: str = "Water Free Single"
    mix_liquid_class: str = "Water Free Single"
    mix_volume_ul: float = 40.0
    mix_cycles: int = 3


@dataclass(frozen=True)
class Formulation:
    well: str
    host_volume_ul: float
    mn_volume_ul: float


def formulations() -> Iterator[Formulation]:
    for row_index, row in enumerate(ROWS):
        start = 0 if row_index % 2 == 0 else 12
        for column in range(1, 13):
            index = start + column - 1
            yield Formulation(
                f"{row}{column}", HOST_VOLUMES_UL[index], MN_VOLUMES_UL[index]
            )


def validate_plan(config: MnDropcastingConfig) -> Dict[str, object]:
    items = list(formulations())
    errors: List[str] = []
    if len(items) != 96:
        errors.append("The formulation plan must contain 96 wells.")
    if any(abs(item.host_volume_ul + item.mn_volume_ul - 50.0) > 1e-9 for item in items):
        errors.append("Every well must total 50 uL.")
    if not 0 < config.mix_volume_ul < 50:
        errors.append("Mix volume must be greater than 0 and below 50 uL.")
    if not 1 <= config.mix_cycles <= 20:
        errors.append("Mix cycles must be between 1 and 20.")

    source_totals: Dict[str, float] = {}
    for item in items:
        host_key = f"host:{HOST_SOURCE_BY_ROW[item.well[0]]}"
        mn_key = f"mn:{MN_SOURCE_BY_ROW[item.well[0]]}"
        source_totals[host_key] = source_totals.get(host_key, 0.0) + item.host_volume_ul
        source_totals[mn_key] = source_totals.get(mn_key, 0.0) + item.mn_volume_ul

    return {
        "valid": not errors,
        "errors": errors,
        "config": asdict(config),
        "well_count": len(items),
        "final_volume_ul": 50.0,
        "source_totals_ul_excluding_dead_volume": source_totals,
        "fresh_single_tips": 8,
        "fresh_eight_tip_columns": 12,
    }


async def execute_plan(
    controller: AgenticFluentController,
    config: MnDropcastingConfig,
) -> Dict[str, object]:
    validation = validate_plan(config)
    if not validation["valid"]:
        raise ValueError(f"Invalid Mn dropcasting plan: {validation['errors']}")

    items = tuple(formulations())
    for source_map, attribute, liquid_class in (
        (HOST_SOURCE_BY_ROW, "host_volume_ul", config.host_liquid_class),
        (MN_SOURCE_BY_ROW, "mn_volume_ul", config.mn_liquid_class),
    ):
        for row_pair in ("AB", "CD", "EF", "GH"):
            await controller.get_tips([0])
            try:
                for item in items:
                    if item.well[0] not in row_pair:
                        continue
                    volume = getattr(item, attribute)
                    if volume <= 0:
                        continue
                    source_well = source_map[item.well[0]]
                    await controller.aspirate(
                        [volume], config.tube_rack, [source_well], [0], liquid_class
                    )
                    await controller.dispense(
                        [volume], config.destination_plate, [item.well], [0], liquid_class
                    )
            finally:
                await controller.drop_tips([0], config.tip_waste)

    for column in range(1, 13):
        wells = [f"{row}{column}" for row in ROWS]
        tips = list(range(8))
        await controller.get_tips(tips)
        try:
            await controller.mix(
                config.destination_plate,
                wells,
                config.mix_volume_ul,
                config.mix_cycles,
                tips,
                config.mix_liquid_class,
            )
        finally:
            await controller.drop_tips(tips, config.tip_waste)

    await controller.move_fca_safe()
    return {
        "ok": True,
        "message": "Mn dropcasting preparation completed",
        "validation": validation,
        "controller": controller.status(),
    }
