"""The place behind the OSD pictures of osd.py: an invented meadow with trees, hills and race gates, drawn with Pillow alone.
Nothing in it is measured. Only its horizon means something: it leans and climbs with the roll and pitch of the scene.
The same tilt always gives the same picture, so "now" and "with the paste" differ in nothing but the text."""
import functools
import math
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

FOCAL = 0.637  # focal length / picture height: at the middle of the picture one degree is 1/90 of the height
FIELD = 260  # metres, the side of the square of ground that has a texture; the camera stands at the middle of its near side
TURF = 30  # metres, the side of the finer square under the camera
SUN = (0.42, 0.20)  # right of straight ahead and above the horizon, as tangents
HAZE = (205, 212, 210)
GRASS_DARK, GRASS_LIGHT = (74, 98, 42), (146, 158, 76)
GATES = [(0.6, 10, 0.1, (235, 96, 32)), (-5.5, 21, -0.5, (38, 120, 200)), (4.5, 34, 0.45, (235, 96, 32)), (-3, 52, 0, (38, 120, 200))]  # x, z, turn, colour


def mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def noise(rng, size, cells):
    """Soft clouds of grey: random dots, a few sizes on top of each other."""
    total = None
    for i, n in enumerate(cells):
        dots = Image.frombytes("L", (n, n), bytes(rng.getrandbits(8) for _ in range(n * n))).resize((size, size), Image.BICUBIC)
        total = dots if total is None else Image.blend(total, dots, 1 / (i + 1.6))
    return total


def levels(img, low, high):
    return img.point([max(0, min(255, round((v - low) * 255 / (high - low)))) for v in range(256)])


@functools.lru_cache(None)
def meadow():
    """The ground from above: near side at the bottom."""
    rng, n = random.Random(3), 2048
    k = n / FIELD
    light = levels(noise(rng, n, (9, 40, 170, 700)), 70, 190)
    img = Image.composite(Image.new("RGB", (n, n), GRASS_LIGHT), Image.new("RGB", (n, n), GRASS_DARK), light)
    dry = levels(noise(rng, n, (14, 60)), 140, 230).point(lambda v: v // 2)
    img.paste((158, 146, 86), (0, 0), dry)
    path = Image.new("L", (n, n))
    ImageDraw.Draw(path).line([(n / 2 + k * (16 + 9 * math.sin(z / 23) - z * 0.12), n - z * k) for z in range(-5, 200, 2)], fill=190, width=round(2.2 * k), joint="curve")
    img.paste((164, 146, 108), (0, 0), ImageChops.multiply(path.filter(ImageFilter.GaussianBlur(3)), light.point(lambda v: 120 + v // 2)))
    return img


@functools.lru_cache(None)
def trees():
    """A few trees as cut-outs, lit from the right."""
    out = []
    for seed in range(5):
        rng, w, h = random.Random(20 + seed), 360, 460
        img = Image.new("RGBA", (w, h), (52, 66, 34, 0))
        d = ImageDraw.Draw(img)
        d.polygon([(w / 2 - 13, h), (w / 2 + 13, h), (w / 2 + 6, h * 0.5), (w / 2 - 6, h * 0.5)], fill=(66, 54, 42, 255))
        lumps = [(w / 2 + rng.uniform(-98, 98), rng.uniform(88, 330), rng.uniform(48, 82)) for _ in range(13)]
        leaves = []
        for x, y, r in lumps:
            for _ in range(230):
                a, q = rng.uniform(0, 2 * math.pi), r * math.sqrt(rng.random())
                dx, dy = q * math.cos(a), q * math.sin(a)
                leaves.append((0.5 + (dx - 1.2 * dy) / (3.4 * r) + (150 - y) / 700 + rng.uniform(-0.16, 0.16), x + dx, y + dy, rng.uniform(3, 8)))
        leaves.sort()
        for t, x, y, r in leaves:
            d.ellipse((x - r, y - r * 0.8, x + r, y + r * 0.8), fill=(*mix((30, 44, 22), (136, 150, 62), max(0, min(1, t))), 255))
        out.append(img)
    return out


@functools.lru_cache(None)
def turf():
    """The ground around the camera: tufts instead of patches."""
    rng, n = random.Random(4), 2048
    light = levels(noise(rng, n, (30, 130, 420, 1100)), 78, 178)
    img = Image.composite(Image.new("RGB", (n, n), (150, 164, 78)), Image.new("RGB", (n, n), (58, 80, 32)), light)
    d = ImageDraw.Draw(img)
    for _ in range(26000):
        x, y, a, q = rng.uniform(0, n), rng.uniform(0, n), rng.uniform(0, 6.3), rng.uniform(3, 8)
        d.line((x, y, x + q * math.cos(a), y + q * math.sin(a)), fill=mix((66, 88, 36), (158, 170, 86), rng.random()), width=1)
    return img


class Camera:
    """A picture without roll; the caller turns it afterwards."""

    def __init__(self, side, focal, pitch, height):
        self.side, self.f, self.mid, self.height = side, focal, side / 2, height
        self.s, self.c = math.sin(math.radians(pitch)), math.cos(math.radians(pitch))
        self.horizon = self.mid - focal * self.s / self.c

    def point(self, x, y, z):
        """Metres right of the camera, above the ground, ahead -> pixels."""
        y -= self.height
        far = max(z * self.c - y * self.s, 0.02)
        return self.mid + self.f * x / far, self.mid - self.f * (y * self.c + z * self.s) / far

    def sees(self, z, tall):
        """Is a thing well in front of the lens, from foot to top? Close to the lens' own plane it would become endlessly big."""
        return min(z * self.c - (y - self.height) * self.s for y in (0, tall)) > 0.15 * z

    def plane(self, img, height, scale, x0, z0):
        """Lay a flat picture on a level plane, `height` metres below the camera (negative: above it)."""
        q = self.s - self.mid * self.c / self.f
        g = self.c / self.f / q
        h, f, m = height * scale / q, self.f, self.mid
        # x = a * height / down, z = (b * s + c) * height / down, with a, b the direction and down = s - b * c
        return img.transform((self.side, self.side), Image.PERSPECTIVE, (
            h / f, x0 * g, x0 - m * h / f,
            0, z0 * g + h * self.s / f, z0 - h * (self.s * m / f + self.c),
            0, g), Image.BICUBIC)


def ramp(side, stops):
    """A column of colours (or greys) from (row, value) stops, stretched to a square."""
    grey = isinstance(stops[0][1], int)
    strip = Image.new("L" if grey else "RGB", (1, side))
    for y in range(side):
        a, b = stops[0], stops[-1]
        for p, q in zip(stops, stops[1:]):
            if p[0] <= y <= q[0]:
                a, b = p, q
                break
        t = max(0, min(1, (y - a[0]) / ((b[0] - a[0]) or 1)))
        strip.putpixel((0, y), round(a[1] + (b[1] - a[1]) * t) if grey else mix(a[1], b[1], t))
    return strip.resize((side, side))


def sky(cam):
    side, hz, f = cam.side, cam.horizon, cam.f
    img = ramp(side, [(hz - 1.5 * f, (52, 96, 150)), (hz - 0.6 * f, (92, 138, 182)), (hz - 0.2 * f, (158, 186, 202)), (hz, (226, 214, 190))])
    puffs = levels(noise(random.Random(11), 1024, (13, 31, 74, 170)), 122, 178)
    # the cloud plane: 700 m up, one pixel = 12 m
    cover = cam.plane(puffs, -700, 1 / 12, 512, 512)
    fade = ramp(side, [(hz - 1.2 * f, 215), (hz - 0.28 * f, 200), (hz - 0.13 * f, 0)])
    img.paste((246, 243, 236), (0, 0), ImageChops.multiply(cover, fade))
    glow = Image.radial_gradient("L").point([round(255 * max(0, 1 - v / 180) ** 2.4) for v in range(256)])
    r = round(1.1 * f)
    img.paste((255, 240, 206), (round(cam.mid + SUN[0] * f) - r, round(hz - SUN[1] * f) - r), glow.resize((2 * r, 2 * r), Image.BICUBIC))
    return img


def hills(img, cam):
    d, rng = ImageDraw.Draw(img), random.Random(5)
    for height, rough, colour in ((0.105, 0.030, (150, 168, 184)), (0.066, 0.020, (122, 144, 146)), (0.036, 0.014, (92, 114, 94))):
        waves = [(rng.uniform(2, 5) * 2 ** i, rng.uniform(0, 6.3), rough / 1.7 ** i) for i in range(6)]
        top = [(x, cam.horizon - cam.f * max(0.004, height * 0.7 + sum(a * math.sin(w * x / cam.f + p) for w, p, a in waves))) for x in range(0, cam.side + 8, 8)]
        d.polygon([(0, cam.horizon + 2), *top, (cam.side, cam.horizon + 2)], fill=colour)


def ground(img, cam):
    side, hz, f = cam.side, cam.horizon, cam.f
    scale = 2048 / FIELD
    land = cam.plane(meadow(), cam.height, scale, 1024, 1950)  # the last 98 pixels lie behind the camera
    far = cam.plane(meadow().filter(ImageFilter.GaussianBlur(9)), cam.height, scale, 1024, 1950)
    row = lambda metres: hz + f * cam.height / metres
    land = Image.composite(far, land, ramp(side, [(hz, 255), (row(90), 230), (row(18), 0)]))
    near = cam.plane(turf(), cam.height, 2048 / TURF, 1024, 1024)  # the camera stands in its middle
    land = Image.composite(near, land, ramp(side, [(hz, 0), (row(8.5), 0), (row(4), 200), (row(3), 230)]))
    land.paste(HAZE, (0, 0), ramp(side, [(hz, 120), (row(120), 90), (row(25), 12), (row(5), 0)]))
    img.paste(land, (0, 0), below(side, hz))


def below(side, hz):
    mask = Image.new("L", (side, side))
    if hz < side:
        ImageDraw.Draw(mask).rectangle((0, max(0, round(hz)), side, side), fill=255)
    return mask


def shadow(img, cam, points):
    """A soft dark shape on the ground."""
    mask = Image.new("L", img.size)
    ImageDraw.Draw(mask).polygon([cam.point(x, 0, z) for x, z in points], fill=105)
    img.paste((26, 34, 20), (0, 0), mask.filter(ImageFilter.GaussianBlur(cam.f / 260)))


def plant(img, cam, x, z, tall, kind):
    if not cam.sees(z, tall):
        return
    foot, top = cam.point(x, 0, z), cam.point(x, tall, z)
    h = round(foot[1] - top[1])
    if h < 3 or not -h < foot[0] < cam.side + h:
        return
    tree = trees()[kind].resize((max(2, round(h * 360 / 460)), h), Image.LANCZOS)
    hazed = Image.blend(tree.convert("RGB"), Image.new("RGB", tree.size, HAZE), min(0.5, z / 330))
    img.paste(hazed, (round(foot[0] - tree.width / 2), round(foot[1] - h)), tree.getchannel("A"))


def gate(img, cam, x, z, turn, colour):
    """A square race gate, 1.6 m inside, with a cloth frame on two feet."""
    d, inner, outer, base = ImageDraw.Draw(img), 0.8, 1.15, 0.35
    if not cam.sees(z - 1, base + 2 * outer):
        return
    cos, sin = math.cos(turn), math.sin(turn)
    at = lambda u, y, back=0: cam.point(x + u * cos + back * sin, y, z + u * sin - back * cos)
    haze = min(0.4, z / 130)
    low, high = base, base + 2 * outer
    ilow, ihigh = low + outer - inner, high - outer + inner
    for u in (-outer + 0.1, outer - 0.1):
        d.line([at(u, 0), at(u, low)], fill=(50, 50, 52), width=max(1, round(cam.f * 0.05 / z)))
    sides = [((-outer, low), (outer, low), (inner, ilow), (-inner, ilow)), ((-outer, high), (outer, high), (inner, ihigh), (-inner, ihigh)),
             ((-outer, low), (-inner, ilow), (-inner, ihigh), (-outer, high)), ((outer, low), (inner, ilow), (inner, ihigh), (outer, high))]
    for shade, back in ((0.55, -0.12), (0, 0)):  # the far edge first: it shows as the thickness of the cloth
        for n, part in enumerate(sides):
            tone = mix(mix(colour, (0, 0, 0), shade), (0, 0, 0), (0.18, 0, 0.10, 0.03)[n])
            d.polygon([at(u, y, back) for u, y in part], fill=mix(tone, HAZE, haze))
    white = mix((240, 238, 230), HAZE, haze)
    for i in range(-2, 3):  # white stripes along the top and the bottom
        for y0, y1 in ((ihigh + 0.06, high - 0.06), (low + 0.06, ilow - 0.06)):
            u = i * 0.42
            d.polygon([at(u - 0.10, y0), at(u + 0.02, y0), at(u + 0.10, y1), at(u - 0.02, y1)], fill=white)


def blades(img, cam):
    """Grass in front of a camera that lies on the ground."""
    rng, d = random.Random(9), ImageDraw.Draw(img)
    spots = [(z, rng.uniform(-1.9, 1.9) * (z + 0.05)) for z in (0.05 + 3.4 * rng.random() ** 2 for _ in range(7500))]
    if cam.s > 0.6:  # it looks down, so it also sees what is under and behind it
        spots += [(rng.uniform(-0.5, 0.3), rng.uniform(-0.6, 0.6)) for _ in range(4000)]
    for z, x in sorted(spots, reverse=True):
        tall, lean = rng.uniform(0.05, 0.15) * min(1, 0.45 + abs(z) / 2), rng.gauss(0.01, 0.035)
        wide = 0.0024 + 0.0012 * rng.random()
        tone = mix(mix((44, 62, 24), (150, 164, 76), rng.random() ** 1.3), (118, 130, 70), min(0.6, abs(z) / 6))
        d.polygon([cam.point(x - wide, 0, z), cam.point(x + lean * 0.35 - wide * 0.8, tall * 0.6, z), cam.point(x + lean, tall, z),
                   cam.point(x + lean * 0.35 + wide * 0.8, tall * 0.6, z), cam.point(x + wide, 0, z)], fill=tone)


@functools.lru_cache(None)
def view(size, roll, pitch, flying):
    w, h = size
    side = math.ceil(math.hypot(w, h) / 2) * 2 + 4
    cam = Camera(side, FOCAL * h, max(-85, min(85, pitch)), 2.3 if flying else 0.13)
    img = sky(cam)
    hills(img, cam)
    ground(img, cam)
    rng = random.Random(8)
    things = [(z, "tree", (x, z, tall, kind)) for x, z, tall, kind in
              [(rng.uniform(-1.8, 1.8) * z, z, rng.uniform(7, 14), rng.randrange(5)) for z in (rng.uniform(105, 190) for _ in range(200))]
              + [(-17, 38, 9, 0), (-25, 55, 12, 2), (23, 47, 10, 3), (31, 62, 13, 1), (-40, 74, 12, 4), (15, 88, 11, 2)]]
    things += [(z, "gate", (x, z, turn, colour)) for x, z, turn, colour in GATES]
    for z, what, spec in things:
        if z < 100 and cam.sees(z - 2.4, 0):
            x, half = spec[0], 1.15 if what == "gate" else spec[2] * 0.3
            shadow(img, cam, [(x - half, z), (x + half, z), (x + half - 1.6, z - 2.4), (x - half - 1.6, z - 2.4)])
    for _, what, spec in sorted(things, reverse=True):
        (gate if what == "gate" else plant)(img, cam, *spec)
    if not flying:
        blades(img, cam)
    img = img.rotate(roll, Image.BICUBIC)
    left, top = (side - w) // 2, (side - h) // 2
    img = img.crop((left, top, left + w, top + h))
    # a small lens: darker corners. The whole picture is a little darker than life, so that white text stands out
    corners = Image.radial_gradient("L").resize(size, Image.BICUBIC).point([round(232 - 80 * (v / 255) ** 2.2) for v in range(256)])
    return ImageChops.multiply(img, Image.merge("RGB", (corners,) * 3))


def backdrop(size, state):
    """The view at the tilt of a scene. A quad without speed lies in the grass."""
    big = view((round(size[0] * 1080 / size[1] * 1.5), 1620), state.get("roll", 0), state.get("pitch", 0), state.get("speed_kmh", 0) > 0)
    return big.resize(size, Image.LANCZOS)
