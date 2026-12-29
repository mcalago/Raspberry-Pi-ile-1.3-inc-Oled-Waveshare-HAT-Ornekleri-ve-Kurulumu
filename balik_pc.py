#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OLED Balık - PC simülatörü (Raspberry Pi olmadan denemek için).

Pencere, gerçek ekranla birebir aynı boyutta (128x64 piksel) açılır.
+ / - tuşlarıyla büyütüp küçültebilirsiniz (1x - 8x), 0 ile 1x'e dönersiniz.

Kullanım:   python balik_pc.py
Kontroller:
  Ok tuşları            : Joystick yukarı / aşağı / sol / sağ
  Enter veya Boşluk     : Joystick bas (menü aç / seç)
  A                     : KEY1 - Besle
  B                     : KEY2 - Oyna
  C                     : KEY3 - Temizle
  + / - / 0             : Yakınlaştırma (1x = gerçek 128x64)
  Esc                   : Çıkış
"""

import os
import sys
import time

import balik
from PIL import Image, ImageDraw, ImageTk

import tkinter as tk

SIM_SAVE_PATH = os.path.join(os.path.expanduser("~"), ".oled_balik_pc.json")
BG_COLOR = (6, 8, 12)
ON_COLOR = (170, 215, 255)
MIN_SCALE, MAX_SCALE = 1, 8

TITLE = ("OLED Balık 128x64  |  Ok tuşları: joystick  Enter: bas  "
         "A: Besle  B: Oyna  C: Temizle  +/-: zoom  Esc: çıkış")

KEY_MAP = {
    "Up": "up",
    "Down": "down",
    "Left": "left",
    "Right": "right",
    "Return": "press",
    "space": "press",
    "a": "a",
    "A": "a",
    "b": "b",
    "B": "b",
    "c": "c",
    "C": "c",
}
ZOOM_IN = ("plus", "equal", "KP_Add")
ZOOM_OUT = ("minus", "underscore", "KP_Subtract")
ZOOM_RESET = ("0", "KP_0")


def enable_dpi_awareness():
    """Windows'ta 1 pikselin gerçekten 1 ekran pikseli olmasını sağlar."""
    if os.name != "nt":
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


class Simulator(object):
    def __init__(self, root, save_path=SIM_SAVE_PATH):
        self.root = root
        root.title(TITLE)
        root.configure(bg="#05070a")
        root.resizable(False, False)

        self.game = balik.Game(balik.Pet(save_path))

        self.scale = 1
        self.canvas = tk.Canvas(root, width=balik.WIDTH, height=balik.HEIGHT,
                                bg="black", highlightthickness=0, bd=0)
        self.canvas.pack()
        self.apply_scale(1)

        self.photo = None
        self.pressed = set()
        self.last_frame = time.monotonic()
        self.last_save = time.monotonic()
        self.idle = 0.0
        self.dimmed = False

        root.bind("<KeyPress>", self.on_key_press)
        root.bind("<KeyRelease>", self.on_key_release)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.focus_force()

        self.tick()

    def apply_scale(self, scale):
        scale = max(MIN_SCALE, min(MAX_SCALE, scale))
        self.scale = scale
        w = balik.WIDTH * scale
        h = balik.HEIGHT * scale
        self.canvas.config(width=w, height=h)
        self.root.geometry("{}x{}".format(w, h))

    def on_key_press(self, ev):
        key = ev.keysym
        if key == "Escape":
            self.on_close()
            return
        if key in self.pressed:
            return  # tuş basılı tutulurken tekrar tetikleme
        self.pressed.add(key)
        self.idle = 0.0
        if self.dimmed:
            self.dimmed = False

        if key in ZOOM_IN:
            self.apply_scale(self.scale + 1)
            return
        if key in ZOOM_OUT:
            self.apply_scale(self.scale - 1)
            return
        if key in ZOOM_RESET:
            self.apply_scale(1)
            return

        action = KEY_MAP.get(key)
        if action:
            self.game.handle_event(action)

    def on_key_release(self, ev):
        self.pressed.discard(ev.keysym)

    def to_photo(self):
        img = Image.new("1", (balik.WIDTH, balik.HEIGHT), 1)
        draw = ImageDraw.Draw(img)
        self.game.render(draw)

        lit = ON_COLOR
        if self.dimmed:
            lit = tuple(int(c * 0.3) for c in ON_COLOR)

        rgb = Image.new("RGB", (balik.WIDTH, balik.HEIGHT), BG_COLOR)
        pixels = img.load()
        out = rgb.load()
        for y in range(balik.HEIGHT):
            for x in range(balik.WIDTH):
                if pixels[x, y] == 0:
                    out[x, y] = lit

        w = balik.WIDTH * self.scale
        h = balik.HEIGHT * self.scale
        if self.scale != 1:
            rgb = rgb.resize((w, h), Image.NEAREST)
        return ImageTk.PhotoImage(rgb)

    def tick(self):
        now = time.monotonic()
        dt = now - self.last_frame
        self.last_frame = now

        self.game.update(dt)
        self.idle += dt
        if not self.dimmed and self.idle > 120.0:
            self.dimmed = True

        self.photo = self.to_photo()
        if self.canvas.find_all():
            self.canvas.itemconfig(self.canvas.find_all()[0], image=self.photo)
        else:
            self.canvas.create_image(0, 0, anchor="nw", image=self.photo)

        if now - self.last_save > 20.0:
            self.last_save = now
            self.game.pet.save()

        if self.game.running:
            self.root.after(50, self.tick)
        else:
            self.on_close()

    def on_close(self):
        try:
            self.game.pet.save()
        finally:
            self.root.destroy()


def main():
    save_path = SIM_SAVE_PATH
    if "--save" in sys.argv:
        try:
            save_path = sys.argv[sys.argv.index("--save") + 1]
        except IndexError:
            pass
    enable_dpi_awareness()
    root = tk.Tk()
    sim = Simulator(root, save_path)
    if "--smoke" in sys.argv:
        root.after(600, sim.on_close)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
