#!/usr/bin/env python3
"""Cut the sprite sheet into aligned animation frames (needs Pillow, numpy, scipy).

Only needed if you change the artwork; the finished frames ship in frames/.
"""
import json, math, shutil
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

HERE = Path(__file__).parent
OUT = HERE / "frames"
W, H = 240, 200
AX, AY = W // 2, H - 4          # where the feet touch the ground

src = np.array(Image.open(HERE / "assets/spritesheet.png").convert("RGBA")).astype(float)
# The sheet has a faint glow around every figure; ramp it away.
alpha = np.clip((src[..., 3] - 150) * 255 / 80, 0, 255)
src[..., 3] = alpha
src = src.astype(np.uint8)
labels, n = ndimage.label(alpha > 40, structure=np.ones((3, 3)))
boxes = ndimage.find_objects(labels)
parts = []
for i, s in enumerate(boxes):
    size = int((labels[s] == i + 1).sum())
    if size > 3000:
        parts.append((i + 1, s[1].start, s[0].start, s[1].stop, s[0].stop))

def row(y0, y1):
    """Figures whose vertical centre lies in [y0, y1), left to right."""
    return sorted((p for p in parts if y0 <= (p[2] + p[4]) / 2 < y1), key=lambda p: p[1])

def cut(p, extras=False):
    lab, x0, y0, x1, y1 = p
    ids = [lab]
    if extras:  # muzzle flashes are separate blobs just right of the figure
        for i, s in enumerate(boxes):
            if (x1 - 8 <= s[1].start <= x1 + 25 and y0 <= s[0].start <= y1
                    and 40 < (labels[s] == i + 1).sum() < 3000):
                ids.append(i + 1)
                x1 = max(x1, s[1].stop)
    keep = ndimage.binary_dilation(np.isin(labels[y0:y1, x0:x1], ids), iterations=1)
    c = src[y0:y1, x0:x1].copy()
    c[..., 3] = np.where(keep, c[..., 3], 0)
    return Image.fromarray(c)

def head_x(im):
    a = np.array(im)[..., 3]
    top = a[: max(1, int(a.shape[0] * 0.4))]
    return float(np.nonzero(top > 128)[1].mean())

def place(im, scale=1.0, anchor_x=None, anchor_y=None):
    """Put a crop on the shared canvas with its ground point at (AX, AY)."""
    ax = head_x(im) if anchor_x is None else anchor_x
    ay = im.height if anchor_y is None else anchor_y
    if scale != 1.0:
        im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
    canvas = Image.new("RGBA", (W, H))
    canvas.alpha_composite(im, (round(AX - ax * scale), round(AY - ay * scale)))
    return canvas

anims = {}
def save(name, frames):
    anims[name] = len(frames)
    for i, f in enumerate(frames):
        f.save(OUT / f"{name}_{i}.png")

if OUT.exists():
    shutil.rmtree(OUT)
OUT.mkdir()

idle_r, walk_r, run_r = row(0, 172), row(172, 338), row(338, 492)
sit_r, sleep_r = row(492, 618), row(618, 702)
jump_r, gun_r, dance_r = row(702, 816), row(816, 918), row(918, 1100)
counts = [len(r) for r in (idle_r, walk_r, run_r, sit_r, sleep_r, jump_r, gun_r, dance_r)]
assert counts == [8, 8, 8, 8, 6, 6, 9, 7], counts

idle = [cut(p) for p in idle_r]
save("idle", [place(idle[i]) for i in (0, 1, 2, 3)])
save("peek", [place(idle[4])])                      # glasses slide: see-through lenses

base = max(p[4] for p in run_r) - 3                 # shared ground line keeps the bounce
save("run", [place(cut(p), anchor_y=base - p[2]) for p in run_r])

sit = [cut(p) for p in sit_r]
save("sit", [place(sit[i]) for i in (0, 1, 2, 4, 5)])
save("think", [place(sit[6])])
save("scratch", [place(sit[7])])
save("sleep", [place(c, anchor_x=c.width / 2) for c in (cut(p) for p in sleep_r)])

jr = [cut(p) for p in jump_r]
save("crouch", [place(jr[0], 1.05), place(jr[1], 1.05)])
save("air", [place(jr[2], 1.05), place(jr[3], 1.05)])
save("squat", [place(jr[4], 1.05), place(jr[5], 1.05)])
save("soldier", [place(cut(p, extras=True), 1.36) for p in gun_r])

# ---- walk cycle -----------------------------------------------------------
# All eight walk drawings hold the same stride, so the cycle is rebuilt here:
# one upper body over two legs that swing from the hip.
walk = cut(walk_r[0])
S = 4                                             # supersample for clean rotation
big = walk.resize((walk.width * S, walk.height * S), Image.BICUBIC)

def piece(poly):
    m = Image.new("L", big.size, 0)
    ImageDraw.Draw(m).polygon([(x * S, y * S) for x, y in poly], fill=255)
    out = Image.new("RGBA", big.size)
    out.paste(big, (0, 0), m)
    return out

pant = piece([(30, 112), (49, 112), (53, 124), (60, 137), (55, 141), (44, 145), (40, 134), (30, 119)])
shoe = piece([(43.5, 141), (50, 140), (57, 137), (65, 138), (71, 142), (71, 153), (43.5, 153)])
pelvis = piece([(28, 106), (50, 106), (51, 117), (41, 121), (27, 117)])
upper = piece([(0, 0), (walk.width, 0), (walk.width, 112), (25, 112), (23, 117), (0, 117)])

HIP_Y, ANKLE = 114, (51.0, 142.0)
PIVOT = (38.0, HIP_Y)
REST = math.degrees(math.atan2(ANKLE[0] - PIVOT[0], ANKLE[1] - PIVOT[1]))
LEN = math.hypot(ANKLE[0] - PIVOT[0], ANKLE[1] - PIVOT[1])
SOLE = walk.height - ANKLE[1]
SWING = 27.0

def leg(canvas, hip_x, hip_y, theta, lift, shade):
    length = LEN - lift
    t = math.radians(theta)
    ankle = (hip_x + length * math.sin(t), hip_y + length * math.cos(t))
    # trouser: rotate about the hip, shorten along its own axis for the swing
    p = pant.rotate(theta - REST, center=(PIVOT[0] * S, PIVOT[1] * S), resample=Image.BICUBIC)
    layer = Image.new("RGBA", canvas.size)
    layer.paste(p, (round((hip_x - PIVOT[0]) * S + 40 * S), round((hip_y - PIVOT[1]) * S - lift * S * 0.6)), p)
    tilt = max(-18, min(14, theta * 0.45 - (lift * 2.2)))
    sh = shoe.rotate(tilt, center=(ANKLE[0] * S, ANKLE[1] * S), resample=Image.BICUBIC)
    layer.alpha_composite(sh, (round((ankle[0] - ANKLE[0]) * S + 40 * S), max(0, round((ankle[1] - ANKLE[1]) * S))),
                          ) if ankle[1] >= ANKLE[1] else layer.alpha_composite(
        sh.crop((0, round((ANKLE[1] - ankle[1]) * S), sh.width, sh.height)),
        (round((ankle[0] - ANKLE[0]) * S + 40 * S), 0))
    if shade != 1.0:
        a = np.array(layer).astype(float)
        a[..., :3] *= shade
        layer = Image.fromarray(a.astype(np.uint8))
    canvas.alpha_composite(layer)

def walk_frame(phase):
    def pose(p):
        p %= 1.0
        if p < 0.5:                                 # planted: sweeps front to back
            return SWING * math.cos(p * 2 * math.pi), 0.0
        u = (p - 0.5) * 2                           # swinging: comes forward, lifted
        return -SWING * math.cos(u * math.pi), 6.0 * math.sin(u * math.pi)
    near, far = pose(phase), pose(phase + 0.5)
    stance = near if phase % 1.0 < 0.5 else far
    drop = LEN * math.cos(math.radians(stance[0])) + SOLE      # hip height above ground
    ground = walk.height + 4
    hip_y = ground - drop
    bob = hip_y - HIP_Y
    canvas = Image.new("RGBA", ((walk.width + 80) * S, (ground + 6) * S))
    leg(canvas, 35.0, hip_y, far[0], far[1], 0.68)
    leg(canvas, 41.0, hip_y, near[0], near[1], 1.0)
    canvas.alpha_composite(pelvis, (40 * S, max(0, round(bob * S))))
    body = Image.new("RGBA", canvas.size)
    body.paste(upper, (40 * S, round(bob * S)), upper)
    canvas.alpha_composite(body)
    out = canvas.resize((canvas.width // S, canvas.height // S), Image.LANCZOS)
    return place(out, 1.02, anchor_x=head_x(walk) + 40, anchor_y=ground)

save("walk", [walk_frame(i / 12) for i in range(12)])

# ---- upper-body poses on standing legs (dance and stretch) -----------------
# The bottom row is cut off by the edge of the sheet, so give it whole legs.
def hem(im):
    """(x, y) of the bottom of the pink shirt."""
    a = np.array(im).astype(int)
    r, g, b, al = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
    pink = (al > 200) & (r > 150) & (r - g > 55) & (b - g > 12)
    ys, xs = np.nonzero(pink)
    y = int(np.percentile(ys, 98.5))
    return float(xs[ys > y - 7].mean()), y

stand = idle[0]
sx, sy = hem(stand)
legs = np.array(stand).copy()
legs[: sy - 4] = 0
top = legs[sy - 4: sy + 12]                      # drop the pocketed hands, keep trousers
warm = (top[..., 0] > 70) & (top[..., 0].astype(int) - top[..., 2] > 25)
top[..., 3][ndimage.binary_dilation(warm, iterations=1)] = 0
solid = np.nonzero(legs[sy + 9, :, 3] > 200)[0]  # extend the waistband up under the shirt
for y in range(sy - 2, sy + 9):
    empty = legs[y, solid, 3] < 200
    legs[y, solid[empty]] = legs[sy + 9, solid[empty]]
legs = Image.fromarray(legs)

def on_legs(torso, scale):
    torso = torso.resize((round(torso.width * scale), round(torso.height * scale)), Image.LANCZOS)
    tx, ty = hem(torso)
    t = np.array(torso).copy()
    t[ty + 3:] = 0
    low = t[ty - 3: ty + 3].astype(int)          # trim stray trouser pixels beside the hem
    pink = (low[..., 0] > 150) & (low[..., 0] - low[..., 1] > 55)
    t[ty - 3: ty + 3, :, 3] = np.where(ndimage.binary_dilation(pink, iterations=1), t[ty - 3: ty + 3, :, 3], 0)
    c = Image.new("RGBA", (W, H))
    c.alpha_composite(legs, (round(AX - head_x(stand)), AY - stand.height))
    hx, hy = AX - head_x(stand) + sx, AY - stand.height + sy
    big_t = Image.new("RGBA", (W * 2, H * 2))
    big_t.alpha_composite(Image.fromarray(t), (round(hx - tx) + 60, round(hy - ty) + 60))
    c.alpha_composite(big_t.crop((60, 60, 60 + W, 60 + H)))
    out = np.array(c)
    lab, k = ndimage.label(out[..., 3] > 20, structure=np.ones((3, 3)))
    sizes = ndimage.sum(np.ones_like(lab), lab, range(1, k + 1))
    out[..., 3][np.isin(lab, 1 + np.nonzero(sizes < 60)[0])] = 0
    return Image.fromarray(out)

save("dance", [on_legs(cut(p), 1.36) for p in dance_r])
save("cheer", [on_legs(jr[2], 1.05), on_legs(jr[3], 1.05)])

(OUT / "frames.json").write_text(json.dumps(
    {"canvas": [W, H], "anchor": [AX, AY], "anims": anims}, indent=1))

# grey cut-outs of the shirt, so it can be recoloured while he runs
(OUT / "shirt").mkdir()
for name, count in anims.items():
    for i in range(count):
        a = np.array(Image.open(OUT / f"{name}_{i}.png").convert("RGBA")).astype(float)
        r, g, b, al = a[..., 0], a[..., 1], a[..., 2], a[..., 3]
        pink = (al > 60) & (r > 90) & (r - g > 38) & (b - g > 6)
        grey = np.clip((0.3 * r + 0.59 * g + 0.11 * b) * 1.75, 0, 255)
        layer = np.dstack([grey, grey, grey, np.where(pink, al, 0)]).astype(np.uint8)
        Image.fromarray(layer).save(OUT / "shirt" / f"{name}_{i}.png")
        # the pale flower print, so it turns white instead of staying pink
        print_ = (ndimage.binary_dilation(pink, iterations=2) & ~pink & (al > 60) & (r > 180)
                  & (g > 100) & (r - g > 8) & (b - g > -10))
        dots = np.dstack([np.full_like(r, 250), np.full_like(r, 247), np.full_like(r, 246),
                          np.where(print_, al, 0)]).astype(np.uint8)
        Image.fromarray(dots).save(OUT / "shirt" / f"{name}_{i}_dots.png")

# contact sheet for checking
names = list(anims)
cs = Image.new("RGBA", (W * 12, H * len(names)), (90, 160, 130, 255))
d = ImageDraw.Draw(cs)
for r, name in enumerate(names):
    for i in range(anims[name]):
        cs.alpha_composite(Image.open(OUT / f"{name}_{i}.png"), (i * W, r * H))
    d.text((4, r * H + 4), name, fill="black")
    d.line([(0, r * H + AY), (cs.width, r * H + AY)], fill=(0, 0, 0, 60))
cs.save(HERE / "contact_sheet.png")
print(anims)
