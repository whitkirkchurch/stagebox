"""Canonical mixer choices and colours for the dashboard, workspace and RGB script."""

CYCLE_COLOURS = {
    "red": "#ff0000",
    "orange": "#ff8800",
    "yellow": "#ffff00",
    "lime": "#88ff00",
    "green": "#00ff00",
    "cyan": "#00ffff",
    "blue": "#0000ff",
    "purple": "#8800ff",
    "magenta": "#ff00ff",
    "pink": "#ff88cc",
    "warmWhite": "#ffd8a8",
    "white": "#ffffff",
}
CYCLE_PALETTES = {
    "Rainbow": tuple(CYCLE_COLOURS),
    "RGB": ("red", "green", "blue"),
    # Keep the existing cue identifier for workspace and configuration compatibility.
    "Spooky": ("red", "green", "warmWhite"),
}

CYCLE_CHOICES = {
    "palette": tuple(CYCLE_PALETTES),
    "order": ("Sequence", "Random"),
    "layout": ("Together", "Mixed"),
    "transition": ("Fade", "Snap"),
    "speed": ("Slow", "Fast"),
}
