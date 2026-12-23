"""A built-in 3x5 pixel font, drawn as static text that fills the screen.

The text is word-wrapped and drawn at the largest scale that still fits the
screen of the device. Thin strokes connect the font pixels with 1 pixel wide
lines, so the strokes stay 1 pixel wide at every scale. Bold strokes scale each
font pixel into a square block instead."""

import itertools, unicodedata

from PIL import Image, ImageDraw, ImageFont

GLYPHS = {
    'A': ".#.|#.#|###|#.#|#.#", 'B': "##.|#.#|##.|#.#|##.", 'C': ".##|#..|#..|#..|.##",
    'D': "##.|#.#|#.#|#.#|##.", 'E': "###|#..|##.|#..|###", 'F': "###|#..|##.|#..|#..",
    'G': ".##|#..|#.#|#.#|.##", 'H': "#.#|#.#|###|#.#|#.#", 'I': "###|.#.|.#.|.#.|###",
    'J': "..#|..#|..#|#.#|.#.", 'K': "#.#|#.#|##.|#.#|#.#", 'L': "#..|#..|#..|#..|###",
    'M': "#.#|###|###|#.#|#.#", 'N': "##.|#.#|#.#|#.#|#.#", 'O': ".#.|#.#|#.#|#.#|.#.",
    'P': "##.|#.#|##.|#..|#..", 'Q': ".#.|#.#|#.#|##.|.##", 'R': "##.|#.#|##.|#.#|#.#",
    'S': ".##|#..|.#.|..#|##.", 'T': "###|.#.|.#.|.#.|.#.", 'U': "#.#|#.#|#.#|#.#|###",
    'V': "#.#|#.#|#.#|#.#|.#.", 'W': "#.#|#.#|###|###|#.#", 'X': "#.#|#.#|.#.|#.#|#.#",
    'Y': "#.#|#.#|.#.|.#.|.#.", 'Z': "###|..#|.#.|#..|###",
    '0': "###|#.#|#.#|#.#|###", '1': ".#.|##.|.#.|.#.|###", '2': "###|..#|###|#..|###",
    '3': "###|..#|###|..#|###", '4': "#.#|#.#|###|..#|..#", '5': "###|#..|###|..#|###",
    '6': "###|#..|###|#.#|###", '7': "###|..#|.#.|.#.|.#.", '8': "###|#.#|###|#.#|###",
    '9': "###|#.#|###|..#|###",
    ' ': "..|..|..|..|..",
    '-': "...|...|###|...|...", '+': "...|.#.|###|.#.|...", '=': "...|###|...|###|...",
    '.': "...|...|...|...|.#.", ',': "...|...|...|.#.|#..", ':': "...|.#.|...|.#.|...",
    ';': "...|.#.|...|.#.|#..", '!': ".#.|.#.|.#.|...|.#.", '?': "##.|..#|.#.|...|.#.",
    '/': "..#|..#|.#.|#..|#..", '_': "...|...|...|...|###", "'": ".#.|.#.|...|...|...",
    '"': "#.#|#.#|...|...|...", '(': "..#|.#.|.#.|.#.|..#", ')': "#..|.#.|.#.|.#.|#..",
    '[': ".##|.#.|.#.|.#.|.##", ']': "##.|.#.|.#.|.#.|##.", '<': "..#|.#.|#..|.#.|..#",
    '>': "#..|.#.|..#|.#.|#..", '*': "...|#.#|.#.|#.#|...", '#': "#.#|###|#.#|###|#.#",
    '%': "#.#|..#|.#.|#..|#.#", '&': ".#.|#.#|.#.|#.#|.##", '°': ".#.|#.#|.#.|...|...",
}
ROWS = 5

def _cells(char):
    """The font pixels of char as rows of booleans, without empty columns at the sides."""
    if char not in GLYPHS:
        char = char.upper()
    if char not in GLYPHS:
        plain = unicodedata.normalize('NFKD', char)[:1].upper()
        char = plain if plain in GLYPHS else '?'
    rows = [[cell == '#' for cell in row] for row in GLYPHS[char].split('|')]
    if char == ' ': return rows
    used = [x for x in range(len(rows[0])) if any(row[x] for row in rows)]
    return [row[used[0]:used[-1] + 1] for row in rows]

def _extent(cells, scale, bold):
    """The pixel extent of cells along one side at the given scale."""
    return cells * scale if bold else (cells - 1) * scale + 1

def _text_width(text, scale, bold):
    if not text: return 0
    return sum(_extent(len(_cells(char)[0]), scale, bold) for char in text) + scale * (len(text) - 1)

def _wrap(text, fits, breakWords=True):
    """Greedy word wrap, breaking words that are too long on their own."""
    lines = []
    for paragraph in str(text).split('\n'):
        line = ""
        for word in paragraph.split():
            trial = word if line == "" else line + " " + word
            if fits(trial):
                line = trial
                continue
            if line != "": lines.append(line)
            line = ""
            if not breakWords: # a word too wide stays whole, so the layout fails at this scale
                line = word
                continue
            for char in word:
                if line == "" or fits(line + char): line += char
                else:
                    lines.append(line)
                    line = char
        lines.append(line)
    return lines

def layout(text, screensize, bold=False):
    """The largest scale, line gap and wrapped lines that fit the screen. At scale 1
    the line gap shrinks before the lines get cut off at the screen. Words only
    break across lines when no scale fits them whole."""
    for breakWords in (False, True):
        for scale in range(screensize, 0, -1):
            fits = lambda line: _text_width(line, scale, bold) <= screensize
            lines = _wrap(text, fits, breakWords)
            if not all(fits(line) for line in lines): continue
            for gap in ([scale] if scale > 1 else [1, 0]):
                if len(lines) * _extent(ROWS, scale, bold) + (len(lines) - 1) * gap <= screensize:
                    return scale, gap, lines, True
    return 1, 0, lines, False

def _draw_char(drw, cells, left, top, scale, bold, fill):
    rows, cols = len(cells), len(cells[0])
    on = lambda x, y: 0 <= x < cols and 0 <= y < rows and cells[y][x]
    point = lambda x, y: (left + x * scale, top + y * scale)
    for y in range(rows):
        for x in range(cols):
            if not cells[y][x]: continue
            if bold:
                px, py = left + x * scale, top + y * scale
                drw.rectangle((px, py, px + scale - 1, py + scale - 1), fill=fill)
                continue
            px, py = point(x, y)
            dot = (scale + 1) // 2 if not any(on(x + dx, y + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1) if dx or dy) else 1
            drw.rectangle((px, py - dot + 1, px + dot - 1, py), fill=fill) # a lone pixel grows up a little, like a dot
            if on(x + 1, y): drw.line((point(x, y), point(x + 1, y)), fill=fill)
            if on(x, y + 1): drw.line((point(x, y), point(x, y + 1)), fill=fill)
            if on(x + 1, y + 1) and not on(x + 1, y) and not on(x, y + 1):
                drw.line((point(x, y), point(x + 1, y + 1)), fill=fill)
            if on(x - 1, y + 1) and not on(x - 1, y) and not on(x, y + 1):
                drw.line((point(x, y), point(x - 1, y + 1)), fill=fill)

def render(text, screensize, color1, color2, bold=False, logger=None):
    """Draw text with the built-in font into an image of the screen size."""
    text = str(text).upper() # the font only has capitals, ß becomes SS
    scale, gap, lines, fits = layout(text, screensize, bold)
    if not fits and logger is not None:
        logger.warning("text does not fit on the screen, cutting it off")
    img = Image.new('RGB', (screensize, screensize), tuple(color2))
    drw = ImageDraw.Draw(img)
    line_height = _extent(ROWS, scale, bold)
    height = len(lines) * line_height + (len(lines) - 1) * gap
    top = max(0, (screensize - height) // 2)
    for line in lines:
        left = max(0, (screensize - _text_width(line, scale, bold)) // 2)
        for char in line:
            cells = _cells(char)
            if char != ' ': _draw_char(drw, cells, left, top, scale, bold, tuple(color1))
            left += _extent(len(cells[0]), scale, bold) + scale
        top += line_height + gap
    return img

def render_font(text, font, size, screensize, color1, color2):
    """Draw text with a TrueType or OpenType font into an image of the screen size,
    at size or else at the largest size that fits. Without size, words only break
    across lines when no size fits them whole."""
    img = Image.new('RGB', (screensize, screensize), tuple(color2))
    drw = ImageDraw.Draw(img)
    drw.fontmode = "1"

    def load(fontSize):
        try: return ImageFont.truetype(font, fontSize)
        except OSError: return ImageFont.load_default(fontSize)

    def measure(fnt, breakWords):
        lines = _wrap(text, lambda line: drw.textlength(line, font=fnt) <= screensize, breakWords)
        boxes = [drw.textbbox((0, 0), line or " ", font=fnt) for line in lines]
        ascent, descent = fnt.getmetrics()
        return lines, boxes, ascent + descent

    attempts = [(True, int(size))] if size else itertools.product((False, True), range(screensize * 2, 3, -1))
    for breakWords, fontSize in attempts:
        fnt = load(fontSize)
        lines, boxes, line_height = measure(fnt, breakWords)
        top_off = min(box[1] for box in boxes)
        bottom = (len(lines) - 1) * line_height + max(box[3] for box in boxes)
        if bottom - top_off <= screensize and max(box[2] for box in boxes) <= screensize: break

    y = (screensize - (bottom - top_off)) // 2 - top_off
    for line, box in zip(lines, boxes):
        drw.text(((screensize - (box[2] - box[0])) // 2 - box[0], y), line, font=fnt, fill=tuple(color1))
        y += line_height
    return img
