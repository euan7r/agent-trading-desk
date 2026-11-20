"""Small candlestick PNGs for the calibration report.

Pillow only, which arrives with Streamlit; if it is missing the report is written without
pictures rather than failing. These are the same windows Euan labelled, drawn the same way
round, with the level the detector broke (when it found one) as a dashed line.
"""

from __future__ import annotations

from pathlib import Path

from agent_desk.schemas import Candle

WIDTH, HEIGHT = 560, 300
PAD = 6
UP, DOWN = (22, 163, 74), (220, 38, 38)
GRID, LEVEL, EDGE = (229, 231, 235), (37, 99, 235), (156, 163, 175)


def available() -> bool:
    try:
        import PIL  # noqa: F401
    except ImportError:
        return False
    return True


def draw(candles: list[Candle], path: Path, level: float | None = None, pole_start: int | None = None,
         pole_end: int | None = None,
         marks: list[tuple[float, tuple[int, int, int], str]] | None = None) -> Path | None:
    """One window as a PNG, oldest bar left, trigger bar at the right edge."""
    if not available():
        return None
    from PIL import Image, ImageDraw

    high = max(c.high for c in candles)
    low = min(c.low for c in candles)
    span = high - low or 1.0
    high, low = high + span * 0.04, low - span * 0.04
    span = high - low

    def y(price: float) -> float:
        return PAD + (high - price) / span * (HEIGHT - 2 * PAD)

    step = (WIDTH - 2 * PAD) / len(candles)
    body = max(1.0, step * 0.62)

    image = Image.new("RGB", (WIDTH, HEIGHT), "white")
    pen = ImageDraw.Draw(image)
    if pole_start is not None and pole_end is not None:  # a pale band behind the pole
        pen.rectangle([PAD + pole_start * step, PAD, PAD + (pole_end + 1) * step, HEIGHT - PAD], fill=(243, 244, 246))
    for price, colour, style in [(level, LEVEL, "dashed")] if level is not None else []:
        at = y(price)
        for x in range(PAD, WIDTH - PAD, 10):
            pen.line([x, at, x + 5, at], fill=colour, width=1)

    for i, c in enumerate(candles):
        x = PAD + i * step + step / 2
        colour = UP if c.close >= c.open else DOWN
        pen.line([x, y(c.high), x, y(c.low)], fill=colour, width=1)
        top, bottom = y(max(c.open, c.close)), y(min(c.open, c.close))
        pen.rectangle([x - body / 2, top, x + body / 2, max(bottom, top + 1)], fill=colour)

    for price, colour, style in marks or []:  # levels someone chose, drawn over the candles
        at = y(price)
        if style == "dashed":
            for x in range(PAD, WIDTH - PAD, 14):
                pen.line([x, at, x + 8, at], fill=colour, width=2)
        else:
            pen.line([PAD, at, WIDTH - PAD, at], fill=colour, width=2)

    pen.rectangle([0, 0, WIDTH - 1, HEIGHT - 1], outline=GRID)
    pen.line([WIDTH - PAD, PAD, WIDTH - PAD, HEIGHT - PAD], fill=EDGE, width=1)  # the trigger edge
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    return path
