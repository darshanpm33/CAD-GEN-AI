"""Engineering material density presets and DIN 6885 advisory keyway lookup (reference only)."""

from __future__ import annotations

from typing import Dict, Optional, Tuple

MATERIALS_G_PER_CM3: Dict[str, float] = {
    "Mild Steel (AISI 1018)": 7.87,
    "Stainless Steel (304)": 8.00,
    "Aluminum (6061-T6)": 2.70,
    "Brass (C360 Free-Machining)": 8.50,
    "Nylon 6/6": 1.14,
    "ABS Prototype": 1.05,
}


def estimate_mass(volume_mm3: float, material_name: str) -> Tuple[float, float]:
    """Compute estimated mass (grams, kilograms) from CAD solid volume in mm³.

    Note: Uses nominal handbook material density; actual mass depends on alloy batch and tolerances.
    """
    density_g_cm3 = MATERIALS_G_PER_CM3.get(material_name, 7.87)
    volume_cm3 = volume_mm3 / 1000.0
    mass_g = volume_cm3 * density_g_cm3
    return round(mass_g, 2), round(mass_g / 1000.0, 4)


# DIN 6885-1 Parallel Key reference: (d_min_excl, d_max_incl, b_width, h_height, t1_shaft_depth)
_DIN_6885_TABLE = [
    (6.0, 8.0, 2.0, 2.0, 1.2),
    (8.0, 10.0, 3.0, 3.0, 1.8),
    (10.0, 12.0, 4.0, 4.0, 2.5),
    (12.0, 17.0, 5.0, 5.0, 3.0),
    (17.0, 22.0, 6.0, 6.0, 3.5),
    (22.0, 30.0, 8.0, 7.0, 4.0),
    (30.0, 38.0, 10.0, 8.0, 5.0),
    (38.0, 44.0, 12.0, 8.0, 5.0),
    (44.0, 50.0, 14.0, 9.0, 5.5),
    (50.0, 58.0, 16.0, 10.0, 6.0),
    (58.0, 65.0, 18.0, 11.0, 7.0),
    (65.0, 75.0, 20.0, 12.0, 7.5),
]


def get_din6885_advisory(diameter_mm: Optional[float]) -> Optional[str]:
    """Return an advisory DIN 6885-1 keyway reference string (never auto-fills parameters)."""
    if diameter_mm is None or diameter_mm <= 0:
        return None
    if diameter_mm < 6.0 or diameter_mm > 75.0:
        return (
            f"Advisory DIN 6885-1 note: Ø{diameter_mm:g} mm is outside the built-in 6–75 mm shaft table. "
            "Consult a full DIN 6885 handbook for keyway dimensions."
        )
    for d_min, d_max, b, h, t1 in _DIN_6885_TABLE:
        if (d_min == 6.0 and 6.0 <= diameter_mm <= d_max) or (d_min < diameter_mm <= d_max):
            return (
                f"Advisory DIN 6885-1 reference for Ø{diameter_mm:g} mm shaft: "
                f"typical parallel key {b:g}×{h:g} mm → shaft keyway width = {b:g} mm, "
                f"shaft keyway depth (t1) ≈ {t1:g} mm. (Advisory reference only — enter your exact values.)"
            )
    return None
