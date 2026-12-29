# -*- coding: utf-8 -*-
"""
PowerButton — smooth, anti-aliased power button widget rendered with Pillow.

VPN-style connect/disconnect button:
  * 4x supersampled rendering downscaled with LANCZOS -> crisp, smooth edges
  * soft radial glow that gently pulses while RUNNING
  * rotating spinner overlay while starting / stopping
  * press (scale-down) and hover (brightness) feedback

The widget owns its animation loop (30 fps tick) and only re-renders when
something actually changes, so the idle (Stopped) state costs no CPU.
"""

import math
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

SS = 4  # supersampling factor


def _hex(c):
    return (int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16))


def _lighten(c, t):
    """Blend a #rrggbb color toward white by t in [0, 1]."""
    rgb = _hex(c)
    return tuple(int(v + (255 - v) * t) for v in rgb)


class PowerButton(tk.Label):
    """A self-contained animated power button."""

    def __init__(self, master, size=118, bg="#20222a",
                 color_on="#3ddc84", color_busy="#ffb347", color_off="#565b68",
                 disc="#2a2d37", on_click=None, **kw):
        super().__init__(master, bg=bg, **kw)
        self._size = size
        self._bg = bg
        self._colors = {"on": color_on, "busy": color_busy, "off": color_off}
        self._disc = disc
        self._on_click = on_click

        self._state = "NOT_INSTALLED"
        self._busy = False
        self._hover = False
        self._scale = 1.0
        self._scale_target = 1.0
        self._pulse = 0.0
        self._spin = 0.0
        self._dirty = True

        self._base_cache = {}
        self._glow_cache = {}
        self._photo = None

        self.bind("<Button-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)

        self.after(33, self._tick)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def set_state(self, state, busy=False):
        """Update state; re-render immediately if something changed."""
        if state != self._state or busy != self._busy:
            self._state = state
            self._busy = busy
            self._dirty = True
            self._render()

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------
    def _press(self, _e=None):
        self._scale_target = 0.94

    def _release(self, _e=None):
        self._scale_target = 1.0
        if self._on_click:
            self._on_click()

    def _enter(self, _e=None):
        self._hover = True
        self.configure(cursor="hand2")

    def _leave(self, _e=None):
        self._hover = False
        self.configure(cursor="")

    # ------------------------------------------------------------------
    # Animation loop
    # ------------------------------------------------------------------
    def _tick(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return

        changed = False
        if self._busy:
            self._spin = (self._spin + 6.0) % 360.0
            changed = True
        elif self._state == "RUNNING":
            self._pulse = (self._pulse + 0.10) % (2.0 * math.pi)
            changed = True

        if abs(self._scale - self._scale_target) > 0.002:
            self._scale += (self._scale_target - self._scale) * 0.4
            changed = True
        elif self._scale != self._scale_target:
            self._scale = self._scale_target
            changed = True

        if self._dirty:
            changed = True
            self._dirty = False

        if changed:
            self._render()

        self.after(33, self._tick)

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------
    def _state_color(self):
        if self._busy:
            return self._colors["busy"]
        if self._state == "RUNNING":
            return self._colors["on"]
        return self._colors["off"]

    def _base(self, color, dim=False):
        """Anti-aliased button body (disc + ring + power icon) at SS res."""
        key = (color, self._hover, dim)
        if key in self._base_cache:
            return self._base_cache[key]

        s = self._size * SS
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        cx = s / 2.0
        rgb = _lighten(color, 0.16) if self._hover else _hex(color)
        if dim:
            # dim the icon/ring so the bright spinner arc stands out
            dc = _hex(self._disc)
            rgb = tuple(int(v + (w - v) * 0.62) for v, w in zip(rgb, dc))

        r = 37 * SS            # ring / disc radius
        rw = 4 * SS            # stroke width
        d.ellipse([cx - r, cx - r, cx + r, cx + r], fill=_hex(self._disc) + (255,))
        d.ellipse([cx - r, cx - r, cx + r, cx + r], outline=rgb, width=rw)

        # Power icon: arc with a gap at the top + vertical line, round caps.
        ir = 13.5 * SS
        icx, icy = cx, cx + 1.0 * SS
        iw = 4 * SS
        d.arc([icx - ir, icy - ir, icx + ir, icy + ir],
              start=-60, end=240, fill=rgb, width=iw)
        for a in (-60, 240):  # rounded arc caps
            px = icx + ir * math.cos(math.radians(a))
            py = icy + ir * math.sin(math.radians(a))
            d.ellipse([px - iw / 2, py - iw / 2, px + iw / 2, py + iw / 2],
                      fill=rgb)

        # Vertical line through the gap (pill shape).
        y1, y2 = icy - 22.0 * SS, icy - 2.0 * SS
        d.line([cx, y1, cx, y2], fill=rgb, width=iw)
        for y in (y1, y2):
            d.ellipse([cx - iw / 2, y - iw / 2, cx + iw / 2, y + iw / 2],
                      fill=rgb)

        self._base_cache[key] = img
        return img

    def _glow(self, color):
        """Soft radial halo at SS res (cached)."""
        if color in self._glow_cache:
            return self._glow_cache[color]

        small = self._size               # full display resolution
        img = Image.new("RGBA", (small, small), (0, 0, 0, 0))
        rgb = _hex(color)
        px = img.load()
        c = small / 2.0
        r0 = 37.0                        # halo hugs the ring
        limit = r0 + 20.0                # beyond this -> fully transparent
        for y in range(small):
            for x in range(small):
                dist = math.hypot(x - c, y - c)
                if dist > limit:
                    continue
                sigma = 8.0 if dist >= r0 else 4.5
                a = math.exp(-((dist - r0) / sigma) ** 2)
                px[x, y] = rgb + (int(200 * a),)
        img = img.resize((self._size * SS, self._size * SS), Image.LANCZOS)
        self._glow_cache[color] = img
        return img

    def _spinner(self, color):
        """Rotating arc overlay drawn on top of the ring."""
        s = self._size * SS
        img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        cx = s / 2.0
        r = 37 * SS
        iw = 4 * SS
        rgb = _hex(color)
        d.arc([cx - r, cx - r, cx + r, cx + r],
              start=self._spin, end=self._spin + 80.0, fill=rgb, width=iw)
        for a in (self._spin, self._spin + 80.0):
            px = cx + r * math.cos(math.radians(a))
            py = cx + r * math.sin(math.radians(a))
            d.ellipse([px - iw / 2, py - iw / 2, px + iw / 2, py + iw / 2],
                      fill=rgb)
        return img

    def _render(self):
        s = self._size * SS
        color = self._state_color()
        frame = Image.new("RGBA", (s, s), (0, 0, 0, 0))

        # Pulsing glow (only while RUNNING and idle).
        if self._state == "RUNNING" and not self._busy:
            t = 0.5 + 0.5 * math.sin(self._pulse - math.pi / 2)  # 0..1 ease
            factor = 0.35 + 0.65 * t
            glow = self._glow(color)
            alpha = glow.getchannel("A").point(lambda v: int(v * factor))
            g = glow.copy()
            g.putalpha(alpha)
            frame.alpha_composite(g)

        # Button body (with press scale); dimmed while the spinner runs.
        base = self._base(color, dim=self._busy)
        if abs(self._scale - 1.0) > 0.002:
            ns = max(2, int(round(s * self._scale)))
            body = base.resize((ns, ns), Image.LANCZOS)
            off = (s - ns) // 2
            frame.alpha_composite(body, (off, off))
        else:
            frame.alpha_composite(base)

        # Spinner while busy.
        if self._busy:
            frame.alpha_composite(self._spinner(color))

        img = frame.resize((self._size, self._size), Image.LANCZOS)
        self._photo = ImageTk.PhotoImage(img, master=self)
        self.configure(image=self._photo)