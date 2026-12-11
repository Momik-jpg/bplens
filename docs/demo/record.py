"""Record the README demo: runs real commands in a scratch git repo and renders
them as an animated terminal (MP4 + GIF). Needs Pillow and ffmpeg.

    python docs/demo/record.py --bplens /path/to/venv/bin --out docs
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import tempfile

import sys

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src"))
from bplens.color import highlight  # noqa: E402

COLS, ROWS = 96, 30
FONT_SIZE = 17
PAD_X, PAD_TOP, PAD_BOTTOM = 22, 52, 20
FPS = 20
BG = (13, 17, 23)
FG = (201, 209, 217)
PALETTE = {
    30: (110, 118, 129), 31: (248, 81, 73), 32: (63, 185, 80), 33: (210, 153, 34),
    34: (88, 166, 255), 35: (210, 168, 255), 36: (57, 197, 207), 37: (139, 148, 158),
}
PROMPT_DIR = (88, 166, 255)
PROMPT_SIGN = (63, 185, 80)
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"

ANSI = re.compile(r"\x1b\[([0-9;]*)m")


def parse_ansi(line: str):
    """-> list of (text, color, bold)"""
    out, color, bold, pos = [], FG, False, 0
    for m in ANSI.finditer(line):
        if m.start() > pos:
            out.append((line[pos:m.start()], color, bold))
        codes = [int(c) for c in m.group(1).split(";") if c] or [0]
        for c in codes:
            if c == 0:
                color, bold = FG, False
            elif c == 1:
                bold = True
            elif c == 2:
                color = PALETTE[37]
            elif c in PALETTE:
                color = PALETTE[c]
        pos = m.end()
    if pos < len(line):
        out.append((line[pos:], color, bold))
    return out


def wrap(segs):
    """Split styled segments into rows of at most COLS characters."""
    rows, cur, n = [], [], 0
    for text, color, bold in segs:
        while text:
            room = COLS - n
            piece, text = text[:room], text[room:]
            cur.append((piece, color, bold))
            n += len(piece)
            if n >= COLS and text:
                rows.append(cur)
                cur, n = [], 0
    rows.append(cur)
    return rows


class Terminal:
    def __init__(self, title: str):
        self.font = ImageFont.truetype(FONT, FONT_SIZE)
        self.bold = ImageFont.truetype(FONT_BOLD, FONT_SIZE)
        bbox = self.font.getbbox("M")
        self.cw = self.font.getlength("M")
        self.ch = int((bbox[3] - bbox[1]) * 1.55)
        self.w = int(PAD_X * 2 + self.cw * COLS)
        self.h = PAD_TOP + PAD_BOTTOM + self.ch * ROWS
        self.w += self.w % 2
        self.h += self.h % 2
        self.title = title
        self.lines: list[list] = [[]]
        self.frames: list[Image.Image] = []

    # screen model -------------------------------------------------------------
    def write(self, segs):
        self.lines[-1].extend(segs)

    def newline(self):
        self.lines.append([])

    def render(self, cursor=True) -> Image.Image:
        img = Image.new("RGB", (self.w, self.h), BG)
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, self.w, 36], fill=(22, 27, 34))
        for i, c in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
            d.ellipse([16 + i * 22, 12, 28 + i * 22, 24], fill=c)
        tw = self.font.getlength(self.title)
        d.text(((self.w - tw) / 2, 9), self.title, font=self.font, fill=(139, 148, 158))
        visible = self.lines[-ROWS:]
        for row, segs in enumerate(visible):
            x = PAD_X
            y = PAD_TOP + row * self.ch
            col = 0
            for text, color, bold in segs:
                if col >= COLS:
                    break
                text = text[: COLS - col]
                d.text((x, y), text, font=self.bold if bold else self.font, fill=color)
                x += self.cw * len(text)
                col += len(text)
            if cursor and row == len(visible) - 1:
                d.rectangle([x + 1, y + 2, x + self.cw - 1, y + self.ch - 4], fill=(201, 209, 217))
        return img

    def snap(self, seconds: float, cursor=True):
        img = self.render(cursor)
        self.frames.extend([img] * max(1, int(seconds * FPS)))

    # actions ----------------------------------------------------------------------
    def prompt(self, cwd="~/MyGame"):
        self.write([(cwd, PROMPT_DIR, True), (" $ ", PROMPT_SIGN, True)])

    def type(self, text: str, cps: float = 22):
        per = max(1, int(FPS / cps))
        for ch in text:
            self.write([(ch, FG, False)])
            img = self.render()
            self.frames.extend([img] * per)
        self.snap(0.4)
        self.newline()

    def clear(self):
        self.lines = [[]]

    def comment(self, text: str):
        self.write([("# " + text, PALETTE[37], False)])
        self.snap(1.6, cursor=False)
        self.newline()

    def output(self, text: str, lines_per_frame: int = 2, hold: float = 2.5):
        rows = text.rstrip("\n").split("\n") if text.strip() else []
        for i, line in enumerate(rows):
            for part in wrap(parse_ansi(line)):
                self.write(part)
                self.newline()
            if i % lines_per_frame == 0:
                self.snap(1 / FPS, cursor=False)
        self.snap(hold, cursor=False)


def run(cmd: str, cwd: str, env: dict) -> str:
    r = subprocess.run(cmd, shell=True, cwd=cwd, env=env, capture_output=True, text=True)
    return r.stdout + r.stderr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bplens", required=True, help="folder that contains the bplens executable")
    ap.add_argument("--out", default="docs")
    ap.add_argument("--install-line", default="pip install git+https://github.com/Momik-jpg/bplens")
    ap.add_argument("--install-output", default="")
    args = ap.parse_args()

    examples = os.path.join(os.path.dirname(__file__), "..", "..", "src", "bplens", "examples")
    work = tempfile.mkdtemp()
    game = os.path.join(work, "MyGame")
    bp_dir = os.path.join(game, "Content", "Blueprints")
    os.makedirs(bp_dir)
    env = {**os.environ, "PATH": args.bplens + os.pathsep + os.environ["PATH"], "FORCE_COLOR": "1",
           "GIT_AUTHOR_NAME": "dev", "GIT_AUTHOR_EMAIL": "dev@example.com", "GIT_COMMITTER_NAME": "dev",
           "GIT_COMMITTER_EMAIL": "dev@example.com", "HOME": work, "COLUMNS": str(COLS), "GIT_PAGER": "cat"}
    target = os.path.join(bp_dir, "BP_DecoderTest.uasset")
    shutil.copy(os.path.join(examples, "BP_DecoderTest.uasset"), target)
    run("git init -q && git add -A && git commit -qm 'add blueprint'", game, env)
    shutil.copy(os.path.join(examples, "BP_DecoderTest_changed.uasset"), target)

    t = Terminal("bplens: Unreal Blueprints as text")
    t.snap(0.6)

    t.comment("bplens: read Unreal Engine Blueprints as text. No editor needed.")
    t.newline()
    t.comment("Install (Python 3.10 or newer):")
    t.prompt()
    t.type(args.install_line)
    t.output(args.install_output or "Successfully installed bplens-0.1.0", hold=1.2)

    t.clear()
    t.comment("Someone edited BP_DecoderTest in the editor. Plain git only sees bytes:")
    t.prompt()
    t.type("git diff")
    t.output(run("git -c color.ui=always diff", game, env), hold=2.0)

    t.newline()
    t.comment("One-time setup: teach git to read Blueprints")
    t.prompt()
    t.type("bplens git-setup")
    t.output(run("bplens git-setup", game, env), hold=1.5)

    t.newline()
    t.comment("Now git diff shows what really changed:")
    t.prompt()
    t.type("git diff")
    out = run("git -c color.ui=always diff Content/Blueprints/BP_DecoderTest.uasset", game, env)
    t.output(out, hold=4.5)

    t.clear()
    t.comment("Read any Blueprint as text:")
    t.prompt()
    t.type("bplens Content/Blueprints/BP_DecoderTest.uasset")
    out = run("bplens show --color never Content/Blueprints/BP_DecoderTest.uasset", game, env)
    block = out[out.index("on OnLeftAxis"):].split("\n\n")[0]
    head = out.split("\n=== ")[0].split("\nvariables:")[0]
    show = highlight(head + "\n=== Event Graph: EventGraph ===\n...\n" + block + "\n...")
    t.output(show, lines_per_frame=1, hold=5.0)

    t.prompt()
    t.snap(1.5)

    os.makedirs(args.out, exist_ok=True)
    frames_dir = tempfile.mkdtemp()
    last = None
    idx = 0
    for img in t.frames:
        if img is not last:
            img.save(os.path.join(frames_dir, f"f{idx:05d}.png"))
            last = img
        else:
            shutil.copy(os.path.join(frames_dir, f"f{idx - 1:05d}.png"), os.path.join(frames_dir, f"f{idx:05d}.png"))
        idx += 1
    mp4 = os.path.join(args.out, "demo.mp4")
    gif = os.path.join(args.out, "demo.gif")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", os.path.join(frames_dir, "f%05d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-movflags", "+faststart", mp4], check=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", mp4, "-vf",
                    "fps=10,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=64[p];[b][p]paletteuse=dither=none",
                    gif], check=True)
    print(f"{len(t.frames) / FPS:.1f}s -> {mp4}, {gif}")


if __name__ == "__main__":
    main()
