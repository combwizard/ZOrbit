"""ring.py: the cheaper open animation of issue #211. The static layer's fade-in, breath's halo and the blurred slots
of ripple, breath and mist must look as they did, drawn the way they were before."""
import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFilter

import ring
from test_ring import empty_sprite_cache, make_menu, make_ring, sized_fan_menu  # noqa: F401  (the fixture clears the caches)


def ready(menu=None, scale=1.5, **cfg):
    r = make_ring(menu or make_menu(8), **cfg)
    r._geometry(scale)
    r._relayout()
    r._prepare()
    r.t0 = 1000.0
    return r


def worst(a, b):
    """The largest channel difference of two RGBA pictures as they are shown: over a dark background."""
    out = []
    for im in (a, b):
        bg = Image.new("RGBA", im.size, (30, 32, 36, 255))
        bg.alpha_composite(im)
        out.append(bg)
    return max(hi for lo, hi in ImageChops.difference(*out).getextrema())


def old_static_faded(static, a):
    """What _base did before: _fade, then the alpha of the drawn pixels raised to at least 1."""
    faded = ring._fade(static, a)
    layer = faded.copy() if faded is not None else Image.new("RGBA", static.size, (0, 0, 0, 0))
    layer.putalpha(ImageChops.lighter(layer.getchannel("A"), static.getchannel("A").point(lambda v: 1 if v else 0)))
    return layer


@pytest.mark.parametrize("a", [0.0, 0.0005, 0.17, 0.5, 0.83, 0.999, 1.0])
def test_the_static_layer_fades_in_exactly_as_before(a):
    r = ready()
    static = r._static()
    assert r._static_faded(static, a).tobytes() == old_static_faded(static, a).tobytes()


def test_the_fading_base_is_what_it_was_and_keeps_the_click_disc():
    r = ready()
    static = r._static()
    for el in (0, 40, 99):
        old = Image.new("RGBA", r.size, (0, 0, 0, 0))
        hr = r.rsize // 2
        ring._blit(old, old_static_faded(static, el / 100), r.centre[0] - hr, r.centre[1] - hr)
        new = r._base(el)
        assert new.tobytes("raw", "BGRa") == old.tobytes("raw", "BGRa")    # what UpdateLayeredWindow is given
        assert new.getchannel("A").getbbox() == static.getchannel("A").getbbox()
    assert r._base(500).tobytes() == static.tobytes()
    assert r._base(500) is not r._base(500)                                 # a copy each time: frames draw on it


def test_with_a_fan_open_the_base_keeps_the_fans_hit_surface():
    menu, sub = sized_fan_menu()
    r = make_ring(menu)
    r.submenus = lambda mid: sub if mid == "s" else None
    r._geometry(1.0)
    r._relayout()
    r._prepare()
    r.t0 = 1000.0
    r._set_open((1,), 1000.0)
    assert r.open == [1]
    fan = r._open_fans()[0]
    x, y = (int(r.centre[0] + p) for p in fan.pos[0])
    for el in (50, 500):
        canvas = r._base(el)
        assert canvas.size == r.size
        assert canvas.getpixel((x, y))[3] >= 1                             # clicks on the fan's slots land here
    assert r._hit_surface() is r._hit_surface()                             # kept while the same fans are open


def test_the_hit_surface_follows_the_fans_that_are_open():
    menu, sub = sized_fan_menu()
    menu.items[2] = menu.items[1]                  # two slots that open the same fan, at different places

    def fresh(path):
        r = make_ring(menu)
        r.submenus = lambda mid: sub if mid == "s" else None
        r._geometry(1.0)
        r._relayout()
        r._prepare()
        r.t0 = 1000.0
        if path:
            r._set_open(path, 1000.0)
        return r

    r = fresh(())
    for path in ((1,), (), (2,), (1,)):
        r._set_open(path, 1000.0)
        want = fresh(path)
        assert r.size == want.size and r.centre == want.centre
        assert r._hit_surface().tobytes() == want._hit_surface().tobytes()
        assert r._base(500).tobytes() == want._base(500).tobytes()


def old_halo(r, canvas_size, rad):
    cx, cy = r.centre
    halo = Image.new("RGBA", canvas_size, (0, 0, 0, 0))
    ImageDraw.Draw(halo).ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=ring._rgba(r.c_hub, 0.12))
    return halo.filter(ImageFilter.GaussianBlur(rad * 0.35 + 1))


@pytest.mark.parametrize("p", [0.02, 0.1, 0.4, 0.8, 1.0])
def test_breaths_halo_looks_as_it_did(p):
    r = ready(menu=make_menu(8))
    rad = 120 * r.scale * p
    halo, (hx, hy) = r._halo(rad)
    new = Image.new("RGBA", r.size, (0, 0, 0, 0))
    ring._blit(new, halo, r.centre[0] + hx, r.centre[1] + hy)
    assert worst(new, old_halo(r, r.size, rad)) <= 4
    assert max(halo.size) <= 2 * (rad + 2.5 * (rad * 0.35 + 1)) + 12        # only the disc and the blur's reach


def detailed_sprite(n=120):
    """A slot picture with fine detail: thin light lines and a letter on a dark disc, harder to blur at half size
    than any brush picture."""
    im = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((4, 4, n - 4, n - 4), fill=(40, 42, 46, 255), outline=(220, 220, 220, 255), width=2)
    for x in range(20, n - 20, 7):
        d.line((x, 24, x, n - 24), fill=(235, 235, 235, 255), width=1)
    d.text((n // 2 - 4, n // 2 - 6), "T", fill=(255, 255, 255, 255))
    return im


@pytest.mark.parametrize("blur", [ring.BLUR_HALF_AT, 5.0, 9.0, 15.0])
@pytest.mark.parametrize("which", ["slot", "detailed"])
def test_a_slot_blurred_at_half_size_looks_as_it_did(blur, which):
    spr = ready().sprites[0][0] if which == "slot" else detailed_sprite()
    wk = int(spr.size[0] * 0.9)
    old = spr.resize((wk, wk), Image.BILINEAR).filter(ImageFilter.GaussianBlur(blur))
    new = ring._blurred_small(spr, wk, blur)
    assert new.size == old.size
    # At full opacity. The starter menus' pictures come within 13 at BLUR_HALF_AT; fine lines a little more. While
    # a slot is that blurred it is still fading in or moving, so less is seen.
    assert worst(new, old) <= (14 if which == "slot" else 24)


def test_a_small_blur_is_still_done_at_full_size(monkeypatch):
    r = ready()
    calls = []
    monkeypatch.setattr(ring, "_blurred_small", lambda *a: calls.append(a))
    canvas = Image.new("RGBA", r.size, (0, 0, 0, 0))
    r._draw_disc(canvas, ((), 0), r.sprites[0], 100, 100, 1.0, 1.0, 0.0, 0, ring.BLUR_HALF_AT - 0.1)
    assert not calls
    r._draw_disc(canvas, ((), 0), r.sprites[0], 100, 100, 1.0, 1.0, 0.0, 0, ring.BLUR_HALF_AT)
    assert len(calls) == 1
    r._draw_disc(canvas, ((), 0), r.sprites[0], 100, 100, 1.0, 1.0, 0.0, 40, ring.BLUR_HALF_AT)
    assert len(calls) == 1                                                  # a turned slot: the full-size path
