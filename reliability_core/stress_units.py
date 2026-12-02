"""Stress labels and conversions, independent of the selected ALT relationship."""

from collections.abc import Mapping

import numpy as np
from numpy.typing import ArrayLike, NDArray

CUSTOM = "Other (positive)"
TEMPERATURE_UNITS = ("°C", "K", "°F")
STRESS_TYPES = {
    "Temperature": ["°C", "K", "°F"],
    "Humidity": ["%RH", "RH fraction"],
    "Voltage": ["V", "mV", "kV"],
    "Current": ["A", "mA"],
    "Current density": ["A/cm²", "A/mm²", "A/m²"],
    "Power": ["W", "mW", "kW"],
    "Pressure": ["kPa", "Pa", "MPa", "bar", "psi"],
    "Force / load": ["N", "kN", "lbf"],
    "Mechanical stress": ["MPa", "GPa", "ksi"],
    "Custom": [CUSTOM],
}
# SI definitions and NIST SP 811, Appendix B.8. One inch is exactly 0.0254 m.
# https://www.nist.gov/pml/special-publication-811/nist-guide-si-appendix-b-conversion-factors/nist-guide-si-appendix-b8
LBF = 4.4482216152605
SCALES = {
    "°C": 1.0,
    "K": 1.0,
    "°F": 5 / 9,
    "%RH": 0.01,
    "RH fraction": 1.0,
    "A/cm²": 1e4,
    "A/mm²": 1e6,
    "A/m²": 1.0,
    "V": 1.0,
    "mV": 0.001,
    "kV": 1000.0,
    "A": 1.0,
    "mA": 0.001,
    "W": 1.0,
    "mW": 0.001,
    "kW": 1000.0,
    "Pa": 1.0,
    "kPa": 1000.0,
    "MPa": 1e6,
    "GPa": 1e9,
    "bar": 1e5,
    "psi": LBF / 0.0254**2,
    "ksi": 1000 * LBF / 0.0254**2,
    "N": 1.0,
    "kN": 1000.0,
    "lbf": LBF,
    CUSTOM: 1.0,
}
OFFSETS = {"°C": 273.15, "°F": 273.15 - 32 * 5 / 9}
STRESS_UNITS = list(SCALES)


def infer_type(unit: str) -> str:
    return next((kind for kind, units in STRESS_TYPES.items() if unit in units), "Custom")


def convert_stress(values: ArrayLike, source: str, target: str) -> NDArray[np.float64]:
    if not any(source in units and target in units for units in STRESS_TYPES.values()):
        raise ValueError("Choose units for the same stress type.")
    array = np.asarray(values, dtype=float)
    return (array * SCALES[source] + OFFSETS.get(source, 0) - OFFSETS.get(target, 0)) / SCALES[
        target
    ]


def unit_label(settings: Mapping[str, str], second: bool = False) -> str:
    suffix = "2" if second else ""
    unit = settings["stress_unit" + suffix]
    return (
        (settings.get("stress_custom_unit" + suffix, "").strip() or CUSTOM)
        if unit == CUSTOM
        else unit
    )


def stress_label(settings: Mapping[str, str], second: bool = False) -> str:
    suffix = "2" if second else ""
    name = settings.get("stress_name" + suffix, "Stress").strip() or "Stress"
    unit = unit_label(settings, second)
    return name if unit == CUSTOM else f"{name} ({unit})"
