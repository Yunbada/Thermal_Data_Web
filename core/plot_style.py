from __future__ import annotations

import colorsys

# High-contrast qualitative sequence used for DATASETS.
# Adjacent entries are deliberately far apart in hue/luminance so loading many
# experimental files still keeps Dataset identity easy to read.
DISTINCT_DATASET_COLORS: tuple[str, ...] = (
    "#0072B2",  # blue
    "#D55E00",  # vermillion
    "#CC79A7",  # magenta
    "#009E73",  # bluish green
    "#E69F00",  # orange
    "#332288",  # indigo
    "#56B4E9",  # sky blue
    "#882255",  # wine
    "#44AA99",  # teal
    "#AA4499",  # purple
    "#999933",  # olive
    "#CC6677",  # rose
    "#117733",  # dark green
    "#88CCEE",  # cyan
    "#661100",  # brown
    "#DDCC77",  # sand
    "#4477AA",  # muted blue
    "#EE6677",  # coral
    "#228833",  # forest
    "#AA4466",  # mauve
    "#66CCEE",  # bright cyan
    "#CCBB44",  # mustard
    "#6699CC",  # steel blue
    "#EE99AA",  # pink
)

# Backward-compatible alias.  v0.7.4 uses Dataset colors and Variable line
# patterns, but older saved metadata may still refer to variable colors.
DISTINCT_VARIABLE_COLORS = DISTINCT_DATASET_COLORS

# Custom QPen dash patterns used for VARIABLES. None means solid.  Keeping this
# in core avoids Qt imports and lets all GUI pages share one stable rule.
VARIABLE_DASH_PATTERNS: tuple[tuple[float, ...] | None, ...] = (
    None,                          # Variable 1: solid
    (7.0, 3.0),                    # Variable 2: long dash
    (1.5, 2.5),                    # Variable 3: dotted
    (7.0, 2.5, 1.5, 2.5),         # Variable 4: dash-dot
    (9.0, 2.5, 1.5, 2.5, 1.5, 2.5),
    (3.0, 2.0),                    # Variable 6: short dash
    (11.0, 3.0),                   # Variable 7: extra-long dash
    (5.0, 2.0, 1.0, 2.0),         # Variable 8: compact dash-dot
)

# Legacy alias retained so older imports/tests do not break. New plotting code
# should call variable_dash_pattern().
DATASET_DASH_PATTERNS = VARIABLE_DASH_PATTERNS


def distinct_dataset_color(index: int) -> str:
    """Return a stable, high-contrast color for an arbitrary Dataset index."""
    index = max(0, int(index))
    if index < len(DISTINCT_DATASET_COLORS):
        return DISTINCT_DATASET_COLORS[index]

    extra = index - len(DISTINCT_DATASET_COLORS)
    hue = (0.11 + extra * 0.618033988749895) % 1.0
    saturation = 0.76 if extra % 2 == 0 else 0.60
    value_cycle = (0.84, 0.70, 0.94)
    value = value_cycle[(extra // 2) % len(value_cycle)]
    red, green, blue = colorsys.hsv_to_rgb(hue, saturation, value)
    return "#{:02X}{:02X}{:02X}".format(
        round(red * 255), round(green * 255), round(blue * 255)
    )


def distinct_variable_color(index: int) -> str:
    """Compatibility wrapper for older code paths."""
    return distinct_dataset_color(index)


def variable_dash_pattern(index: int) -> tuple[float, ...] | None:
    """Return a stable dash pattern used to distinguish variables."""
    index = max(0, int(index))
    return VARIABLE_DASH_PATTERNS[index % len(VARIABLE_DASH_PATTERNS)]


def dataset_dash_pattern(index: int) -> tuple[float, ...] | None:
    """Legacy compatibility wrapper; new code should use variable_dash_pattern."""
    return variable_dash_pattern(index)
