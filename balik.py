#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
OLED Balık - Waveshare 1.3" SH1106 OLED HAT (128x64) için sanal balık dostu.

Çalıştırma:   sudo python3 balik.py
Kontroller:
  KEY1 (GPIO 21)          : Besle
  KEY2 (GPIO 20)          : Oyna
  KEY3 (GPIO 16)          : Temizle
  Joystick bas             : Menü (2 sütun: Besle/Oyna/Temizle | Uyut/İstatistik/Çıkış)
  Joystick sol / sağ       : Akvaryum -> İstatistik -> Saat -> SSH (IP) ekranları
  Menüde yön tuşları       : Gezinme, joystick bas / KEY1: onay, KEY2: kapat

Balığın 4 ihtiyacı vardır: Yemek, Mutluluk, Temizlik, Enerji.
İhtiyaçlar zamanla azalır. Oyun kapatılsa bile balık yaşamaya devam eder
(2 saate kadar yokluk telafi edilir).

Yaşam döngüsü: İlk açılışta bir yumurta olur (10 dk, bakım dokunuşları
hızlandırır). Yumurta çatlar: Bebek (1 gün) -> Genç (5 gün) -> Yetişkin.
60 günden sonra İhtiyar olur. 90 günü doldurunca yaşlılıktan, çok uzun
süre bakımsız kalırsa bakımsızlıktan ölür. Ardından yeni bir yumurta
belirir: yavru rastgele tatlı bir isim alır ve ebeveynini hatırlar.

Balık sahiplerini tanır: Tuğçe anne ve Can baba. Kendi diliyle konuşur.
Özel günleri bilir (1 Ocak, 23 Nisan, 1 Mayıs, 19 Mayıs, 15 Temmuz,
30 Ağustos, 29 Ekim, Ramazan/Şeker Bayramı, Kurban Bayramı,
Anneler/Babalar Günü, kendi doğum günü). O gün ekranda
bayrak/ay-yıldız/kalp/pasta/konfeti olur, bir gün önceden haber verir,
bayramı kendi mizahıyla kutlar; bayramın kaçıncı günü olduğunu söyler.

Balık akıllıdır: gece 23:00-07:00 arası kendi kendine uyur, sabah uyanır;
enerjisi biterse gündüz kestirir; ihtiyacına göre farklı yüzer, göz kırpar,
mutluysa arada bir sevinç zıplaması yapar.
Yem atınca uzaktan fark edip ona döner, yaklaşır, ısırır ve çiğner.
Temizlerken camı soldan sağa siler, kiri süpürür ve parıltılar saçar.
Oyun oynarken yukarıdan top düşer, balık topla oynar; süre bitince topu
yukarı fırlatıp takla atar. Kirliyken üzerinde lekeler olur ve mutsuz görünür.
İstatistik, Saat ve SSH ekranları 20 saniye boşta kalınca akvaryuma döner.
Menünün altında ve ayrı SSH ekranında cihazın IP adresi yazar.
"""

import datetime
import json
import math
import os
import random
import html
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import signal
import shutil
import time

from PIL import Image, ImageDraw, ImageFont

try:
    import RPi.GPIO as GPIO
    import SH1106
    HAS_HW = True
except Exception:
    GPIO = None
    SH1106 = None
    HAS_HW = False

# --------------------------------------------------------------------------
# Sabitler
# --------------------------------------------------------------------------
WIDTH, HEIGHT = 128, 64
INK, BG = 0, 255          # 1-bit görüntüde 0 = yanan piksel (ışık), 255 = kapalı

# GPIO pinleri (Waveshare 1.3inch OLED HAT)
PIN_UP, PIN_DOWN, PIN_LEFT, PIN_RIGHT, PIN_PRESS = 6, 19, 5, 26, 13
PIN_KEY1, PIN_KEY2, PIN_KEY3 = 21, 20, 16

VIEW_TANK, VIEW_STATS, VIEW_CLOCK, VIEW_INFO = 0, 1, 2, 3
NUM_VIEWS = 5
NIGHT_SCREEN_OFF = False  # gece uyurken ekran tamamen kapanır
SAVE_PATH = os.path.join(os.path.expanduser("~"), ".oled_balik.json")

# Sahipler (mesajlarda "Tuğçe anne", "Can baba" diye seslenir)
OWNER_MOM = "Tuğçe"
OWNER_DAD = "Can"
DEFAULT_NAME = "Bıdık"
# Ölen balıktan sonra doğan yavrulara rastgele verilen tatlı isimler
CHILD_NAMES = (
    "Boncuk", "Pamuk", "Maviş", "Fıstık", "Zıpzıp", "İnci", "Mercan",
    "Köpük", "Lokum", "Kurabiye", "Pıtırcık", "Fındık", "Badem",
    "Karamel", "Limon", "Zeytin", "Yıldız", "Damla", "Bulut", "Şeker",
    "Papatya", "Fırfır", "Bisküvi", "Kestane", "Deniz", "Yağmur",
)

# Yaşam döngüsü (yavaş tempo)
EGG_HATCH_S = 10 * 60.0       # yumurta: 10 dakika (cihaz açıkken)
EGG_TOUCH_BONUS = 45.0        # her bakım dokunuşu 45 sn kısaltır
BABY_S = 60 * 86400.0  # japon balığı ölçeği
JUVENILE_S = 365 * 86400.0  # japon balığı ölçeği
ELDER_S = 8 * 365 * 86400.0  # japon balığı ölçeği
LIFESPAN_S = 12 * 365 * 86400.0  # japon balığı ölçeği
NEGLECT_LOW = 6.0             # açlık/mutluluk/temizlik bu değerin altındaysa
NEGLECT_LIMIT_S = 6 * 3600.0  # 6 saat (cihaz açıkken) bakımsız kalırsa ölüm
HATCH_ANIM_S = 1.8
SHELL_S = 4.0
MEMORIAL_S = 9.0              # veda ekranı süresi (tuşla atlanabilir)

# Arayüz
VIEW_RETURN_S = 20.0          # İstatistik/Saat/SSH ekranı boşta akvaryuma döner
MENU_RETURN_S = 30.0          # Menü boşta kapanır

# Top oyunu
BALL_PLAY_S = 10.0
BALL_EXIT_S = 1.1

STAGE_TR = {
    "egg": "Yumurta",
    "baby": "Bebek",
    "juvenile": "Genç",
    "adult": "Yetişkin",
    "elder": "İhtiyar",
    "dead": "Melek",
}

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _font(filename, size):
    try:
        return ImageFont.truetype(os.path.join(BASE_DIR, filename), size)
    except Exception:
        return ImageFont.load_default()


FONT = "px"
FONT_SM = "px"
FONT_TINY = "px"
FONT_BIG = _font("digital-7.mono.ttf", 34)
# IP icin buyuk piksel font (sadece rakam/nokta), sigmazsa Font.ttf'e duser
FONT_IP_LIST = ([_font("Minecraft.ttf", 16)]
                + [_font("Font.ttf", s) for s in (15, 14, 13, 12, 11, 10, 9)])


# --- Gömülü Türkçe piksel font (5x7, sütun verisi, ASCII 32-126) ---
_F = (
 "0000000000 00005F0000 0007000700 147F147F14 242A7F2A12 2313086462 3649552250 0005030000 "
 "001C224100 0041221C00 14083E0814 08083E0808 0050300000 0808080808 0060600000 2010080402 "
 "3E5149453E 00427F4000 4261514946 2141454B31 1814127F10 2745454539 3C4A494930 0171090503 "
 "3649494936 064949291E 0036360000 0056360000 0814224100 1414141414 0041221408 0201510906 "
 "324979413E 7E1111117E 7F49494936 3E41414122 7F4141221C 7F49494941 7F09090901 3E4149497A "
 "7F0808087F 00417F4100 2040413F01 7F08142241 7F40404040 7F020C027F 7F0408107F 3E4141413E "
 "7F09090906 3E4151215E 7F09192946 4649494931 01017F0101 3F4040403F 1F2040201F 3F4038403F "
 "6314081463 0708700807 6151494543 007F414100 0204081020 0041417F00 0402010204 4040404040 "
 "0001020400 2054545478 7F48444438 3844444420 384444487F 3854545418 087E090102 0C5252523E "
 "7F08040478 00447D4000 2040443D00 7F10284400 00417F4000 7C04180478 7C08040478 3844444438 "
 "7C14141408 081414187C 7C08040408 4854545420 043F444020 3C4040207C 1C2040201C 3C4030403C "
 "4428102844 0C5050503C 4464544C44 0008364100 00007F0000 0041360800 1008081008").split()
_TR = {"ç": ("c", "ced"), "Ç": ("C", "ced"), "ş": ("s", "ced"), "Ş": ("S", "ced"),
       "ğ": ("g", "breve"), "Ğ": ("G", "breve"), "ö": ("o", "dots"), "Ö": ("O", "dots"),
       "ü": ("u", "dots"), "Ü": ("U", "dots"), "İ": ("I", "dot"), "ı": ("i", "nodot"),
       "â": ("a", "hat"), "î": ("i", "ihat")}
_MARKS = {"ced": ((2, 9), (1, 10)), "breve": ((1, 0), (2, 1), (3, 0)), "dots": ((1, 0), (3, 0)),
          "dot": ((2, 0),), "hat": ((1, 1), (2, 0), (3, 1)), "nodot": (), "ihat": ((1, 1), (2, 0), (3, 1))}
_GLYPHS = {}


def _glyph(ch):
    """(genişlik, piksel listesi); harfin gövdesi y=2..8 arasındadır."""
    if ch not in _GLYPHS:
        base, mark = _TR.get(ch, (ch, None))
        i = ord(base) - 32
        data = bytes.fromhex(_F[i if 0 <= i < len(_F) else ord("?") - 32])
        px = [(x, y + 2) for x, col in enumerate(data) for y in range(7) if col >> y & 1]
        if base in "gy":  # kuyruklu harfler satırın altına iner
            px = [(0, 5), (0, 6), (4, 4), (4, 5), (4, 6), (4, 7), (4, 8), (4, 9),
                  (1, 7), (2, 7), (3, 7), (1, 10), (2, 10), (3, 10)]
            px += [(1, 4), (2, 4), (3, 4)] if base == "g" else [(0, 4)]
        if mark in ("nodot", "ihat"):
            px = [p for p in px if p[1] > 2]
        px += _MARKS.get(mark, ())
        if px:
            left = min(x for x, _ in px)
            px = [(x - left, y) for x, y in px]
        _GLYPHS[ch] = (max(x for x, _ in px) + 1 if px else 2, px)
    return _GLYPHS[ch]


def px_width(text):
    return sum(_glyph(c)[0] + 1 for c in text) - 1 if text else 0


def ptext(draw, xy, text, font=None, fill=0):
    if font != "px":
        draw.text(xy, text, font=font, fill=fill)
        return
    x, y = int(xy[0]), max(1, int(xy[1]))  # üstteki noktalar kesilmesin
    for c in text:
        w, px = _glyph(c)
        for dx, dy in px:
            draw.point((x + dx, y + dy - 1), fill=fill)
        x += w + 1


def get_local_ip():
    """Cihazin yerel IP adresini bulur (Pi ve PC'de calisir)."""
    try:
        import socket
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
        finally:
            s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    try:
        import socket
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    return ""


def get_ssh_user():
    try:
        if os.environ.get("SUDO_USER"):
            return os.environ["SUDO_USER"]
        import getpass
        return getpass.getuser()
    except Exception:
        return "pi"


def get_hostname():
    try:
        import socket
        return socket.gethostname()
    except Exception:
        return "raspberrypi"

# 8x8 HUD ikonları ('#' = yanan piksel)
ICONS_8 = {
    "food": [
        "...##...",
        "..#.#...",
        ".######.",
        "########",
        "########",
        "########",
        ".######.",
        "..####..",
    ],
    "heart": [
        ".##..##.",
        "########",
        "########",
        "########",
        ".######.",
        "..####..",
        "...##...",
        "........",
    ],
    "drop": [
        "...##...",
        "...##...",
        "..####..",
        ".######.",
        "########",
        "########",
        ".######.",
        "..####..",
    ],
    "bolt": [
        "...###..",
        "..###...",
        ".###....",
        "#######.",
        "...###..",
        "..###...",
        ".###....",
        "##......",
    ],
}

# 6x6 balık yanındaki durum balonu ikonları
ICONS_6 = {
    "food": [
        "..#...",
        ".###..",
        "#####.",
        "#####.",
        "#####.",
        ".###..",
    ],
    "heart": [
        ".##.##",
        "######",
        "######",
        ".####.",
        "..##..",
        "......",
    ],
    "drop": [
        "..##..",
        ".####.",
        "######",
        "######",
        "######",
        ".####.",
    ],
}

MOOD_EXPR = {
    "hungry": "hungry", "lonely": "sad", "dirty": "dirty", "tired": "tired",
    "sleep": "sleep", "happy": "happy", "ok": "ok",
}

EMOTE_ICON = {
    "hungry": "food",
    "lonely": "heart",
    "dirty": "drop",
    "tired": "z",
    "happy": "heart",
}


def text_len(draw, text, font):
    if font == "px":
        return px_width(text)
    return draw.textlength(text, font=font)


def fit_font(draw, text, fonts, max_width):
    """Metin max_width'e sığan en büyük fontu seçer."""
    for f in fonts:
        if text_len(draw, text, f) <= max_width:
            return f
    return fonts[-1]


def draw_centered(draw, text, font, y, fill=INK):
    w = text_len(draw, text, font)
    ptext(draw, ((WIDTH - w) / 2.0, y), text, font=font, fill=fill)
    return w


def draw_bitmap(d, bitmap, x, y, fill=INK):
    for row_i, row in enumerate(bitmap):
        for col_i, ch in enumerate(row):
            if ch == "#":
                d.point((x + col_i, y + row_i), fill=fill)


def draw_heart(d, x, y, s=4, fill=INK):
    x, y = int(round(x)), int(round(y))
    d.ellipse((x - s, y - s, x, y), fill=fill)
    d.ellipse((x, y - s, x + s, y), fill=fill)
    d.polygon([(x - s, y - 1), (x + s, y - 1), (x, y + s)], fill=fill)


def draw_sparkle(d, x, y, s=2, fill=INK):
    x, y = int(round(x)), int(round(y))
    d.line((x - s, y, x + s, y), fill=fill)
    d.line((x, y - s, x, y + s), fill=fill)
    if s >= 3:
        d.point((x - 1, y - 1), fill=fill)
        d.point((x + 1, y + 1), fill=fill)
        d.point((x - 1, y + 1), fill=fill)
        d.point((x + 1, y - 1), fill=fill)


# --------------------------------------------------------------------------
# Özel günler ve balığın kendi dili
# --------------------------------------------------------------------------
# Dini bayramlar (Diyanet takvimine yakın tablo; yıl sonuna kadar güncellenebilir)
RAMAZAN_BAYRAMI = {
    2026: (3, 20), 2027: (3, 10), 2028: (2, 27), 2029: (2, 15),
    2030: (2, 5), 2031: (1, 25), 2032: (1, 14),
}
KURBAN_BAYRAMI = {
    2026: (5, 27), 2027: (5, 17), 2028: (5, 5), 2029: (4, 24),
    2030: (4, 14), 2031: (4, 3), 2032: (3, 22),
}

# "visual": akvaryumda görünen süs (flag, crescent, heart, cake, confetti)
SPECIAL_DEFS = {
    "yilbasi": {
        "name": "Yılbaşı", "short": "Yılbaşı", "visual": "confetti",
        "today": [
            "Yeni yıl kutlu olsun, cik cik!",
            "Mutlu yıllar! Yeni yıl geldi!",
            "Yeni yıl! Havai fişek gibiyim!",
            "Parti şapkamla geziyorum, cik!",
            "Kar yağıyor, mutlu yıllar!",
        ],
        "eve": [
            "Yarın yılbaşı! Parti var mı?",
            "Yarın yeni yıl! Hazır mısınız?",
            "Yarın yılbaşı! Havai fişek var!",
        ],
    },
    "cocuk": {
        "name": "23 Nisan Çocuk Bayramı", "short": "23 Nisan", "visual": "flag",
        "today": [
            "23 Nisan kutlu olsun, cik cik!",
            "Çocuk bayramı! Yaşasın, cik cik!",
            "Bugün 23 Nisan, bayrak açtım!",
        ],
        "eve": [
            "Yarın 23 Nisan! Bayrak hazır mı?",
            "Yarın Çocuk Bayramı, cik cik!",
        ],
    },
    "emek": {
        "name": "1 Mayıs Emek ve Dayanışma Günü", "short": "1 Mayıs", "visual": "flag",
        "today": [
            "Emek bayramı kutlu olsun, cik!",
            "1 Mayıs kutlu olsun, blub!",
            "İşçi bayramı! Bayrak açtım!",
        ],
        "eve": [
            "Yarın 1 Mayıs! Emek bayramı!",
            "Yarın 1 Mayıs, bayrak hazır!",
        ],
    },
    "genclik": {
        "name": "19 Mayıs Gençlik ve Spor Bayramı", "short": "19 Mayıs", "visual": "flag",
        "today": [
            "19 Mayıs kutlu olsun, cik!",
            "Gençlik bayramı! Ben de gencim!",
            "Atatürk'ü saygıyla anıyorum!",
        ],
        "eve": [
            "Yarın 19 Mayıs! Gençlik bayramı!",
            "Yarın 19 Mayıs, bayrak hazır!",
        ],
    },
    "demokrasi": {
        "name": "15 Temmuz Demokrasi ve Millî Birlik Günü", "short": "15 Temmuz", "visual": "flag",
        "today": [
            "15 Temmuz Demokrasi Günü!",
            "Demokrasi bayramı kutlu olsun!",
            "Bayrağım bugün gururla dalgalı!",
        ],
        "eve": [
            "Yarın 15 Temmuz! Bayrak hazır!",
            "Yarın Demokrasi Günü, cik!",
        ],
    },
    "zafer": {
        "name": "30 Ağustos Zafer Bayramı", "short": "30 Ağustos", "visual": "flag",
        "today": [
            "30 Ağustos Zafer Bayramı!",
            "Zafer bayramı kutlu olsun!",
            "Bayrağım dalgalanıyor, cik cik!",
            "Blub! Bayrak açıldı, yaşasın!",
        ],
        "eve": [
            "Yarın Zafer Bayramı, hazır ol!",
            "Yarın 30 Ağustos! Bayrağım hazır!",
        ],
    },
    "cumhuriyet": {
        "name": "29 Ekim Cumhuriyet Bayramı", "short": "29 Ekim", "visual": "flag",
        "today": [
            "29 Ekim Cumhuriyet Bayramı!",
            "Cumhuriyet bayramı kutlu olsun!",
            "Bayrağım dalgalanıyor, cik cik!",
            "Yaşasın Cumhuriyet, cik cik!",
        ],
        "eve": [
            "Yarın 29 Ekim! Cumhuriyet bayramı!",
            "Yarın Cumhuriyet Bayramı, hazır ol!",
        ],
    },
    "ramazan": {
        "name": "Ramazan Bayramı", "short": "Ramazan Bayramı", "visual": "crescent",
        "today": [
            "Ramazan Bayramı'nın {day} günü!",
            "Şeker Bayramı! {day} gün, cik cik!",
            "Bayramın {day} günü, şeker nerede?",
            "Cik cik! Şeker Bayramı, {day} gün!",
        ],
        "last": [
            "Şeker Bayramı'nın son günü, cik!",
            "Bayramın son günü, şekerim bitti!",
        ],
        "eve": [
            "Yarın Ramazan Bayramı! Cik cik!",
            "Yarın Şeker Bayramı! Şeker var mı?",
        ],
    },
    "kurban": {
        "name": "Kurban Bayramı", "short": "Kurban Bayramı", "visual": "crescent",
        "today": [
            "Kurban Bayramı'nın {day} günü!",
            "Bayramın {day} günü, cik cik!",
            "Kurban Bayramı! {day} gün, blub!",
            "Bayram {day} gün sürüyor, cik cik!",
        ],
        "last": [
            "Kurban Bayramı'nın son günü, cik!",
            "Bayramın son günü, blub blub!",
        ],
        "eve": [
            "Yarın Kurban Bayramı! Cik cik!",
            "Yarın bayram! Bayramlık hazır mı?",
        ],
    },
    "anneler": {
        "name": "Anneler Günü", "short": "Anneler Günü", "visual": "heart",
        "today": [
            "Anneler Günü! {mom} anne, canım!",
            "{mom} anne, seni çok seviyorum!",
            "Anneciğim, günün kutlu olsun!",
        ],
        "eve": [
            "Yarın Anneler Günü! {mom} anne!",
            "Yarın Anneler Günü, kalp hazır!",
        ],
    },
    "babalar": {
        "name": "Babalar Günü", "short": "Babalar Günü", "visual": "heart",
        "today": [
            "Babalar Günü! {dad} baba, canım!",
            "{dad} baba, seni çok seviyorum!",
            "Babacığım, günün kutlu olsun!",
        ],
        "eve": [
            "Yarın Babalar Günü! {dad} baba!",
            "Yarın Babalar Günü, kalp hazır!",
        ],
    },
    "dogum": {
        "name": "Doğum Günü", "short": "Doğum Günü", "visual": "cake",
        "today": [
            "İyi ki doğdum! Yaşasın ben!",
            "Bugün benim doğum günüm, cik!",
            "Pasta var mı? Mumları üfleyeyim!",
        ],
        "eve": [
            "Yarın benim doğum günüm! Cik cik!",
            "Yarın doğum günüm! Pasta var mı?",
        ],
    },
}

# Balığın kendi diliyle kısa cümleleri ({who} = "Tuğçe anne" / "Can baba")
LINES = {
    "feed": [
        "Yemek geliyor!",
        "{who}, yemek geliyor!",
        "Cik cik! Yemek!",
        "Karnım zil çaldı!",
        "{who}, karnım acıktı!",
    ],
    "nom": [
        "Nom nom!",
        "Nom nom! Cik cik!",
        "Çıtır çıtır, nom nom!",
        "Annemin yemeği gibi!",
    ],
    "play": [
        "Top geliyor, cik!",
        "Yaşasın, top geldi!",
        "{who}, top oynayalım!",
        "Topu yakalayacağım!",
    ],
    "play_done": [
        "Top dışarı! Cik cik!",
        "Gol! Top gitti!",
        "Topu dışarı attım!",
        "Hoşça kal top, cik cik!",
    ],
    "clean": [
        "Temizlik zamanı!",
        "Köpük, fırça, cik cik!",
        "{who}, temizlik vakti!",
        "Pırıl pırıl olacağım!",
    ],
    "clean_done": [
        "Pırıl pırıl!",
        "Işıl ışıl oldum!",
        "Parladım, cik cik!",
    ],
    "sleep": [
        "Uykum geldi... İyi geceler.",
        "{who}, iyi geceler...",
        "Gözlerim kapanıyor, cik...",
    ],
    "wake": [
        "Günaydın!",
        "Günaydın {who}!",
        "Cik cik! Günaydın!",
    ],
    "egg": [
        "Yumurta ısınıyor...",
        "İçeriden tık tık!",
        "Az kaldı, çatlayacağım!",
        "Cik cik? Daha yumurtadayım!",
        "Sıcacık oldum, cik!",
    ],
    "hatch": [
        "Merhaba! Ben {name}!",
        "Cik cik! Ben {name}!",
        "Merhaba! {name} geldi!",
    ],
    "stage_juvenile": [
        "Büyüdüm! Artık gencim!",
        "Cik cik! Büyüdüm, genç oldum!",
    ],
    "stage_adult": [
        "Büyüdüm! Artık yetişkinim!",
        "Cik cik! Kocaman oldum!",
    ],
    "stage_elder": [
        "Yaşlandım ama tatlıyım!",
        "İhtiyar balık oldum, cik!",
    ],
    "rebirth_egg": [
        "Yeni bir yumurta belirdi!",
        "Küçük bir yumurta geliyor...",
    ],
}

# Ölen ebeveyni anan cümleler ({parent} = ebeveynin adı)
PARENT_LINES = (
    "Annem {parent} gibi yüzerim, cik!",
    "Annem {parent} kalbimde yaşıyor.",
    "Annem {parent} bayram severdi!",
    "Annem {parent} gibi tatlıyım, cik!",
    "Annem {parent} hep gülerdi, blub!",
)

# Cihaz kapalıyken kaçırılan özel günü sonradan anar ({short} = kısa gün adı)
MISSED_LINES = (
    "Dün {short} kaçırdım!",
    "Dün {short} vardı, cik!",
    "Dün {short} idi, cik!",
)
# Kaçırılan çok günlük bayramın kaçıncı günü olduğunu söyler ({day} = "2.")
MISSED_BAYRAM_LINES = (
    "Dün bayramın {day} günüydü, cik!",
    "Dün bayramın {day} günü kaçtı!",
)


def _nth_weekday(year, month, weekday, n):
    """Ayın n. hafta günü (weekday: Pazartesi=0 ... Pazar=6)."""
    first = datetime.date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + datetime.timedelta(days=offset + 7 * (n - 1))


def _bayram_day(d, table, days):
    """Bayramın kaçıncı günü (1..days); bayram değilse 0."""
    md = table.get(d.year)
    if not md:
        return 0
    try:
        start = datetime.date(d.year, md[0], md[1])
    except ValueError:
        return 0
    diff = (d - start).days
    if 0 <= diff < days:
        return diff + 1
    return 0


def special_on(d, hatched_at=None):
    """Verilen tarih özel gün mü? Bilgi sözlüğü ya da None döner."""
    key = None
    day_no = 0
    total_days = 0
    md = (d.month, d.day)
    if md == (1, 1):
        key = "yilbasi"
    elif md == (4, 23):
        key = "cocuk"
    elif md == (5, 1):
        key = "emek"
    elif md == (5, 19):
        key = "genclik"
    elif md == (7, 15):
        key = "demokrasi"
    elif md == (8, 30):
        key = "zafer"
    elif md == (10, 29):
        key = "cumhuriyet"
    elif d == _nth_weekday(d.year, 5, 6, 2):
        key = "anneler"
    elif d == _nth_weekday(d.year, 6, 6, 3):
        key = "babalar"
    else:
        n = _bayram_day(d, RAMAZAN_BAYRAMI, 3)
        if n:
            key, day_no, total_days = "ramazan", n, 3
        else:
            n = _bayram_day(d, KURBAN_BAYRAMI, 4)
            if n:
                key, day_no, total_days = "kurban", n, 4
    if key is None and hatched_at:
        try:
            hb = datetime.date.fromtimestamp(hatched_at)
            if d > hb and (d.month, d.day) == (hb.month, hb.day):
                key = "dogum"
        except Exception:
            pass
    if key is None:
        return None
    info = SPECIAL_DEFS[key]
    return {
        "key": key,
        "name": info["name"],
        "short": info.get("short", info["name"]),
        "visual": info["visual"],
        "today": list(info["today"]),
        "last": list(info.get("last", ())),
        "eve": list(info["eve"]),
        "date": d.isoformat(),
        "day": day_no,       # çok günlük bayramda 1..N (diğer günlerde 0)
        "days": total_days,  # bayramın toplam gün sayısı
    }


_FLAG_CACHE = {}


def _in_poly(px, py, pts):
    inside = False
    n = len(pts)
    j = n - 1
    for i in range(n):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def flag_bitmap(w=26, h=16):
    """Türk bayrağı piksel haritası: True = yanan (kırmızı alan), False = sönük (hilal/yıldız)."""
    key = (w, h)
    if key in _FLAG_CACHE:
        return _FLAG_CACHE[key]
    bits = [[True] * w for _ in range(h)]
    cy = h / 2.0 - 0.5
    # beyaz hilal: büyük daire, sonra sağa kaydırılmış kırmızı daire
    for y in range(h):
        for x in range(w):
            if math.hypot(x - 0.34 * w, y - cy) <= 0.36 * h:
                bits[y][x] = False
            if math.hypot(x - 0.45 * w, y - cy) <= 0.29 * h:
                bits[y][x] = True
    # beyaz beş köşeli yıldız (yukarı bakar)
    scx, scy = 0.73 * w, cy
    R, rr = 0.30 * h, 0.125 * h
    pts = []
    for i in range(10):
        ang = -math.pi / 2.0 + i * math.pi / 5.0
        rad = R if i % 2 == 0 else rr
        pts.append((scx + rad * math.cos(ang), scy + rad * math.sin(ang)))
    for y in range(h):
        for x in range(w):
            if _in_poly(x, y, pts):
                bits[y][x] = False
    _FLAG_CACHE[key] = bits
    return bits


# --------------------------------------------------------------------------
# Balık durumu (kaydedilir)
# --------------------------------------------------------------------------
class Pet(object):
    DECAY = {  # saniye başına azalma (gerçek akvaryum temposu)
        "fullness": 100.0 / (3 * 86400),     # günde 1-2 yemleme
        "happiness": 100.0 / (3 * 86400),
        "cleanliness": 100.0 / (10 * 86400),  # haftalık su bakımı
        "energy": 100.0 / (16 * 3600),
    }
    OFFLINE_CAP = 2 * 86400  # en fazla 2 saatlik yokluk hesaba katılır
    SAVE_VERSION = 2

    def __init__(self, path=SAVE_PATH):
        self.path = path
        now = time.time()
        self.fullness = 75.0
        self.happiness = 80.0
        self.cleanliness = 85.0
        self.energy = 90.0
        self.xp = 0
        self.born = now                 # yumurtanın bırakıldığı an
        self.hatched_at = None          # yumurtadan çıktığı an (yaş bundan sayılır)
        self.egg_progress = 0.0         # yumurtada geçen açık cihaz süresi (sn)
        self.neglect_s = 0.0            # bakımsız geçen süre (sn)
        self.stage = "egg"              # egg, baby, juvenile, adult, elder, dead
        self.gen = 1
        self.name = DEFAULT_NAME
        self.parent_name = None
        self.dead_cause = None
        self.dead_at = None
        self.family = []                # ölen ataların kaydı (en fazla 12)
        self.mem = {}                   # hatıralar: sayılar, kutlanan günler...
        self.last_ts = now
        self.sleeping = False
        self._load()
        elapsed = max(0.0, min(now - self.last_ts, self.OFFLINE_CAP))
        if elapsed > 1.0 and self.stage not in ("egg", "dead"):
            self._decay(elapsed)
        self.sleeping = False  # uygulama açılınca balık uyanır
        self.last_ts = now
        self._refresh_stage(now)

    @property
    def level(self):
        return 1 + int(self.xp // 40)

    def stage_name(self):
        return STAGE_TR.get(self.stage, self.stage)

    def inc(self, key, n=1):
        try:
            self.mem[key] = int(self.mem.get(key, 0)) + n
        except Exception:
            self.mem[key] = n

    def mark_celebrated(self, key, date_str, name, day=0):
        """Bugünkü özel günü hatırla; ilk kez kutlanıyorsa True döner."""
        cel = self.mem.setdefault("celebrated", {})
        if date_str in cel:
            return False
        cel[date_str] = key
        if len(cel) > 40:
            for k in sorted(cel.keys())[:-30]:
                cel.pop(k, None)
        hol = self.mem.setdefault("holidays", [])
        entry = {"date": date_str, "key": key, "name": name}
        if day:
            entry["day"] = day
        hol.append(entry)
        self.mem["holidays"] = hol[-12:]
        self.mem["last_holiday"] = key
        self.mem["last_holiday_name"] = name
        return True

    def mark_eve(self, date_str, key):
        ev = self.mem.setdefault("eve_announced", {})
        if date_str in ev:
            return False
        ev[date_str] = key
        if len(ev) > 40:
            for k in sorted(ev.keys())[:-30]:
                ev.pop(k, None)
        return True

    def egg_touch(self):
        self.egg_progress = min(EGG_HATCH_S, self.egg_progress + EGG_TOUCH_BONUS)

    def _decay(self, seconds, factor=1.0):
        for key, rate in self.DECAY.items():
            v = getattr(self, key) - rate * seconds * factor
            setattr(self, key, max(0.0, min(100.0, v)))

    def _refresh_stage(self, now):
        """Yaşa göre evreyi günceller; 90 günü dolduran balık yaşlılıktan ölür."""
        if self.stage in ("egg", "dead"):
            return
        if self.hatched_at is None:
            self.hatched_at = self.born
        age = max(0.0, now - self.hatched_at)
        if age >= LIFESPAN_S:
            self._die("old_age", now)
            return
        old = self.stage
        if age >= ELDER_S:
            self.stage = "elder"
        elif age >= JUVENILE_S:
            self.stage = "adult"
        elif age >= BABY_S:
            self.stage = "juvenile"
        else:
            self.stage = "baby"
        order = ("baby", "juvenile", "adult", "elder")
        if old in order and order.index(old) > order.index(self.stage):
            self.stage = old  # büyümüş balık küçülmez

    def update(self, dt, now=None):
        if now is None:
            now = time.time()
        self.last_ts = now
        if self.stage == "dead":
            return
        if self.stage == "egg":
            self.egg_progress = min(EGG_HATCH_S, self.egg_progress + dt)
            if self.egg_progress >= EGG_HATCH_S:
                self.stage = "baby"
                self.hatched_at = now
                self.born = now
                self.neglect_s = 0.0
                self.sleeping = False
            return
        if self.sleeping:
            self.energy = min(100.0, self.energy + 0.6 * dt)
            self._decay(dt, factor=0.35)
        else:
            self._decay(dt)

        # açlık (~14 gün) veya pis su (~5 gün), cihaz açıkken sayılır
        starving, filthy = self.fullness <= NEGLECT_LOW, self.cleanliness <= NEGLECT_LOW
        if starving or filthy:
            self.neglect_s += dt * (NEGLECT_LIMIT_S / (5 * 86400.0) if filthy else NEGLECT_LIMIT_S / (14 * 86400.0))
        else:
            self.neglect_s = max(0.0, self.neglect_s - dt * 0.5)

        self._refresh_stage(now)
        if self.stage != "dead" and self.neglect_s >= NEGLECT_LIMIT_S:
            self._die("neglect", now)

    def _die(self, cause, now=None):
        if self.stage == "dead":
            return
        if now is None:
            now = time.time()
        age_days = 0.0
        if self.hatched_at:
            age_days = max(0.0, (now - self.hatched_at)) / 86400.0
        self.family.append({
            "name": self.name,
            "gen": self.gen,
            "born": self.hatched_at or self.born,
            "died": now,
            "cause": cause,
            "age_days": round(age_days, 1),
            "level": self.level,
            "last_holiday_name": self.mem.get("last_holiday_name"),
        })
        self.family = self.family[-12:]
        self.stage = "dead"
        self.dead_cause = cause
        self.dead_at = now
        self.sleeping = False
        self.save()

    def rebirth(self):
        """Ölümden sonra yeni bir yumurta: yavruya rastgele tatlı bir isim verilir."""
        if self.stage != "dead":
            return
        now = time.time()
        old_name = self.name
        used = set(r.get("name") for r in self.family) | {old_name}
        choices = [n for n in CHILD_NAMES if n not in used]
        if not choices:
            choices = list(CHILD_NAMES)
        self.name = random.choice(choices)
        self.gen += 1
        self.parent_name = old_name
        self.stage = "egg"
        self.born = now
        self.hatched_at = None
        self.egg_progress = 0.0
        self.neglect_s = 0.0
        self.dead_cause = None
        self.dead_at = None
        self.fullness = 75.0
        self.happiness = 80.0
        self.cleanliness = 85.0
        self.energy = 90.0
        self.xp = 0
        self.sleeping = False
        self.mem = {}
        self.last_ts = now
        self.save()

    def mood(self):
        if self.stage in ("egg", "dead"):
            return "ok"
        if self.sleeping:
            return "sleep"
        if self.fullness < 25:
            return "hungry"
        if self.happiness < 25:
            return "lonely"
        if self.cleanliness < 25:
            return "dirty"
        if self.energy < 22:
            return "tired"
        if min(self.fullness, self.happiness, self.cleanliness, self.energy) >= 65:
            return "happy"
        return "ok"

    def age_text(self):
        if self.stage == "egg":
            return "Yumurta"
        if self.stage == "dead":
            return "Melek"
        if self.hatched_at is None:
            return "0 dakika"
        secs = max(0, int(time.time() - self.hatched_at))
        days, rem = divmod(secs, 86400)
        hours, rem = divmod(rem, 3600)
        mins = rem // 60
        if days >= 365:
            return "{} yıl {} ay".format(days // 365, min(11, days % 365 // 30))
        if days >= 60:
            return "{} ay {} gün".format(days // 30, days % 30)
        if days > 0:
            return "{} gün {} sa".format(days, hours)
        if hours > 0:
            return "{} sa {} dk".format(hours, mins)
        return "{} dakika".format(mins)

    @staticmethod
    def _read_save(path):
        try:
            with open(path, "r") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
        return None

    def _load(self):
        data = self._read_save(self.path)
        if data is None:
            data = self._read_save(self.path + ".bak")
        if data is None:
            return
        for key in ("fullness", "happiness", "cleanliness", "energy"):
            try:
                setattr(self, key, max(0.0, min(100.0, float(data.get(key, getattr(self, key))))))
            except Exception:
                pass
        try:
            self.xp = max(0, int(data.get("xp", 0)))
        except Exception:
            pass
        try:
            self.born = float(data.get("born", self.born))
            self.last_ts = float(data.get("last_ts", self.last_ts))
        except Exception:
            pass
        ver = data.get("version", 1)
        if ver < 2:
            # Eski kayıt (yumurta/büyüme yoktu): mevcut balık yaşamaya devam eder
            self.stage = "baby"
            self.gen = 1
            self.name = DEFAULT_NAME
            self.parent_name = None
            self.family = []
            self.mem = {}
            # eski balık yaşlılıktan birden ölmesin; en fazla 7 günlük sayılır
            now = time.time()
            self.hatched_at = max(self.born, now - 7 * 86400.0)
            self.born = self.hatched_at
            return
        try:
            st = data.get("stage", "egg")
            self.stage = st if st in STAGE_TR else "egg"
            self.gen = max(1, int(data.get("gen", 1)))
            nm = str(data.get("name", DEFAULT_NAME)).strip()[:14] or DEFAULT_NAME
            self.name = nm
            pn = data.get("parent_name")
            self.parent_name = str(pn) if pn else None
            ha = data.get("hatched_at")
            self.hatched_at = float(ha) if ha is not None else None
            self.egg_progress = max(0.0, min(EGG_HATCH_S, float(data.get("egg_progress", 0.0))))
            self.neglect_s = max(0.0, float(data.get("neglect_s", 0.0)))
            self.dead_cause = data.get("dead_cause")
            da = data.get("dead_at")
            self.dead_at = float(da) if da is not None else None
            fam = data.get("family", [])
            if isinstance(fam, list):
                self.family = [r for r in fam if isinstance(r, dict)][-12:]
            mem = data.get("mem", {})
            if isinstance(mem, dict):
                self.mem = mem
        except Exception:
            pass

    def save(self):
        data = {
            "version": self.SAVE_VERSION,
            "fullness": round(self.fullness, 2),
            "happiness": round(self.happiness, 2),
            "cleanliness": round(self.cleanliness, 2),
            "energy": round(self.energy, 2),
            "xp": self.xp,
            "born": self.born,
            "hatched_at": self.hatched_at,
            "egg_progress": round(self.egg_progress, 2),
            "neglect_s": round(self.neglect_s, 2),
            "stage": self.stage,
            "gen": self.gen,
            "name": self.name,
            "parent_name": self.parent_name,
            "dead_cause": self.dead_cause,
            "dead_at": self.dead_at,
            "family": self.family,
            "mem": self.mem,
            "last_ts": time.time(),
            "sleeping": self.sleeping,
        }
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(data, f)
                try:
                    f.flush()
                    os.fsync(f.fileno())
                except Exception:
                    pass
            if os.path.exists(self.path):
                try:
                    shutil.copyfile(self.path, self.path + ".bak")
                except Exception:
                    pass
            os.replace(tmp, self.path)
        except Exception:
            pass


# --------------------------------------------------------------------------
# Oyun: çizim + mantık (donanımdan bağımsız, bu yüzden test edilebilir)
# --------------------------------------------------------------------------
class Game(object):
    # 2 sütun x 3 satır: sol = bakım, sağ = diğer
    ITEMS = [
        ("Besle", "feed"),
        ("Oyna", "play"),
        ("Temizle", "clean"),
        ("Uyut", "sleep"),
        ("İstatistik", "stats"),
        ("Çıkış", "quit"),
    ]
    COLS = (6, 67)
    ROWS = (5, 20, 35)

    def __init__(self, pet=None):
        self.pet = pet or Pet()
        self.t = 0.0
        self.running = True
        self.view = VIEW_TANK
        self.menu_open = False
        self.menu_index = 0

        self.fish_x = 64.0
        self.fish_y = 34.0
        self.fish_dir = 1
        self.fish_vx = self.fish_vy = 0.0
        self.turn = 1.0
        self.phase = 0.0
        self.snail_x, self.snail_dir, self.snail_rest = 60.0, 1, 0.0
        self.care_timer = 20.0
        self.fish_tx = 64.0
        self.fish_ty = 34.0
        self.fish_retarget = 0.0
        self.hop_t = 0.0
        self.hop_dur = 0.3
        self.hop_h = 0.0
        self.flip = False

        self.food = []
        self.bubbles = []
        self.fx = []
        self.bubble_timer = 0.0
        self.cooldowns = {}

        self.msg = ""
        self.msg_until = 0.0

        # akıllı davranış durumları
        self.sleep_reason = None          # "night", "nap", "manual"
        self.auto_sleep_block_until = 0.0
        self.blink_t = random.uniform(2.0, 5.0)
        self.blink_left = 0.0
        self.fun_timer = random.uniform(8.0, 16.0)

        # kendi kendine eğlence (baloncuk, tur, dans, kum eşeleme)
        self.activity = None
        self.activity_timer = random.uniform(6.0, 12.0)

        # yem yeme animasyon zinciri: fark et -> bak -> kovala -> ısır -> çiğne
        self.notice_t = 0.0
        self.bite_t = 0.0
        self.chew_t = 0.0
        self.joy_t = 0.0

        # temizlik süpürmesi ve kir lekeleri
        self.sweep_x = -1.0
        self.sweep_spark_t = 0.0
        self.dirt = self._make_dirt()
        self.wiped = set()

        # ağ bilgisi (SSH ekranı ve menü altı için)
        self._ip = ""
        self._ip_time = -999.0
        self._ssh_user = get_ssh_user()
        self._hostname = get_hostname()
        self.refresh_net(force=True)

        # yaşam döngüsü / animasyon
        self.hatch_t = 0.0
        self.shells_t = 0.0
        self.egg_wiggle_t = 0.0
        self.memorial_t = 0.0
        self.memorial_cause = None
        self.memorial_name = ""

        # top oyunu
        self.ball = None
        self.ball_phase = None
        self.ball_t = 0.0
        self.ball_out_t = 0.0
        self.ball_kick_cd = 0.0
        self.ball_notice_t = 0.0
        self.ball_hits = 0

        # arayüz otomatik dönüş
        self.ui_idle_t = 0.0

        # konuşma / özel günler
        self._who_turn = random.randint(0, 1)
        self._sp_date = None
        self._sp_day = None
        self._sp_eve = None
        self._sp_timer = random.uniform(35.0, 75.0)
        self._refresh_special(force=True)
        self._boot_setup()

    def refresh_net(self, force=False):
        if not force and abs(self.t - self._ip_time) < 30.0:
            return
        self._ip_time = self.t
        self._ip = get_local_ip()
        self._ssh_user = get_ssh_user()
        self._hostname = get_hostname()

    # ---------------------- konuşma / özel günler ----------------------
    def _now_dt(self):
        return datetime.datetime.now()

    def _refresh_special(self, force=False):
        today = self._now_dt().date()
        if not force and today == self._sp_date:
            return
        first = self._sp_date is None
        changed = (not first) and today != self._sp_date
        self._sp_date = today
        hatched = None
        if self.pet.stage not in ("egg", "dead"):
            hatched = self.pet.hatched_at
        self._sp_day = special_on(today, hatched)
        self._sp_eve = special_on(today + datetime.timedelta(days=1), hatched)
        if changed:
            self._sp_timer = min(self._sp_timer, 6.0)

    def _sp_line(self, info, which="today"):
        if not info:
            return ""
        pool = info.get(which) if which != "today" else None
        if which == "today":
            # çok günlük bayramda son gün ayrı sözler söylenir
            if info.get("day") and info.get("day") == info.get("days") and info.get("last"):
                pool = info.get("last")
            else:
                pool = info.get("today")
        if not pool:
            return ""
        line = random.choice(pool)
        day = info.get("day") or 0
        return line.format(mom=OWNER_MOM, dad=OWNER_DAD, name=self.pet.name,
                           day=("{}.".format(day) if day else ""))

    def _celebrated_today(self):
        if self._sp_day is None:
            return False
        return self._sp_day["date"] in self.pet.mem.get("celebrated", {})

    def _mark_celebrated(self):
        if self._sp_day is None:
            return
        self.pet.mark_celebrated(self._sp_day["key"], self._sp_day["date"],
                                 self._sp_day["name"], day=self._sp_day.get("day", 0))

    def _eve_announced_today(self):
        if self._sp_eve is None:
            return True
        return self._sp_eve["date"] in self.pet.mem.get("eve_announced", {})

    def _mark_eve(self):
        if self._sp_eve is None:
            return
        self.pet.mark_eve(self._sp_eve["date"], self._sp_eve["key"])

    def _missed_holiday_line(self):
        """Cihaz kapalıyken dün kaçırılan özel gün varsa kısa bir söz döndürür."""
        try:
            today = self._sp_date or self._now_dt().date()
            y = today - datetime.timedelta(days=1)
            hatched = self.pet.hatched_at if self.pet.stage not in ("egg", "dead") else None
            ysp = special_on(y, hatched)
            if ysp and y.isoformat() not in self.pet.mem.get("celebrated", {}):
                day = ysp.get("day") or 0
                if day:
                    return random.choice(MISSED_BAYRAM_LINES).format(day="{}.".format(day))
                return random.choice(MISSED_LINES).format(short=ysp["short"])
        except Exception:
            pass
        return ""

    def _boot_setup(self):
        pet = self.pet
        if pet.stage == "dead":
            self.memorial_t = MEMORIAL_S
            self.memorial_cause = pet.dead_cause or "old_age"
            self.memorial_name = pet.name
            self.say("", 0.0)
            return
        if self._sp_eve:
            self._sp_timer = min(self._sp_timer, random.uniform(8.0, 16.0))
        missed = self._missed_holiday_line()
        if pet.stage == "egg":
            if self._sp_day and not self._celebrated_today():
                self.say(self._sp_line(self._sp_day), 2.8)
                self._mark_celebrated()
                self.pet.save()
                return
            if missed:
                self.say(missed, 2.8)
                return
            if pet.egg_progress <= 0.0:
                self.say("Yumurta! Isıt ki çatlasın...", 3.0)
            elif pet.egg_progress >= EGG_HATCH_S * 0.6:
                self.say("Yumurta çatlamak üzere!", 2.4)
            return
        if self._sp_day and not self._celebrated_today():
            self.say(self._sp_line(self._sp_day), 2.8)
            self._mark_celebrated()
            self.pet.save()
            return
        if missed:
            self.say(missed, 2.8)

    def _next_who(self):
        who = ("{} anne".format(OWNER_MOM), "{} baba".format(OWNER_DAD))
        name = who[self._who_turn % 2]
        self._who_turn = (self._who_turn + 1) % 2
        return name

    def _line(self, key, dur=1.6, sp_chance=0.55, allow_parent=True, allow_eve=True):
        """Balığın kendi diliyle kısa bir cümle seçer ve söyler."""
        text = None
        if self._sp_day and random.random() < sp_chance:
            text = self._sp_line(self._sp_day)
            self._mark_celebrated()
        elif (allow_parent and self.pet.parent_name
              and random.random() < 0.14):
            text = random.choice(PARENT_LINES).format(parent=self.pet.parent_name)
        else:
            pool = LINES.get(key) or ["..."]
            text = random.choice(pool).format(
                who=self._next_who(), name=self.pet.name,
                mom=OWNER_MOM, dad=OWNER_DAD)
        if (allow_eve and self._sp_eve and not self._sp_day
                and not self._eve_announced_today() and random.random() < 0.35):
            eve_text = self._sp_line(self._sp_eve, "eve")
            if eve_text:
                text = eve_text
                self._mark_eve()
        self.say(text, dur)
        return text

    def _decor_active(self):
        return bool(self._sp_day and self._sp_day.get("visual") in
                    ("flag", "crescent", "heart", "cake"))

    def _is_newyear(self):
        return bool(self._sp_day and self._sp_day.get("key") == "yilbasi")

    def _fish_xmax(self):
        if self._is_newyear():
            return 94.0   # şapka ve parti borusuna yer kalsın
        return 80.0 if self._decor_active() else 104.0

    def _stage_speed(self):
        return {"baby": 0.82, "juvenile": 0.92, "adult": 1.0,
                "elder": 0.68}.get(self.pet.stage, 1.0)

    def _egg_care(self, kind):
        if self.pet.stage != "egg":
            return
        if not self._cool("egg_" + kind, 0.35):
            return
        self.pet.egg_touch()
        self.egg_wiggle_t = 0.6
        for _ in range(2):
            self.fx.append({
                "kind": "heart",
                "x": 64 + random.uniform(-8, 8),
                "y": 34,
                "vy": -10, "life": 0.8, "max": 0.8,
            })
        self._line("egg", 1.4, sp_chance=0.35, allow_parent=False)
        self.pet.save()

    def _make_dirt(self):
        return [{
            "x": random.randint(14, 112),
            "y": random.randint(16, 46),
            "len": random.choice((1, 2, 2)),
            "th": random.uniform(0.08, 0.92),
        } for _ in range(18)]

    # ------------------------- mesaj / aksiyonlar -------------------------
    def say(self, text, dur=2.0):
        self.msg = text
        self.msg_until = self.t + dur

    def _cool(self, key, seconds=0.5):
        if self.t < self.cooldowns.get(key, 0.0):
            return False
        self.cooldowns[key] = self.t + seconds
        return True

    def _hop(self, dur, height, flip=False):
        self.hop_dur = dur
        self.hop_t = dur
        self.hop_h = height
        self.flip = flip

    def _wake(self, block=180.0):
        if self.pet.sleeping:
            self.pet.sleeping = False
            self.sleep_reason = None
            self.auto_sleep_block_until = self.t + block

    def _add_xp(self, n):
        before = self.pet.level
        self.pet.xp += n
        if self.pet.level > before:
            for _ in range(7):
                self.fx.append({
                    "kind": "spark", "x": random.uniform(10, 118),
                    "y": random.uniform(14, 46), "vy": -6,
                    "life": 1.2, "max": 1.2,
                })
            self.say("Seviye {}!".format(self.pet.level), 2.4)
            return True
        return False

    def act_feed(self):
        if self.pet.stage == "dead":
            return
        if self.pet.stage == "egg":
            self._egg_care("feed")
            return
        if not self._cool("feed", 0.5):
            return
        self._wake()
        if self.pet.fullness > 80:
            # fazla yem dibe çöker ve suyu kirletir
            self.pet.cleanliness = max(0.0, self.pet.cleanliness - 8.0)
            self.say("Tokum! Su kirlenir", 1.8)
            return
        self._stop_activity(reset_timer=True)
        hungry = self.pet.fullness < 45.0
        for _ in range(2):
            self.food.append({
                "x": random.uniform(34, 94),
                "y": random.uniform(13, 17),
            })
        # once uzaktan fark edip ona bakar, acikmis gibi durur; sonra atilir
        self.notice_t = 0.85 if hungry else 0.5
        self._hop(0.35, 3)
        self._line("feed", 1.6)
        self.pet.save()

    def act_play(self):
        if self.pet.stage == "dead":
            return
        if self.pet.stage == "egg":
            self._egg_care("play")
            return
        if not self._cool("play", 0.5):
            return
        self._wake()
        if self.pet.energy < 12:
            self.say("Çok yorgunum...", 1.8)
            return
        if self.ball is not None:
            self.say("Topla oynuyorum!", 1.2)
            return
        self._stop_activity(reset_timer=True)
        self.pet.happiness = min(100.0, self.pet.happiness + 14)
        self.pet.energy = max(0.0, self.pet.energy - 6)
        self.pet.fullness = max(0.0, self.pet.fullness - 2)
        self.pet.inc("plays")
        # yukaridan lastik top duser; balik onunla oynar
        self.ball = {
            "x": 64.0, "y": 15.0,
            "vx": random.uniform(-16.0, 16.0), "vy": 0.0,
            "r": 4, "rot": 0.0,
        }
        self.ball_phase = "play"
        self.ball_t = BALL_PLAY_S
        self.ball_out_t = 0.0
        self.ball_kick_cd = 0.0
        self.ball_notice_t = 0.45
        self.ball_hits = 0
        self.joy_t = 1.2
        for _ in range(2):
            self.bubbles.append({
                "x": random.uniform(40, 88), "y": random.uniform(28, 44),
                "r": random.choice((1, 2)), "ph": random.uniform(0.0, 6.28),
            })
        self._line("play", 1.6)
        self.pet.save()

    def act_clean(self):
        if self.pet.stage == "dead":
            return
        if self.pet.stage == "egg":
            self._egg_care("clean")
            return
        if not self._cool("clean", 0.5):
            return
        self._wake()
        if self.pet.cleanliness > 94:
            self.say("Zaten temizim!", 1.4)
            return
        if self.sweep_x >= 0.0:
            return
        self._stop_activity(reset_timer=True)
        # camı soldan sağa silen süpürme animasyonu başlar
        self.sweep_x = 8.0
        self.sweep_spark_t = 0.0
        self._line("clean", 1.6)
        self.pet.save()

    def _finish_clean(self):
        self.pet.cleanliness = min(100.0, self.pet.cleanliness + 22)
        self.pet.happiness = min(100.0, self.pet.happiness + 2)
        self.pet.inc("cleans")
        self.joy_t = 2.0
        self._hop(0.55, 6, flip=True)
        for _ in range(10):
            self.fx.append({
                "kind": "spark",
                "x": random.uniform(12, 116),
                "y": random.uniform(16, 44),
                "vy": -8, "life": 1.0, "max": 1.0,
            })
        for _ in range(4):
            self.bubbles.append({
                "x": random.uniform(16, 112), "y": random.uniform(35, 47),
                "r": random.choice((1, 2)), "ph": random.uniform(0.0, 6.28),
            })
        if not self._add_xp(4):
            self._line("clean_done", 1.8)
        self.pet.save()

    def _finish_ball(self):
        """Oyun suresi bitti: balik topu yukari firLatir ve takla atar."""
        if self.ball is None:
            return
        self.ball_phase = "exit"
        self.ball_out_t = BALL_EXIT_S
        self.ball["vx"] = random.uniform(-18.0, 18.0)
        self.ball["vy"] = -96.0
        self.joy_t = 2.0
        self._hop(0.9, 11, flip=True)
        for _ in range(4):
            self.fx.append({
                "kind": "heart",
                "x": self.fish_x + random.uniform(-14, 14),
                "y": self.fish_y - 8,
                "vy": -10, "life": 1.2, "max": 1.2,
            })
        for _ in range(3):
            self.bubbles.append({
                "x": random.uniform(20, 108), "y": random.uniform(30, 46),
                "r": random.choice((1, 2)), "ph": random.uniform(0.0, 6.28),
            })
        self.pet.inc("balls")
        if not self._add_xp(5):
            self._line("play_done", 1.8)
        self.pet.save()

    def act_sleep(self):
        if self.pet.stage == "dead":
            return
        if self.pet.stage == "egg":
            self.say("Şşşt... yumurta dinleniyor.", 1.6)
            return
        if self.pet.sleeping:
            self._wake(block=600.0 if self._is_night() else 0.0)
            self._line("wake", 1.8)
        else:
            self._stop_activity(reset_timer=True)
            self.pet.sleeping = True
            self.sleep_reason = "manual"
            self.food = []
            self.ball = None
            self.ball_phase = None
            self._line("sleep", 1.8)
        self.pet.save()

    def trait(self):
        g = self.pet.gen
        feed, play = (self.pet.mem.get("%s%d" % (k, g), 0) for k in ("t_feed", "t_play"))
        if play >= 20 and play > feed * 1.3:
            return "yaramaz"
        if feed >= 20 and feed > play * 1.3:
            return "tombul"
        return "uslu"

    def do_action(self, action):
        if action == "feed":
            self.act_feed()
        elif action == "play":
            self.act_play()
        elif action == "clean":
            self.act_clean()
        elif action == "sleep":
            self.act_sleep()
        elif action == "stats":
            self.view = VIEW_STATS
        elif action == "clock":
            self.view = VIEW_CLOCK
        elif action == "info":
            self.refresh_net(force=True)
            self.view = VIEW_INFO
        elif action == "quit":
            self.running = False

    # ------------------------------ girdi ------------------------------
    def handle_event(self, ev):
        if self.pet.stage == "dead" or self.memorial_t > 0.0:
            # veda ekranı: bir tuşla kısaltılabilir
            if ev in ("press", "a", "b", "c") and self.memorial_t > 0.4:
                self.memorial_t = 0.4
            return
        self.ui_idle_t = 0.0
        if self.menu_open:
            row = self.menu_index % 4
            col = self.menu_index // 4
            if ev == "up":
                row = (row - 1) % 4
            elif ev == "down":
                row = (row + 1) % 4
            elif ev == "left":
                col = 0
            elif ev == "right":
                col = 1
            elif ev in ("press", "a"):
                action = self.ITEMS[self.menu_index][1]
                self.menu_open = False
                if action in ("feed", "play", "clean", "sleep"):
                    self.view = VIEW_TANK
                self.do_action(action)
                return
            elif ev in ("b", "c"):
                self.menu_open = False
                return
            self.menu_index = col * 4 + row
            return

        if ev == "press":
            self.menu_open = True
            self.menu_index = 0
        elif ev == "left":
            self.view = (self.view - 1) % NUM_VIEWS
            if self.view == VIEW_INFO:
                self.refresh_net(force=True)
        elif ev == "right":
            self.view = (self.view + 1) % NUM_VIEWS
            if self.view == VIEW_INFO:
                self.refresh_net(force=True)
        elif ev == "a":
            self.view = VIEW_TANK
            self.act_feed()
        elif ev == "b":
            self.view = VIEW_TANK
            self.act_play()
        elif ev == "c":
            self.view = VIEW_TANK
            self.act_clean()

    # ------------------------------ güncelle ------------------------------
    def update(self, dt):
        dt = max(0.0, min(dt, 0.25))
        self.t += dt
        prev_stage = self.pet.stage
        self.pet.update(dt)
        if prev_stage == "egg" and self.pet.stage == "baby":
            self._on_hatch()
        elif self.pet.stage in ("juvenile", "adult", "elder") and self.pet.stage != prev_stage:
            self._on_stage_up(self.pet.stage)
        if prev_stage != "dead" and self.pet.stage == "dead":
            self._on_death()

        # yumuşak dönüş, hıza göre kuyruk, salyangoz
        step = 7.0 * dt
        self.turn += max(-step, min(step, self.fish_dir - self.turn))
        self.phase += dt * (4.0 + min(40.0, math.hypot(self.fish_vx, self.fish_vy)) * 0.3)
        if self.snail_rest > 0.0:
            self.snail_rest -= dt
        else:
            self.snail_x += self.snail_dir * 2.0 * dt
            if not 22.0 < self.snail_x < 104.0:
                self.snail_dir = 1 if self.snail_x <= 22.0 else -1
            elif random.random() < dt * 0.05:
                self.snail_rest = random.uniform(3.0, 8.0)

        self.refresh_net()
        self._refresh_special()

        if self.msg and self.t >= self.msg_until:
            self.msg = ""

        dead_now = (self.pet.stage == "dead" or self.memorial_t > 0.0)

        if not dead_now:
            if self.egg_wiggle_t > 0.0:
                self.egg_wiggle_t = max(0.0, self.egg_wiggle_t - dt)
            if self.hatch_t > 0.0:
                self.hatch_t = max(0.0, self.hatch_t - dt)
            if self.shells_t > 0.0:
                self.shells_t = max(0.0, self.shells_t - dt)
            if self.ball_notice_t > 0.0:
                self.ball_notice_t = max(0.0, self.ball_notice_t - dt)
            if self.ball_kick_cd > 0.0:
                self.ball_kick_cd = max(0.0, self.ball_kick_cd - dt)

            if self.hop_t > 0.0:
                self.hop_t = max(0.0, self.hop_t - dt)

            # zamanlayicilar: sevinc, yem fark etme, isirma, cigneme
            if self.joy_t > 0.0:
                self.joy_t = max(0.0, self.joy_t - dt)
            if self.notice_t > 0.0:
                self.notice_t = max(0.0, self.notice_t - dt)
            if self.bite_t > 0.0:
                self.bite_t -= dt
                if self.bite_t <= 0.0:
                    self.bite_t = 0.0
                    self.chew_t = 0.55
            elif self.chew_t > 0.0:
                self.chew_t = max(0.0, self.chew_t - dt)

            # temizlik: cami soldan saga silen supurme
            if self.sweep_x >= 0.0:
                self.sweep_x += 108.0 * dt
                self.sweep_spark_t -= dt
                if self.sweep_spark_t <= 0.0:
                    self.sweep_spark_t = 0.085
                    self.fx.append({
                        "kind": "spark",
                        "x": self.sweep_x + random.uniform(-3, 3),
                        "y": random.uniform(16, 48),
                        "vy": -5, "life": 0.3, "max": 0.3,
                    })
                for i, sp in enumerate(self.dirt):
                    if sp["x"] <= self.sweep_x:
                        self.wiped.add(i)
                if self.sweep_x >= WIDTH - 2:
                    self.sweep_x = -1.0
                    self._finish_clean()
            if self.pet.cleanliness >= 68.0 and self.wiped:
                self.wiped.clear()
                self.dirt = self._make_dirt()

            # yem taneleri düşer
            for f in self.food:
                if f["y"] < 44.0:
                    f["y"] = min(44.0, f["y"] + 34.0 * dt)

            self._update_ball(dt)

            # göz kırpma
            if self.blink_left > 0.0:
                self.blink_left = max(0.0, self.blink_left - dt)
            else:
                self.blink_t -= dt
                if self.blink_t <= 0.0:
                    self.blink_t = random.uniform(2.5, 6.0)
                    self.blink_left = 0.12

            self._special_talk(dt)
            self._auto_routine()
            self._update_fish(dt)
            self._update_ui_idle(dt)
        else:
            self.memorial_t = max(0.0, self.memorial_t - dt)

        # baloncuk üretimi
        self.bubble_timer -= dt
        if self.bubble_timer <= 0.0:
            self.bubble_timer = random.uniform(0.8, 2.2)
            self.bubbles.append({
                "x": random.uniform(12, 116),
                "y": 49.0,
                "r": random.choice((1, 1, 2)),
                "ph": random.uniform(0.0, 6.28),
            })
        for b in self.bubbles:
            b["y"] -= 14.0 * dt
            b["x"] += math.sin(self.t * 3.0 + b["ph"]) * 6.0 * dt
        self.bubbles = [b for b in self.bubbles if b["y"] > 12.0]

        # efektler
        for p in self.fx:
            p["x"] += p.get("vx", 0.0) * dt
            p["y"] += p["vy"] * dt
            p["life"] -= dt
        self.fx = [p for p in self.fx if p["life"] > 0.0]

        if dead_now and self.memorial_t <= 0.0 and self.pet.stage == "dead":
            self._complete_rebirth()

    def _update_ui_idle(self, dt):
        """Menü ve yan ekranlar boşta kalınca akvaryuma döner."""
        if self.menu_open:
            self.ui_idle_t += dt
            if self.ui_idle_t >= MENU_RETURN_S:
                self.menu_open = False
                self.view = VIEW_TANK
                self.ui_idle_t = 0.0
        elif self.view != VIEW_TANK:
            self.ui_idle_t += dt
            if self.ui_idle_t >= VIEW_RETURN_S:
                self.view = VIEW_TANK
                self.ui_idle_t = 0.0

    def _special_talk(self, dt):
        """Özel gün / arefe / aile hatırası: arada kendiliğinden kısa bir cümle."""
        if self.menu_open or self.view != VIEW_TANK:
            return
        if self.pet.sleeping or self.msg or self.hatch_t > 0.0:
            return
        if self.food or self.ball is not None or self.sweep_x >= 0.0:
            return
        if self.bite_t > 0.0 or self.chew_t > 0.0:
            return
        self._sp_timer -= dt
        if self._sp_timer > 0.0:
            return
        if self._sp_day:
            self._sp_timer = random.uniform(55.0, 110.0)
            if (not self._celebrated_today()) or random.random() < 0.75:
                text = self._sp_line(self._sp_day)
                if text:
                    self.say(text, 2.4)
                    self._mark_celebrated()
            return
        if self._sp_eve and not self._eve_announced_today():
            self._sp_timer = random.uniform(55.0, 110.0)
            text = self._sp_line(self._sp_eve, "eve")
            if text:
                self.say(text, 2.8)
                self._mark_eve()
                self.pet.save()
            return
        if self.pet.stage == "egg":
            self._sp_timer = random.uniform(45.0, 90.0)
            return
        if self.pet.parent_name and random.random() < 0.4:
            self.say(random.choice(PARENT_LINES).format(parent=self.pet.parent_name), 2.6)
        self._sp_timer = random.uniform(70.0, 140.0)

    def _on_hatch(self):
        self._stop_activity(reset_timer=True)
        self.hatch_t = HATCH_ANIM_S
        self.shells_t = SHELL_S
        self.joy_t = HATCH_ANIM_S + 1.0
        self.view = VIEW_TANK
        self.menu_open = False
        self.fish_x, self.fish_y = 64.0, 36.0
        self.fish_tx, self.fish_ty = 64.0, 36.0
        self.fish_dir = random.choice((-1, 1))
        self.view = VIEW_TANK
        self.menu_open = False
        self._refresh_special(force=True)
        for _ in range(6):
            self.fx.append({
                "kind": "spark", "x": random.uniform(36, 92),
                "y": random.uniform(18, 42), "vy": -8,
                "life": 1.0, "max": 1.0,
            })
        for _ in range(4):
            self.fx.append({
                "kind": "heart", "x": 64 + random.uniform(-16, 16),
                "y": 30, "vy": -10, "life": 1.2, "max": 1.2,
            })
        for _ in range(4):
            self.bubbles.append({
                "x": random.uniform(40, 88), "y": random.uniform(26, 40),
                "r": random.choice((1, 2)), "ph": random.uniform(0.0, 6.28),
            })
        self._line("hatch", 2.4, sp_chance=0.0, allow_parent=False, allow_eve=False)
        self.pet.save()

    def _on_stage_up(self, stage):
        key = {"juvenile": "stage_juvenile", "adult": "stage_adult",
               "elder": "stage_elder"}.get(stage)
        if not key:
            return
        self.joy_t = 2.0
        self._hop(0.7, 8, flip=True)
        for _ in range(5):
            self.fx.append({
                "kind": "spark", "x": random.uniform(20, 108),
                "y": random.uniform(16, 42), "vy": -8,
                "life": 1.1, "max": 1.1,
            })
        self._line(key, 2.4, sp_chance=0.3, allow_parent=False)
        self.pet.save()

    def _on_death(self):
        self._stop_activity()
        self.view = VIEW_TANK
        self.menu_open = False
        self.food = []
        self.ball = None
        self.ball_phase = None
        self.sweep_x = -1.0
        self.wiped = set()
        self.bite_t = 0.0
        self.chew_t = 0.0
        self.notice_t = 0.0
        self.hop_t = 0.0
        self.flip = False
        self.joy_t = 0.0
        self.msg = ""
        self.memorial_t = MEMORIAL_S
        self.memorial_cause = self.pet.dead_cause or "old_age"
        self.memorial_name = self.pet.name
        self.pet.save()

    def _complete_rebirth(self):
        self.pet.rebirth()
        self._stop_activity(reset_timer=True)
        self.fish_x, self.fish_y = 64.0, 36.0
        self.fish_tx, self.fish_ty = 64.0, 36.0
        self.fish_dir = 1
        self.food = []
        self.ball = None
        self.ball_phase = None
        self.sweep_x = -1.0
        self.wiped = set()
        self.dirt = self._make_dirt()
        self.hatch_t = 0.0
        self.shells_t = 0.0
        self.egg_wiggle_t = 0.0
        self.memorial_t = 0.0
        self.memorial_cause = None
        self.memorial_name = ""
        self.msg = ""
        self.fx = []
        self._sp_timer = random.uniform(35.0, 75.0)
        self.view = VIEW_TANK
        self.menu_open = False
        self.ui_idle_t = 0.0
        self._refresh_special(force=True)
        for _ in range(4):
            self.fx.append({
                "kind": "spark", "x": random.uniform(36, 92),
                "y": random.uniform(18, 42), "vy": -8,
                "life": 1.0, "max": 1.0,
            })
        self.say(random.choice(LINES["rebirth_egg"]), 2.6)
        self.pet.save()

    def _is_night(self):
        hour = self._now_dt().hour
        return hour >= 23 or hour < 7

    def _auto_routine(self):
        """Akıllı rutin: gece kendi kendine uyur, sabah uyanır, yorulunca kestirir."""
        pet = self.pet
        if pet.stage in ("egg", "dead") or self.memorial_t > 0.0:
            return
        night = self._is_night()

        if pet.sleeping:
            if self.sleep_reason == "night":
                if not night:
                    pet.sleeping = False
                    self.sleep_reason = None
                    self.say("Günaydın!", 2.0)
            elif self.sleep_reason == "nap":
                if pet.energy >= 70.0:
                    pet.sleeping = False
                    self.sleep_reason = None
                    self.say("Günaydın!", 1.6)
                elif night:
                    self.sleep_reason = "night"
            elif self.sleep_reason == "manual":
                if night:
                    self.sleep_reason = "night"
                elif pet.energy >= 99.0:
                    pet.sleeping = False
                    self.sleep_reason = None
                    self.say("Günaydın!", 1.6)
            return

        if self.ball is not None:
            return
        if self.t < self.auto_sleep_block_until:
            return

        if night:
            self._stop_activity(reset_timer=True)
            pet.sleeping = True
            self.sleep_reason = "night"
            self.food = []
            self.say("Uykum geldi... İyi geceler.", 2.5)
        elif pet.energy < 10.0:
            self._stop_activity(reset_timer=True)
            pet.sleeping = True
            self.sleep_reason = "nap"
            self.food = []
            self.say("Uyuyakaldım...", 1.8)

    def _update_ball(self, dt):
        """Lastik top: yerçekimi, duvar/zemin sekmeleri, oyun süresi ve dışarı fırlatma."""
        b = self.ball
        if b is None:
            return
        phase = self.ball_phase
        r = b["r"]
        g = 55.0 if phase == "exit" else 250.0
        b["vy"] += g * dt
        b["x"] += b["vx"] * dt
        b["y"] += b["vy"] * dt
        b["rot"] += b["vx"] * dt * 0.09
        # yan duvarlar
        if b["x"] < 5 + r:
            b["x"] = 5 + r
            b["vx"] = abs(b["vx"]) * 0.82
        elif b["x"] > WIDTH - 6 - r:
            b["x"] = WIDTH - 6 - r
            b["vx"] = -abs(b["vx"]) * 0.82
        # üst sınır (HUD altı)
        if b["y"] < 12 + r:
            b["y"] = 12 + r
            if phase != "exit":
                b["vy"] = abs(b["vy"]) * 0.5
        # çakıl zemin
        floor_y = 49.0 - r
        if b["y"] > floor_y:
            b["y"] = floor_y
            if abs(b["vy"]) > 16.0:
                b["vy"] = -abs(b["vy"]) * 0.72
                b["vx"] *= 0.94
            else:
                b["vy"] = 0.0
                b["vx"] *= 0.90
                if abs(b["vx"]) < 2.0:
                    b["vx"] = 0.0
        if phase == "play":
            self.ball_t -= dt
            if self.ball_t <= 0.0:
                self._finish_ball()
        elif phase == "exit":
            self.ball_out_t -= dt
            if self.ball_out_t <= 0.0 or b["y"] < 3.0:
                self.ball = None
                self.ball_phase = None

    def _steer(self, tx, ty, speed, dt, xmin=24.0, xmax=None, ymin=28.0, ymax=38.0):
        if xmax is None:
            xmax = self._fish_xmax()
        dx, dy = tx - self.fish_x, ty - self.fish_y
        dist = math.hypot(dx, dy)
        v = min(speed, dist * 3.0) / dist if dist > 0.5 else 0.0
        k = min(1.0, dt * 5.0)  # yumuşak hızlanma / yavaşlama
        self.fish_vx += (dx * v - self.fish_vx) * k
        self.fish_vy += (dy * v - self.fish_vy) * k
        self.fish_x += self.fish_vx * dt
        self.fish_y += self.fish_vy * dt
        if abs(dx) > 2.5:
            self.fish_dir = 1 if dx > 0 else -1
        self.fish_x = max(xmin, min(xmax, self.fish_x))
        self.fish_y = max(ymin, min(ymax, self.fish_y))

    def _stop_activity(self, reset_timer=False):
        """Sürerken kendi kendine oyunu durdurur."""
        self.activity = None
        if reset_timer:
            self.activity_timer = random.uniform(6.0, 13.0)

    def _begin_activity(self, kind=None):
        """Kendi kendine yapacağı küçük bir eğlence seçer."""
        if kind is None:
            tr = self.trait()
            extra = {"yaramaz": ("zoom", "dance") * 3, "tombul": ("peck",) * 4}.get(tr, ("bubbles",))
            kind = random.choice(("bubbles", "zoom", "dance", "peck", "snail", "greet") + extra)
            if kind == "greet" and tr != "uslu":
                self.say({"yaramaz": "Yakala beni!", "tombul": "Bir lokma daha?"}[tr], 1.8)
        xmin, xmax = 24.0, self._fish_xmax()
        if kind in ("forage", "scrub", "snail", "greet"):
            dur = {"forage": 5.0, "scrub": 5.0, "snail": 6.0, "greet": 3.5}[kind]
            act = {"kind": kind, "t": dur, "dur": dur, "emit": 0.6,
                   "tx": {"forage": random.uniform(34, 94), "scrub": 25.0}.get(kind, 64.0),
                   "ty": {"forage": 40.0, "scrub": 37.0}.get(kind, 33.0)}
        elif kind == "bubbles":
            act = {
                "kind": kind, "t": 3.2, "dur": 3.2, "emit": 0.0,
                "tx": max(xmin, min(xmax, self.fish_x + random.uniform(-14, 14))),
                "ty": random.uniform(30.0, 37.0),
            }
        elif kind == "zoom":
            # akvaryumun öbür ucuna hızlı bir tur, ortada takla
            if self.fish_x < 64.0:
                tx = random.uniform(max(xmin, xmax - 22.0), xmax)
            else:
                tx = random.uniform(xmin, min(xmax, xmin + 22.0))
            act = {
                "kind": kind, "t": 3.0, "dur": 3.0, "emit": 0.0,
                "tx": tx, "ty": random.uniform(30.0, 37.0), "flipped": False,
            }
            self.fish_tx, self.fish_ty = tx, act["ty"]
        elif kind == "dance":
            act = {
                "kind": kind, "t": 2.4, "dur": 2.4, "emit": 0.0,
                "tx": self.fish_x, "ty": self.fish_y, "stage": 0,
            }
            self._hop(0.7, 8, flip=True)
        else:  # peck: kumu eşeler, minik taşlar havalanır
            act = {
                "kind": "peck", "t": 2.8, "dur": 2.8, "emit": 0.0,
                "tx": max(xmin, min(xmax, self.fish_x + random.uniform(-12, 12))),
                "ty": 40.0,
            }
        self.activity = act
        return act

    def _update_activity(self, dt):
        """Süren kendi kendine oyunu ilerletir; bitince False döner."""
        act = self.activity
        if act is None:
            return False
        act["t"] -= dt
        kind = act["kind"]
        sp = self._stage_speed()
        self.joy_t = max(self.joy_t, 0.25)
        if kind in ("forage", "scrub", "snail", "greet"):
            act["emit"] -= dt
            tx, ty, v = act["tx"], act["ty"], 18.0
            if kind == "scrub":
                ty += math.sin(self.t * 9.0) * 4.0  # yosuna sürtünür
            elif kind == "snail":
                tx, ty, v = self.snail_x - self.snail_dir * 12.0, 40.0, 10.0
            self._steer(tx, ty, v * sp, dt, ymax=41.0)
            if kind == "snail":
                self.fish_dir = 1 if self.snail_x > self.fish_x else -1
            if act["emit"] <= 0.0:
                act["emit"] = 0.6
                mx, my = self.fish_x + self.fish_dir * 10, self.fish_y
                if kind == "forage":
                    my = 47.0
                    self._hop(0.22, 2)
                fx = {"forage": "crumb", "scrub": "spark", "snail": "heart", "greet": "heart"}[kind]
                self.fx.append({"kind": fx, "x": mx, "y": my - 4, "vy": -7.0,
                                "life": 0.6, "max": 0.6})
        elif kind == "bubbles":
            bob = math.sin(self.t * 2.4) * 2.0
            self._steer(act["tx"], act["ty"] + bob, 10.0 * sp, dt)
            act["emit"] -= dt
            if act["emit"] <= 0.0:
                act["emit"] = random.uniform(0.22, 0.36)
                self.bubbles.append({
                    "x": self.fish_x + self.fish_dir * 11.0 + random.uniform(-2, 2),
                    "y": self.fish_y - 2.0,
                    "r": random.choice((1, 1, 2)), "ph": random.uniform(0.0, 6.28),
                })
        elif kind == "zoom":
            self._steer(act["tx"], act["ty"], 38.0 * sp, dt)
            act["emit"] -= dt
            if act["emit"] <= 0.0:
                act["emit"] = 0.12
                self.fx.append({
                    "kind": "spark", "x": self.fish_x - self.fish_dir * 12.0,
                    "y": self.fish_y + random.uniform(-3, 3),
                    "vy": 2.0, "life": 0.35, "max": 0.35,
                })
            if not act["flipped"] and act["t"] <= act["dur"] * 0.55:
                act["flipped"] = True
                self._hop(0.75, 8, flip=True)
                for _ in range(2):
                    self.bubbles.append({
                        "x": self.fish_x + random.uniform(-6, 6), "y": self.fish_y,
                        "r": 2, "ph": random.uniform(0.0, 6.28),
                    })
            if math.hypot(act["tx"] - self.fish_x, act["ty"] - self.fish_y) < 5.0:
                act["t"] = 0.0
        elif kind == "dance":
            self._steer(act["tx"], act["ty"], 8.0 * sp, dt)
            act["emit"] -= dt
            if act["emit"] <= 0.0:
                act["emit"] = 0.38
                self.fx.append({
                    "kind": "heart" if random.random() < 0.4 else "spark",
                    "x": self.fish_x + random.uniform(-14, 14),
                    "y": self.fish_y - random.uniform(6, 14),
                    "vy": -6.0, "life": 0.9, "max": 0.9,
                })
            if act["stage"] == 0 and act["t"] <= act["dur"] * 0.5:
                act["stage"] = 1
                self._hop(0.65, 7, flip=True)
        else:  # peck
            self._steer(act["tx"], act["ty"], 18.0 * sp, dt, ymax=40.0)
            if self.fish_y >= 38.0:
                act["emit"] -= dt
                if act["emit"] <= 0.0:
                    act["emit"] = 0.42
                    self._hop(0.22, 2)
                    mx = self.fish_x + self.fish_dir * 8.0
                    self.fx.append({
                        "kind": "puff", "x": mx, "y": 46.0,
                        "vy": -5.0, "life": 0.35, "max": 0.35,
                    })
                    for _ in range(2):
                        self.fx.append({
                            "kind": "crumb", "x": mx + random.uniform(-2, 2),
                            "y": 48.0, "vx": self.fish_dir * random.uniform(3, 10),
                            "vy": -random.uniform(4, 12),
                            "life": 0.35, "max": 0.35,
                        })
        if act["t"] <= 0.0:
            # kendi bakımı: az kazanır, %40'ı geçemez; asıl bakım yine sende
            need = {"forage": "fullness", "scrub": "cleanliness", "snail": "happiness"}.get(kind)
            if need:
                cur = getattr(self.pet, need)
                cap = 5.0 if need == "fullness" else 40.0  # yosun sadece atıştırmalık
                setattr(self.pet, need, max(cur, min(cap, cur + 3.0)))
            self.activity = None
            self.activity_timer = random.uniform(6.0, 14.0)
            self.fish_retarget = random.uniform(1.5, 3.5)
            self.joy_t = max(self.joy_t, 0.9)
            return False
        return True

    def _update_fish(self, dt):
        if self.pet.stage in ("egg", "dead") or self.memorial_t > 0.0:
            return
        if self.hatch_t > 0.0:
            return
        if self.pet.sleeping:
            self._stop_activity(reset_timer=True)
            self._steer(64.0, 34.0, 8.0, dt)
            return

        # isirma / cigneme sirasinda yerinde durur
        if self.bite_t > 0.0 or self.chew_t > 0.0:
            return

        # top oyunu: fark et -> kovala -> burnuyla durt
        if self.ball is not None and self.ball_phase == "play":
            b = self.ball
            dx = b["x"] - self.fish_x
            if self.ball_notice_t > 0.0:
                if abs(dx) > 1.0:
                    self.fish_dir = 1 if dx > 0 else -1
                return
            ty = max(28.0, min(40.0, b["y"] - 2.0))
            self._steer(b["x"], ty, 64.0 * self._stage_speed(), dt, xmin=18.0,
                        xmax=self._fish_xmax(), ymin=27.0, ymax=40.0)
            dist = math.hypot(b["x"] - self.fish_x, b["y"] - self.fish_y)
            if self.ball_kick_cd <= 0.0 and dist < 16.0:
                xdx = b["x"] - self.fish_x
                xdy = b["y"] - self.fish_y
                n = max(1.0, math.hypot(xdx, xdy))
                if abs(xdx) > 0.5:
                    self.fish_dir = 1 if xdx > 0 else -1
                b["vx"] = max(-75.0, min(75.0, b["vx"] + xdx / n * 42.0
                                         + self.fish_dir * 10.0))
                b["vy"] = min(b["vy"] - 12.0, -30.0 + xdy / n * 10.0)
                b["y"] = min(b["y"], 44.0)
                self.ball_kick_cd = 0.24
                self.ball_hits += 1
                self._hop(0.28, 3)
                self.fx.append({
                    "kind": "puff",
                    "x": b["x"] - xdx / n * 4.0, "y": b["y"],
                    "vy": -3, "life": 0.22, "max": 0.22,
                })
            return

        if self.food:
            target = min(self.food, key=lambda f: (f["x"] - self.fish_x) ** 2 + (f["y"] - self.fish_y) ** 2)
            dx = target["x"] - self.fish_x
            if self.notice_t > 0.0:
                # uzaktan fark etti: durur, yeme dogru doner, bakar
                if abs(dx) > 1.0:
                    self.fish_dir = 1 if dx > 0 else -1
                return
            self._steer(target["x"], target["y"], 48.0, dt)
            if math.hypot(target["x"] - self.fish_x, target["y"] - self.fish_y) < 11.0:
                self._start_bite(target)
            return

        mood = self.pet.mood()

        # kendi kendine eğlence: uyanık ve keyfi yerindeyken kendi kendine oynar
        self.care_timer -= dt
        if self.activity is None and self.care_timer <= 0.0:
            self.care_timer = random.uniform(25.0, 50.0)
            low, kind = min((self.pet.fullness, "forage"), (self.pet.happiness, "snail"))
            if low < 35.0:
                self._begin_activity(kind)
                self.say({"forage": "Kendim bulurum!", "scrub": "Kaşın kaşın...",
                          "snail": "Salyangoz abi!"}[kind], 1.8)
        if (self.activity is not None and mood not in ("happy", "ok")
                and self.activity["kind"] not in ("forage", "scrub", "snail")):
            self._stop_activity(reset_timer=True)
        if self.activity is not None:
            if self._update_activity(dt):
                return
        elif mood in ("happy", "ok") and self.pet.energy >= 20.0:
            self.activity_timer -= dt
            if self.activity_timer <= 0.0:
                self._begin_activity()
                if self._update_activity(0.0):
                    return

        # mutlu balık arada bir sevinç zıplaması yapar
        if mood == "happy":
            self.fun_timer -= dt
            if self.fun_timer <= 0.0:
                self.fun_timer = random.uniform(9.0, 17.0)
                self._hop(0.7, 8)
                self.fx.append({
                    "kind": "heart", "x": self.fish_x + self.fish_dir * 10,
                    "y": self.fish_y - 10, "vy": -9, "life": 1.2, "max": 1.2,
                })
                self.bubbles.append({
                    "x": self.fish_x + self.fish_dir * 8, "y": self.fish_y - 6,
                    "r": 2, "ph": random.uniform(0.0, 6.28),
                })

        self.fish_retarget -= dt
        dist = math.hypot(self.fish_tx - self.fish_x, self.fish_ty - self.fish_y)
        if dist < 4.0 or self.fish_retarget <= 0.0:
            if mood == "hungry":
                # dipte yemek arar
                self.fish_tx = random.uniform(26, 102)
                self.fish_ty = random.uniform(35, 41)
            elif mood == "lonely":
                # camın önünde dolaşıp ilgi ister
                self.fish_tx = random.uniform(42, 86)
                self.fish_ty = random.uniform(30, 38)
            elif mood in ("dirty", "tired"):
                # yavaş ve dipte
                self.fish_tx = random.uniform(34, 94)
                self.fish_ty = random.uniform(34, 40)
            else:
                self.fish_tx = random.uniform(28, 100)
                self.fish_ty = random.uniform(28, 38)
            self.fish_retarget = random.uniform(2.5, 5.5)

        speed = {
            "happy": 20.0, "ok": 14.0, "lonely": 18.0,
            "hungry": 12.0, "dirty": 8.0, "tired": 8.0,
        }.get(mood, 14.0)
        if self.hop_t > 0.0:
            speed = max(speed, 28.0)
        speed *= self._stage_speed()
        self._steer(self.fish_tx, self.fish_ty, speed, dt)

    def _start_bite(self, target):
        """Balik yeme ulasti: 'ham' yapar, istahi artar, sonra cigner."""
        try:
            self.food.remove(target)
        except ValueError:
            pass
        self.bite_t = 0.24
        self.chew_t = 0.0
        mx = self.fish_x + self.fish_dir * 10
        my = self.fish_y + 3
        self.fx.append({
            "kind": "puff", "x": mx, "y": my,
            "vy": -4, "life": 0.3, "max": 0.3,
        })
        for _ in range(3):
            self.fx.append({
                "kind": "crumb",
                "x": mx + random.uniform(-2, 2),
                "y": my + random.uniform(-2, 2),
                "vx": self.fish_dir * random.uniform(6, 18),
                "vy": random.uniform(-12, 6),
                "life": 0.4, "max": 0.4,
            })
        self._eat()

    def _eat(self):
        self.pet.fullness = min(100.0, self.pet.fullness + 11.0)
        self.pet.happiness = min(100.0, self.pet.happiness + 2.0)
        self.joy_t = 1.2
        if not self._add_xp(2):
            self.say("Nom nom!", 1.2)

    # ------------------------------- çizim -------------------------------
    def render(self, draw):
        draw.rectangle((0, 0, WIDTH, HEIGHT), fill=BG)
        if self.pet.stage == "dead" or self.memorial_t > 0.0:
            self._render_memorial(draw)
        elif self.menu_open:
            self._render_menu(draw)
        elif self.view == VIEW_TANK:
            self._render_tank(draw)
        elif self.view == VIEW_STATS:
            self._render_stats(draw)
        elif self.view == VIEW_CLOCK:
            self._render_clock(draw)
        else:
            self._render_info(draw)

    def _draw_msg(self, draw):
        """Alt mesaj şeridi: sığmayan yazı iki satıra bölünür."""
        if not self.msg:
            return
        lines = [""]
        for word in self.msg.split():
            joined = (lines[-1] + " " + word).strip()
            if px_width(joined) <= WIDTH - 4 or not lines[-1]:
                lines[-1] = joined
            else:
                lines.append(word)
        lines = lines[:2]
        top = HEIGHT - 3 - 10 * len(lines)
        for i, line in enumerate(lines):
            w = px_width(line)
            x, y = (WIDTH - w) // 2, top + i * 10
            draw.rectangle((max(0, x - 2), y, min(WIDTH - 1, x + w + 1), y + 12), fill=BG)
            ptext(draw, (x, y + 1), line, "px", INK)

    def _hud(self, draw, y=0, blink=True):
        p = self.pet
        if getattr(self, "quiet", False) and min(p.fullness, p.happiness, p.cleanliness, p.energy) > 50:
            return  # boşta ve her şey yolunda: sabit göstergeleri gizle
        gauges = [
            ("food", self.pet.fullness),
            ("heart", self.pet.happiness),
            ("drop", self.pet.cleanliness),
            ("bolt", self.pet.energy),
        ]
        x = 4
        for icon, val in gauges:
            blink_off = blink and val < 25.0 and int(self.t * 2.0) % 2 == 0
            if not blink_off:
                draw_bitmap(draw, ICONS_8[icon], x, y + 1, INK)
            bx = x + 10
            draw.rectangle((bx, y + 3, bx + 17, y + 7), outline=INK)
            fill_w = int(round(15 * max(0.0, min(100.0, val)) / 100.0))
            if fill_w > 0:
                draw.rectangle((bx + 1, y + 4, bx + fill_w, y + 6), fill=INK)
            x += 31

    def _render_tank(self, draw):
        if self.pet.stage == "egg":
            self._render_egg_header(draw)
        else:
            self._hud(draw)

        # kum
        for sx in range(0, WIDTH, 2):
            sy = 52 + int(round(1.2 * math.sin(sx * 0.16 + 0.5)))
            draw.point((sx, sy), fill=INK)
            if (sx // 2) % 3 == 0:
                draw.point((sx + 1, sy + 1), fill=INK)
        for px, py, pr in ((34, 51, 2), (74, 51, 2), (100, 52, 1)):
            draw.ellipse((px - pr, py - pr, px + pr, py + pr), outline=INK)

        # salyangoz arkadaş
        nx, nd = int(self.snail_x), self.snail_dir
        draw.line((nx - 4, 51, nx + 4, 51), fill=INK)
        draw.ellipse((nx - nd - 3, 45, nx - nd + 3, 50), outline=INK)
        draw.point((nx - nd, 47), fill=INK)
        if self.snail_rest <= 0.0:
            draw.line((nx + nd * 4, 50, nx + nd * 5, 47), fill=INK)

        # yosunlar
        self._weed(draw, 10, 51, 16, 0.0)
        self._weed(draw, 118, 51, 20, 1.7)

        # kir lekeleri (baligin arkasinda, camda)
        self._draw_dirt(draw)

        # baloncuklar
        for b in self.bubbles:
            r = b["r"]
            bx = int(round(b["x"]))
            by = int(round(b["y"]))
            draw.ellipse((bx - r, by - r, bx + r, by + r), outline=INK)

        # özel gün süsü (bayrak, ay-yıldız, kalp, pasta, konfeti)
        self._draw_decor(draw)

        # yumurta kabuğu parçaları (çatladıktan sonra bir süre kalır)
        if self.shells_t > 0.0 and self.pet.stage != "egg":
            self._draw_shells(draw)

        # yem taneleri
        for f in self.food:
            fx = int(round(f["x"]))
            fy = int(round(f["y"]))
            draw.ellipse((fx - 2, fy - 2, fx + 2, fy + 2), fill=INK)
            draw.point((fx - 1, fy - 1), fill=BG)

        # yumurta aşaması: sadece yumurta ve bakım ipucu
        if self.pet.stage == "egg":
            self._draw_egg(draw)
            for p in self.fx:
                frac = p["life"] / p["max"]
                if p["kind"] == "heart":
                    draw_heart(draw, p["x"], p["y"], 4, INK)
                elif p["kind"] == "spark":
                    draw_sparkle(draw, p["x"], p["y"], 3 if frac > 0.4 else 2, INK)
            self._draw_msg(draw)
            return

        # lastik top
        self._draw_ball(draw)

        # balık ifadesi: uyku / isirma / cigneme / temizlik / top / yem / sevinc / ruh hali
        mood = self.pet.mood()
        sleeping = self.pet.sleeping
        playing = (self.ball is not None and self.ball_phase == "play")
        if sleeping:
            expr = "sleep"
        elif self.bite_t > 0.0:
            expr = "bite"
        elif self.chew_t > 0.0:
            expr = "chew"
        elif self.sweep_x >= 0.0:
            expr = "happy"
        elif playing and self.ball_notice_t > 0.0:
            expr = "notice"
        elif playing:
            expr = "chase"
        elif self.food and self.notice_t > 0.0:
            expr = "notice"
        elif self.food:
            expr = "chase"
        elif self.joy_t > 0.0:
            expr = "happy"
        else:
            expr = MOOD_EXPR.get(mood, "ok")

        moving = (bool(self.food) or self.bite_t > 0.0 or self.chew_t > 0.0
                  or self.sweep_x >= 0.0 or playing
                  or math.hypot(self.fish_tx - self.fish_x,
                                self.fish_ty - self.fish_y) > 1.0)
        fy = self.fish_y
        fx_draw = self.fish_x
        upside = False
        scale = {"baby": 0.62, "juvenile": 0.80, "adult": 1.0,
                 "elder": 0.94}.get(self.pet.stage, 1.0)
        if self.hatch_t > 0.0:
            # yumurtadan çıkış: ortada büyüyerek yükselir
            frac = max(0.0, min(1.0, self.hatch_t / HATCH_ANIM_S))
            fx_draw = 64.0
            fy = 36.0 + 7.0 * frac
            scale = scale * (0.55 + 0.45 * (1.0 - frac))
            moving = False
        if self.hop_t > 0.0 and self.hop_dur > 0.0:
            progress = 1.0 - (self.hop_t / self.hop_dur)
            fy -= math.sin(progress * math.pi) * self.hop_h
            if self.flip and 0.28 <= progress <= 0.72:
                upside = True
        festive = self._is_newyear()
        if festive:
            # parti şapkası HUD'un üstüne taşmasın
            fy = max(31.0, fy)

        cl = self.pet.cleanliness
        if cl >= 60.0:
            dirt_level = 0
        elif cl >= 42.0:
            dirt_level = 1
        elif cl >= 25.0:
            dirt_level = 2
        else:
            dirt_level = 3

        if self.hop_t <= 0.0:
            fy += math.sin(self.t * (1.3 if sleeping else 2.4)) * 1.0  # süzülme
        self._draw_fish(draw, fx_draw, fy, self.fish_dir,
                        expr, sleeping, self.t, moving,
                        self.blink_left > 0.0 and not sleeping,
                        upside, dirt_level, scale, festive)

        # yem fark etme "!" isareti
        if not sleeping and self.food and self.notice_t > 0.0 and self.bite_t <= 0.0:
            ex = int(round(fx_draw + self.fish_dir * 4))
            ey = max(10, int(round(fy)) - 19 + int(round(math.sin(self.t * 14.0))))
            draw.rectangle((ex, ey, ex + 1, ey + 4), fill=INK)
            draw.rectangle((ex, ey + 6, ex + 1, ey + 7), fill=INK)

        # balığın yanındaki durum balonu (ikon)
        busy = (self.bite_t > 0.0 or self.chew_t > 0.0 or self.notice_t > 0.0
                or self.sweep_x >= 0.0 or self.joy_t > 0.0
                or playing or self.hatch_t > 0.0)
        if not sleeping and not busy and mood in EMOTE_ICON:
            self._draw_emote(draw, fx_draw, fy, self.fish_dir, EMOTE_ICON[mood])

        # efektler
        for p in self.fx:
            frac = p["life"] / p["max"]
            if p["kind"] == "heart":
                draw_heart(draw, p["x"], p["y"], 4, INK)
            elif p["kind"] == "spark":
                draw_sparkle(draw, p["x"], p["y"], 3 if frac > 0.4 else 2, INK)
            elif p["kind"] == "puff":
                r = 2 + int(3 * (1.0 - frac))
                px, py = int(p["x"]), int(p["y"])
                draw.ellipse((px - r, py - r, px + r, py + r), outline=INK)
            elif p["kind"] == "crumb":
                px, py = int(round(p["x"])), int(round(p["y"]))
                draw.point((px, py), fill=INK)
                draw.point((px + 1, py), fill=INK)

        # temizlik supurmesi baligin onunden gecer
        if self.sweep_x >= 0.0:
            self._draw_sweep(draw)

        self._draw_msg(draw)

    def _render_egg_header(self, draw):
        """Yumurta aşamasında üstte ilerleme çubuğu (ihtiyaç çubukları yerine)."""
        pct = int(self.pet.egg_progress / EGG_HATCH_S * 100.0)
        ptext(draw, (4, 0), "Yumurta", font=FONT_SM, fill=INK)
        label = "{}/100".format(pct)
        lw = text_len(draw, label, FONT_SM)
        ptext(draw, (WIDTH - 4 - lw, 0), label, font=FONT_SM, fill=INK)
        bx0, bx1 = 4, WIDTH - 5
        draw.rectangle((bx0, 12, bx1, 16), outline=INK)
        fill_w = int(round((bx1 - bx0 - 2) * max(0.0, min(100, self.pet.egg_progress / EGG_HATCH_S * 100.0)) / 100.0))
        if fill_w > 0:
            draw.rectangle((bx0 + 1, 13, bx0 + fill_w, 15), fill=INK)

    def _draw_egg(self, draw):
        progress = max(0.0, min(1.0, self.pet.egg_progress / EGG_HATCH_S))
        amp = 0.8 + 2.2 * progress
        if self.egg_wiggle_t > 0.0:
            amp += 2.5
        ex = 64.0 + math.sin(self.t * (5.0 + 7.0 * progress)) * amp
        ey = 36.0
        cx, cy = int(round(ex)), int(round(ey))
        rx, ry = 10, 13
        # gövde
        draw.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=INK)
        # parlak noktalar (içi boş benekler)
        for ox, oy, rr in ((-4, 6, 2), (4, 7, 1), (4, -5, 1)):
            draw.ellipse((cx + ox - rr, cy + oy - rr, cx + ox + rr, cy + oy + rr), fill=BG)
        # çatlaklar: ilerleme arttıkça çoğalır
        if progress >= 0.45:
            draw.line([(cx - 1, cy - 12), (cx + 1, cy - 9), (cx - 1, cy - 6),
                       (cx + 2, cy - 3)], fill=BG, width=1)
        if progress >= 0.72:
            draw.line([(cx, cy - 10), (cx - 4, cy - 8), (cx - 2, cy - 5),
                       (cx - 5, cy - 2)], fill=BG, width=1)
            draw.line([(cx + 1, cy - 9), (cx + 5, cy - 7), (cx + 3, cy - 4)],
                      fill=BG, width=1)
        if progress >= 0.9:
            draw.line([(cx - 8, cy + 3), (cx - 5, cy + 5), (cx - 6, cy + 8)],
                      fill=BG, width=1)
            draw.line([(cx + 5, cy + 5), (cx + 8, cy + 3), (cx + 6, cy + 8)],
                      fill=BG, width=1)

    def _draw_shells(self, draw):
        # çatlayan yumurtanın iki kabuk parçası (kumda durur)
        left = [(50, 43), (53, 41), (55, 43), (58, 41), (60, 43),
                (59, 47), (56, 49), (52, 48)]
        right = [(78, 43), (75, 41), (73, 43), (70, 41), (68, 43),
                 (69, 47), (72, 49), (76, 48)]
        draw.polygon(left, fill=INK)
        draw.polygon(right, fill=INK)
        # kabuk üzerindeki küçük benekler
        draw.point((54, 45), fill=BG)
        draw.point((74, 45), fill=BG)

    def _draw_ball(self, draw):
        b = self.ball
        if b is None:
            return
        bx, by, r = int(round(b["x"])), int(round(b["y"])), int(b["r"])
        draw.ellipse((bx - r, by - r, bx + r, by + r), fill=INK)
        # dönen şeritler (içi boş kavisler)
        for off in (-1.6, 1.6):
            dy = int(round(math.sin(b["rot"]) * 1.8 + off))
            if abs(dy) < r:
                span = int(round(math.sqrt(r * r - dy * dy)))
                if span >= 1:
                    draw.line((bx - span + (1 if span > 2 else 0), by + dy,
                               bx + span - (1 if span > 2 else 0), by + dy), fill=BG)
        draw.point((bx - 1, by - r + 2), fill=BG)

    def _draw_snow(self, draw):
        """Yılbaşı: akvaryumda hafif kar yağar."""
        t = self.t
        for i in range(14):
            speed = 7.0 + (i % 4) * 2.2
            sy = 12 + int((t * speed + i * 11) % 36)
            sx = 4 + int((i * 37 + math.sin(t * 1.1 + i * 1.7) * 5.0) % 120)
            if i % 5 == 0:
                draw.point((sx, sy), fill=INK)
                draw.point((sx - 1, sy), fill=INK)
                draw.point((sx + 1, sy), fill=INK)
                draw.point((sx, sy - 1), fill=INK)
                draw.point((sx, sy + 1), fill=INK)
            elif i % 2 == 0:
                draw.point((sx, sy), fill=INK)
                draw.point((sx - 1, sy + 1), fill=INK)
            else:
                draw.point((sx, sy), fill=INK)

    def _draw_fireworks(self, draw):
        """Yılbaşı: gökyüzünde sırayla havai fişekler patlar."""
        t = self.t
        spots = ((28, 27), (98, 26), (58, 34), (78, 25), (22, 36))
        cycle = 2.6
        for idx, (cx0, cy0) in enumerate(spots):
            tt = t + idx * 0.83
            k = int(tt // cycle)
            p = (tt % cycle) / 1.05
            if p >= 1.0:
                continue
            cx = cx0 + ((k * 7 + idx * 5) % 9) - 4
            cy = cy0 + ((k * 5 + idx * 3) % 5) - 2
            if p < 0.16:
                # yükselen fişek
                q = p / 0.16
                yy = int(round(cy + 9 - 9 * q))
                draw.point((cx, yy), fill=INK)
                draw.point((cx, yy - 2), fill=INK)
                continue
            q = (p - 0.16) / 0.84
            r = 2.0 + 9.0 * min(1.0, q * 1.6)
            for a_i in range(8):
                ang = a_i * math.pi / 4.0 + idx * 0.4
                ca, sa = math.cos(ang), math.sin(ang)
                if q < 0.62:
                    draw.point((int(round(cx + ca * r)), int(round(cy + sa * r))), fill=INK)
                    draw.point((int(round(cx + ca * (r - 1.6))),
                                int(round(cy + sa * (r - 1.6)))), fill=INK)
                    if a_i % 2 == 0:
                        r2 = r * 0.55
                        draw.point((int(round(cx + ca * r2)), int(round(cy + sa * r2))), fill=INK)
                else:
                    fall = (q - 0.62) / 0.38
                    if (a_i + int(t * 12)) % 2 == 0 or fall < 0.4:
                        px = cx + ca * (r + 1.5 * fall)
                        py = cy + sa * (r + 1.5 * fall) + 4.0 * fall * fall
                        draw.point((int(round(px)), int(round(py))), fill=INK)
            if q < 0.5:
                draw.point((cx, cy), fill=INK)
                for ox, oy in ((2, 0), (-2, 0), (0, 2), (0, -2)):
                    draw.point((cx + ox, cy + oy), fill=INK)

    def _draw_decor(self, draw):
        """Özel gün süsü: akvaryumun sağ üstünde dalgalanır."""
        sp = self._sp_day
        if not sp:
            return
        visual = sp.get("visual")
        t = self.t
        if self._is_newyear():
            self._draw_snow(draw)
            self._draw_fireworks(draw)
        if visual == "flag":
            fw, fh = 26, 16
            bits = flag_bitmap(fw, fh)
            x0, y0 = WIDTH - 4 - fw, 13
            # dalgalanan bayrak: her sütun hafifçe yukarı/aşağı kayar
            for x in range(fw):
                shift = int(round(math.sin(t * 4.2 - x * 0.5) * 0.9))
                for y in range(fh):
                    if bits[y][x]:
                        draw.point((x0 + x, y0 + y + shift), fill=INK)
            # bayrak direği
            draw.line((x0 - 2, y0 - 1, x0 - 2, y0 + fh + 2), fill=INK, width=1)
            draw.point((x0 - 2, y0 - 2), fill=INK)
        elif visual == "crescent":
            bx = 110 + int(round(math.sin(t * 1.5) * 1.5))
            by = 21 + int(round(math.cos(t * 1.9) * 1.0))
            draw.ellipse((bx - 8, by - 8, bx + 8, by + 8), fill=INK)
            draw.ellipse((bx - 5, by - 10, bx + 11, by + 6), fill=BG)
            draw_sparkle(draw, bx + 6, by - 4, 2 if int(t * 2) % 2 else 3, INK)
        elif visual == "heart":
            pulse = int(round(1.5 + math.sin(t * 3.0) * 1.5))
            draw_heart(draw, 110, 21, 6 + pulse // 2, INK)
            draw_heart(draw, 99, 16 + int(round(math.sin(t * 2.0) * 1.0)), 2, INK)
            if int(t * 2) % 2 == 0:
                draw_heart(draw, 119, 29, 2, INK)
        elif visual == "cake":
            cx, by = 109, 26
            # tabak
            draw.line((cx - 10, by + 1, cx + 10, by + 1), fill=INK, width=2)
            # gövde
            draw.rectangle((cx - 8, by - 6, cx + 8, by), fill=INK)
            # kremalı üst
            for k in range(-7, 8, 3):
                draw.point((cx + k, by - 7), fill=INK)
                draw.point((cx + k + 1, by - 6), fill=BG)
            # mumlar
            for k in (-4, 0, 4):
                draw.line((cx + k, by - 7, cx + k, by - 12), fill=INK, width=1)
                if int(t * 6 + k) % 2 == 0:
                    draw.point((cx + k, by - 14), fill=INK)
                else:
                    draw.point((cx + k - 1, by - 13), fill=INK)
                    draw.point((cx + k + 1, by - 13), fill=INK)
        elif visual == "confetti":
            for i in range(10):
                cxp = 6 + (i * 37 + 11) % 112
                cyp = 13 + int((t * (22 + (i % 3) * 6) + i * 17) % 36)
                if i % 2 == 0:
                    draw.point((cxp, cyp), fill=INK)
                    draw.point((cxp + 1, cyp), fill=INK)
                else:
                    draw.line((cxp, cyp, cxp + 1, cyp + 1), fill=INK)

    def _render_memorial(self, draw):
        name = self.memorial_name or self.pet.name
        # başlık
        draw_centered(draw, "{} melek oldu".format(name), FONT_SM, 0, INK)
        # hale
        draw.ellipse((55, 13, 73, 19), outline=INK)
        # kanatlar
        draw.polygon([(48, 28), (36, 19), (39, 27), (34, 32), (47, 34)], fill=INK)
        draw.polygon([(80, 28), (92, 19), (89, 27), (94, 32), (81, 34)], fill=INK)
        # uyuyan melek balık
        self._draw_fish(draw, 64.0, 33.0, 1, "sleep", False, self.t, False, False,
                        False, 0, 0.72)
        # yıldızlar
        for i, (sx, sy) in enumerate(((22, 20), (104, 22), (30, 39), (100, 40))):
            if int(self.t * 2.0 + i) % 2 == 0:
                draw_sparkle(draw, sx, sy, 2, INK)
        cause = {"neglect": "Bakımsız kaldı", "old_age": "Yaşlılıktan öldü"}.get(
            self.memorial_cause or self.pet.dead_cause, "Veda vakti")
        draw_centered(draw, cause, FONT_SM, 40, INK)
        draw_centered(draw, "Anısı kalbimizde yaşayacak.", FONT_SM, 52, INK)

    def _draw_dirt(self, d):
        cl = self.pet.cleanliness
        if cl >= 70.0:
            return
        amount = min(1.0, (70.0 - cl) / 70.0 * 1.1)
        for i, sp in enumerate(self.dirt):
            if i in self.wiped or sp["th"] > amount:
                continue
            x, y = sp["x"], sp["y"]
            if self.sweep_x >= 0.0 and x <= self.sweep_x:
                continue
            if sp["len"] >= 2:
                d.line((x, y, x + 2, y), fill=INK)
                d.point((x + 1, y + 1), fill=INK)
            else:
                d.point((x, y), fill=INK)
                d.point((x + 1, y), fill=INK)
                d.point((x, y + 1), fill=INK)

    def _draw_sweep(self, d):
        sx = int(round(self.sweep_x))
        # noktali silme cizgisi
        for yy in range(14, 52, 3):
            d.point((sx, yy), fill=INK)
        # parilti izi (supurme cizgisi uzerinde birkac parilti)
        phase = self.t * 20.0
        for i, yy in enumerate((17, 27, 37, 47)):
            ox = int(round(math.sin(phase + i * 1.3) * 1.5))
            draw_sparkle(d, sx + ox, yy, 2 if i % 2 == 0 else 1, INK)

    def _weed(self, d, x, base_y, h, phase):
        pts = []
        for i in range(h + 1):
            y = base_y - i
            xx = x + math.sin(self.t * 1.6 + phase + i * 0.25) * (2.5 * i / h)
            pts.append((xx, y))
        d.line(pts, fill=INK, width=2)

    def _draw_emote(self, d, fish_x, fish_y, direction, kind):
        dx = 1 if direction >= 0 else -1
        bx = fish_x + dx * 25.0
        bx = int(round(max(10.0, min(86.0 if self._decor_active() else 117.0, bx))))
        by = int(round(fish_y - 9.0 + math.sin(self.t * 2.0) * 1.2))
        by = max(10, min(29, by))
        # düşünce balonu kuyruğu (tek küçük nokta)
        px = int(round(fish_x + dx * 14.0))
        py = int(round(fish_y - 4.0))
        d.ellipse((px - 2, py - 2, px + 2, py + 2), outline=INK)
        d.ellipse((bx - 7, by - 7, bx + 7, by + 7), outline=INK)
        if kind == "z":
            ptext(d, (bx - 2, by - 6), "z", font=FONT_SM, fill=INK)
        else:
            draw_bitmap(d, ICONS_6[kind], bx - 3, by - 3, INK)

    def _draw_fish(self, d, x, y, direction, expr, sleeping, t, moving, blink=False,
                   upside=False, dirt_level=0, scale=1.0, festive=False):
        x, y = int(round(x)), int(round(y))
        dx = 1 if direction >= 0 else -1
        sc = max(0.3, min(1.5, float(scale)))

        face = self.turn
        if abs(face) < 0.35:
            face = 0.35 if face >= 0 else -0.35
        wide = abs(face)

        def P(lx, ly):
            lx *= sc
            ly *= sc
            if upside:
                lx, ly = -lx, -ly
            return (int(round(x + face * lx)), int(round(y + ly)))

        def ell(cx, cy, rx, ry, fill=INK):
            sx, sy = P(cx, cy)
            rrx = max(1, int(round(rx * sc * wide)))
            rry = max(1, int(round(ry * sc)))
            d.ellipse((sx - rrx, sy - rry, sx + rrx, sy + rry), fill=fill)

        def poly(pts, fill=INK):
            d.polygon([P(px, py) for px, py in pts], fill=fill)

        def line(pts, fill=INK, width=1):
            d.line([P(px, py) for px, py in pts], fill=fill,
                   width=width if sc >= 0.85 else 1)

        def pt(px, py, fill=INK):
            d.point(P(px, py), fill=fill)

        flap_speed = 4.0
        if moving:
            flap_speed = 10.0
        if expr in ("bite", "chew"):
            flap_speed = 12.0
        flap = math.sin(self.phase if flap_speed < 12.0 else t * flap_speed)

        # kalp seklinde kuyruk (iki lob + gövdeye bakan uc)
        flap_y = flap * 2.2
        ell(-19.0, -4.2 + flap_y, 4.2, 4.2, INK)
        ell(-19.0, 4.2 + flap_y, 4.2, 4.2, INK)
        poly([(-19.0, -7.8 + flap_y), (-10.0, 0.0), (-19.0, 7.8 + flap_y)], INK)

        # sirt ve alt yuzgecler (kucuk, tombul)
        poly([(-5, -7), (1, -8), (-1, -11)], INK)
        poly([(-2, 7), (2, 8), (1, 10)], INK)

        # tombul gövde (180 derece dönünce de ayni elips)
        brx = max(2, int(round(12 * sc * wide)))
        bry = max(2, int(round((10 if self.trait() == "tombul" else 8) * sc)))
        d.ellipse((x - brx, y - bry, x + brx, y + bry), fill=INK)

        # gogus yuzgeci (gövdeden oyulmus, hafif cirpinir)
        fin = math.sin(t * (8.0 if moving else 3.0) + 0.6) * 1.4
        poly([(-3, 1), (-3, 5), (-8, 3 + fin)], BG)

        # kir lekeleri (gövde uzerinde koyu lekeler)
        if dirt_level >= 1:
            ell(-7.0, -4.0, 1.6, 1.4, BG)
            ell(-8.0, 2.5, 1.2, 1.0, BG)
        if dirt_level >= 2:
            ell(-4.0, 5.0, 1.5, 1.2, BG)
            ell(-1.5, -5.0, 1.0, 1.0, BG)
        if dirt_level >= 3:
            ell(-9.0, 5.0, 1.0, 0.9, BG)
            ell(-5.5, -0.5, 1.0, 0.8, BG)

        # yanak alligi (kucuk koyu noktalar)
        if expr not in ("sad", "dirty", "tired", "sleep"):
            pt(2, 3, BG)
            pt(3, 3, BG)

        # goz
        if expr == "sleep" or blink:
            line([(1, -1), (4, 1), (7, 1), (9, -1)], BG)
        elif expr in ("happy", "chew"):
            # mutlu kapali goz (ters yay)
            line([(1, -1), (5, -4), (9, -1)], BG, width=2)
        elif expr in ("sad", "dirty", "tired"):
            ell(5, -2, 4, 4, BG)
            if expr == "tired":
                poly([(1, -7), (9, -7), (9, -1), (1, -1)], INK)
                ell(5, 0, 1.6, 1.6, INK)
            else:
                poly([(1, -7), (9, -7), (9, -4), (1, -4)], INK)
                ell(5, -0.5, 1.8, 1.8, INK)
                pt(5, -1, BG)
            if expr == "sad":
                ell(2.2, 2.6, 1.1, 1.6, BG)  # gozyasi
        elif expr == "hungry":
            # yalvaran buyuk goz
            ell(5, -2, 4, 4, BG)
            ell(6, -1, 2.2, 2.2, INK)
            pt(5, -2, BG)
            pt(6, 0, BG)
        else:
            # parlak buyuk goz
            ell(5, -2, 4, 4, BG)
            look = (0.0, 1.0, 0.0, -1.0)[int(t / 2.3) % 4]  # etrafa bakınır
            ell(5.5 + look, -1, 1.9, 2.0, INK)
            pt(5, -2, BG)

        # agiz
        if expr == "happy":
            line([(3, 3), (5, 5), (7, 5), (9, 3)], BG)
        elif expr in ("sad", "dirty"):
            line([(4, 5), (6, 3), (8, 3), (9, 5)], BG)
        elif expr == "hungry":
            ell(8, 4, 1.5, 1.8, BG)
        elif expr == "tired":
            ell(8, 4, 1.6, 2.0, BG)
        elif expr == "notice":
            ell(8, 4, 1.4, 1.6, BG)
        elif expr == "chase":
            ell(8, 4, 2.0, 2.4, BG)
            ell(8, 5, 1.0, 1.0, INK)
        elif expr == "bite":
            ell(8, 4, 2.6, 3.0, BG)
            ell(7, 5, 1.3, 1.3, INK)
        elif expr == "chew":
            if int(t * 10.0) % 2 == 0:
                ell(8, 4, 1.5, 1.6, BG)
            else:
                line([(5, 4), (7, 5), (9, 4)], BG)
        elif expr == "sleep":
            ell(8, 5, 1.0, 1.3, BG)
        else:
            line([(5, 3), (7, 5), (9, 3)], BG)

        # yılbaşı: parti şapkası ve üflemeli parti borusu (balıkla birlikte hareket eder)
        if festive:
            poly([(-1.5, -7.0), (8.5, -6.5), (4.0, -15.5)], INK)
            line([(0.2, -9.5), (6.8, -9.2)], BG)
            line([(1.8, -12.2), (5.8, -12.0)], BG)
            ell(4.0, -16.3, 1.6, 1.6, INK)
            if not sleeping and expr not in ("bite", "chew"):
                blow = 0.5 + 0.5 * math.sin(t * 5.0)
                length = 5.0 + 6.0 * blow
                line([(9.0, 4.0), (10.0 + length, 2.0)], INK, width=2)
                poly([(10.0 + length, 0.2), (13.0 + length, -1.0),
                      (14.0 + length, 2.8), (10.0 + length, 3.8)], INK)
                if int(t * 5.0) % 4 == 0:
                    pt(15.5 + length, 0.0, INK)
                    pt(17.0 + length, -1.5, INK)
                    pt(16.5 + length, 4.0, INK)

        # uyku baloncuklari
        if sleeping:
            for i, ch in enumerate(("z", "z", "Z")):
                zx = x + dx * 8 + dx * i * 6 + math.sin(t * 2.0 + i) * 1.5
                zy = y - 15 - i * 5 - (int(t * 3.0 + i) % 3)
                ptext(d, (zx, zy), ch, font=FONT_SM, fill=INK)

    def _bar_row(self, draw, y, label, value):
        ptext(draw, (2, y), label, font=FONT, fill=INK)
        bx0, bx1 = 50, 104
        draw.rectangle((bx0, y + 3, bx1, y + 9), outline=INK)
        fill_w = int(round((bx1 - bx0 - 2) * max(0.0, min(100.0, value)) / 100.0))
        if fill_w > 0:
            draw.rectangle((bx0 + 1, y + 4, bx0 + fill_w, y + 8), fill=INK)
        num = str(int(round(value)))
        nw = text_len(draw, num, FONT)
        ptext(draw, (126 - nw, y), num, font=FONT, fill=INK)

    def _render_stats(self, draw):
        pet = self.pet
        self._bar_row(draw, -2, "Yemek", pet.fullness)
        self._bar_row(draw, 9, "Mutluluk", pet.happiness)
        self._bar_row(draw, 20, "Temizlik", pet.cleanliness)
        self._bar_row(draw, 31, "Enerji", pet.energy)
        draw.line((2, 42, 125, 42), fill=INK)
        title = "{} - {}".format(pet.name, pet.stage_name())
        title_font = fit_font(draw, title, (FONT, FONT_SM), WIDTH - 6)
        ptext(draw, (3, 42), title, font=title_font, fill=INK)
        info = "Sv {}  XP {}  {}".format(pet.level, pet.xp, pet.age_text())
        if pet.gen > 1:
            info += "  {}. nesil".format(pet.gen)
        info_font = fit_font(draw, info, (FONT_TINY,), WIDTH - 6)
        ptext(draw, (3, 52), info, font=info_font, fill=INK)

    def _render_clock(self, draw):
        now = datetime.datetime.now()
        time_str = now.strftime("%H:%M")
        tw = text_len(draw, time_str, FONT_BIG)
        ptext(draw, ((WIDTH - tw) / 2.0, 0), time_str, font=FONT_BIG, fill=INK)

        days = ["Pzt", "Sal", "Çar", "Per", "Cum", "Cmt", "Paz"]
        months = ["Oca", "Şub", "Mar", "Nis", "May", "Haz",
                  "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
        date_str = "{} {} {} {}".format(now.day, months[now.month - 1], now.year, days[now.weekday()])
        dw = text_len(draw, date_str, FONT)
        ptext(draw, ((WIDTH - dw) / 2.0, 28), date_str, font=FONT, fill=INK)

        self._hud(draw, y=40)

        pet = self.pet
        line = "Sv {}  Yaş: {}".format(pet.level, pet.age_text())
        lw = text_len(draw, line, FONT_SM)
        ptext(draw, ((WIDTH - lw) / 2.0, 52), line, font=FONT_SM, fill=INK)

    def _render_info(self, draw):
        # SSH / IP ekrani: buyuk IP + hazir ssh komutu
        draw_centered(draw, "SSH ile Bağlan", FONT_SM, 1, INK)
        draw.line((6, 13, WIDTH - 7, 13), fill=INK)
        ip = self._ip or ""
        if not ip:
            draw_centered(draw, "IP bulunamadı", FONT, 22, INK)
            draw_centered(draw, "Wi-Fi bağlantısını kontrol et", FONT_SM, 38, INK)
            return
        # IP'yi sığan en büyük puntoyla ortala
        font_ip = fit_font(draw, ip, FONT_IP_LIST, WIDTH - 10)
        w = text_len(draw, ip, font_ip)
        try:
            bb = font_ip.getbbox(ip)
            h = bb[3] - bb[1]
            top = bb[1]
        except Exception:
            h, top = 12, 0
        y_ip = 25.0 - h / 2.0 - top
        ptext(draw, ((WIDTH - w) / 2.0, y_ip), ip, font=font_ip, fill=INK)
        draw.line((6, 36, WIDTH - 7, 36), fill=INK)

        cmd = "ssh {}@{}".format(self._ssh_user, ip)
        if text_len(draw, cmd, FONT_SM) > WIDTH - 6:
            cmd = "ssh " + ip
        font_cmd = fit_font(draw, cmd, (FONT, FONT_SM), WIDTH - 6)
        draw_centered(draw, cmd, font_cmd, 38, INK)

        host = "Cihaz: {}".format(self._hostname)
        font_host = fit_font(draw, host, (FONT_SM,), WIDTH - 6)
        draw_centered(draw, host, font_host, 50, INK)

    def _render_menu(self, draw):
        # parlak panel + koyu yazı; seçili hücre koyu şerit + parlak yazı
        draw.rectangle((0, 0, WIDTH - 1, HEIGHT - 1), fill=INK)
        for i, (label, _) in enumerate(self.ITEMS):
            col = i // 4
            row = i % 4
            x = self.COLS[col]
            y = self.ROWS[row]
            if i == self.menu_index:
                draw.rectangle((x - 4, y, x + 54, y + 13), fill=BG)
                ptext(draw, (x, y), label, font=FONT, fill=INK)
            else:
                ptext(draw, (x, y), label, font=FONT, fill=BG)
        # alt satirda SSH komutu / IP
        ip = self._ip or ""
        if ip:
            line = "ssh {}@{}".format(self._ssh_user, ip)
            if text_len(draw, line, FONT_SM) > WIDTH - 8:
                line = "IP: " + ip
            if text_len(draw, line, FONT_SM) > WIDTH - 8:
                line = ip
        else:
            line = "IP yok (Wi-Fi?)"
        draw_centered(draw, line, FONT_SM, 52, fill=BG)


# --------------------------------------------------------------------------
# Ekler: yem saati, hastalık, bağ, günlük, ayarlar, telefondan bakım
# --------------------------------------------------------------------------
VIEW_DIARY, VIEW_SET = 4, 5
WEB_PORT = 8080


BaseGame = Game


class GameEx(BaseGame):
    ITEMS = (("Besle", "feed"), ("Oyna", "play"), ("Temizle", "clean"), ("İlaç", "med"),
             ("Uyut", "sleep"), ("İstatistik", "stats"), ("Günlük", "diary"), ("Ayarlar", "settings"))
    ROWS = (0, 13, 26, 39)

    def __init__(self, pet=None):
        BaseGame.__init__(self, pet)
        self.cfg_path = self.pet.path + ".ayar"
        self.cfg = {"night_off": NIGHT_SCREEN_OFF, "web": False,
                    "pin": "%06d" % random.SystemRandom().randrange(1000000)}
        self.cfg.update(Pet._read_save(self.cfg_path) or {})
        self.sel = self.scroll = 0
        self.web = None
        self.web_queue = []
        self.fails, self.locked = 0, 0.0
        self.waited = None
        self.scare_cd = self.scare_t = 0.0
        self.gag_t = 45.0
        away = (time.time() - self.pet.mem.get("last_care", time.time())) / 86400.0
        if away >= 1:
            self.pet.mem["bond"] = max(0, self.pet.mem.get("bond", 40) - 10 * int(away))
            self.note("%d gün yoktun" % int(away))

    def note(self, text):
        log = self.pet.mem.setdefault("diary", [])
        entry = [time.strftime("%d.%m"), text]
        if entry not in log[-3:]:
            log.append(entry)
            del log[:-20]

    def save_cfg(self):
        try:
            with open(self.cfg_path, "w") as f:
                json.dump(self.cfg, f)
        except Exception:
            pass

    def alive(self):
        return self.pet.stage not in ("egg", "dead")

    def do_action(self, action):
        m = self.pet.mem
        if action == "diary":
            self.view, self.scroll = VIEW_DIARY, 0
            return
        if action == "settings":
            self.view, self.sel = VIEW_SET, 0
            return
        if action == "med":
            self.medicine()
            return
        BaseGame.do_action(self, action)

    def cared(self, kind):
        m = self.pet.mem
        m["bond"] = min(100, m.get("bond", 40) + 2)
        m["last_care"] = time.time()
        if kind in ("feed", "play"):
            self.pet.inc("t_%s%d" % (kind, self.pet.gen))

    def act_feed(self):
        food, full, m = len(self.food), self.pet.fullness, self.pet.mem
        BaseGame.act_feed(self)
        if not self.alive():
            return
        if len(self.food) > food:
            self.cared("feed")
            m["hours"] = (m.get("hours", []) + [time.localtime().tm_hour])[-14:]
            if 30 <= full <= 80:  # ölçülü beslenen irileşir
                m["girth"] = min(0.15, m.get("girth", 0.0) + 0.005)
        elif full > 80 and self.msg.startswith("Tokum"):
            m["fat"] = min(8, m.get("fat", 0) + 1)
            if m["fat"] == 5:
                self.note("Göbek yaptım")

    def act_play(self):
        idle = self.ball is None
        BaseGame.act_play(self)
        if self.alive() and idle and self.ball is not None:
            self.cared("play")
            if not self.pet.mem.get("played"):
                self.pet.mem["played"] = True
                self.note("İlk oyunumuz!")

    def act_clean(self):
        idle = self.sweep_x < 0
        BaseGame.act_clean(self)
        if self.alive() and idle and self.sweep_x >= 0:
            self.cared("clean")

    def season(self):
        month = time.localtime().tm_mon
        return "kış" if month in (12, 1, 2) else "yaz" if month in (6, 7, 8) else "ılık"

    def extras(self, dt):
        m, p = self.pet.mem, self.pet
        k = {"kış": 0.7, "yaz": 1.2, "ılık": 1.0}[self.season()]
        p.DECAY = dict(type(p).DECAY, fullness=type(p).DECAY["fullness"] * k)
        today = time.strftime("%Y-%m-%d")
        if m.get("fat_day") != today:
            m["fat_day"], m["fat"] = today, max(0, m.get("fat", 0) - 2)
        self.scare_cd = max(0.0, self.scare_cd - dt)
        self.scare_t = max(0.0, self.scare_t - dt)
        self.gag_t -= dt
        if self.gag_t <= 0.0:
            self.gag_t = random.uniform(60.0, 150.0)
            if not (p.sleeping or m.get("ill") or self.food or self.ball or self.msg):
                text = random.choice(("Hapşu!", "Hık! Hık!", "Pırt... pardon!"))
                if m.get("fat", 0) >= 5:
                    text = "Göbeğim şişti..."
                self.say(text, 1.8)
                self._hop(0.5, 6, flip=text == "Hapşu!")
                for _ in range(6):
                    self.bubbles.append({"x": self.fish_x + random.uniform(-10, 10),
                                         "y": self.fish_y, "r": random.choice((1, 2, 3)),
                                         "ph": random.uniform(0.0, 6.28)})

    def startle(self):
        self.scare_cd, self.scare_t = 90.0, 1.2
        self._wake()
        self.activity = None
        self.fish_tx = 28.0 if self.fish_x > 64 else 100.0
        self.fish_ty, self.fish_retarget = 38.0, 3.0
        self.fish_vx = 90.0 if self.fish_tx > self.fish_x else -90.0
        self._hop(0.4, 7)
        self.say("Ayy! Korktum!", 1.6)

    def medicine(self):
        m = self.pet.mem
        self.view = VIEW_TANK
        if not (self.alive() and m.get("ill")):
            self.say("Hasta değilim!", 1.6)
        elif self.pet.cleanliness < 60:
            self.say("Önce suyu temizle", 1.8)
        elif m.get("dose_day") == time.strftime("%Y-%m-%d"):
            self.say("Bugünlük yeter", 1.6)
        else:
            m["dose_day"] = time.strftime("%Y-%m-%d")
            m["doses"] = m.get("doses", 0) + 1
            if m["doses"] >= 3:
                m.update(ill=False, doses=0, ill_s=0.0, foul_s=0.0)
                self.note("İyileştim!")
                self.say("İyileştim! Cik!", 2.0)
            else:
                self.say("İlaç %d/3" % m["doses"], 1.8)
            self.pet.save()

    def handle_event(self, ev):
        if self.alive() or self.pet.stage == "egg":
            if not self.menu_open and self.view == VIEW_SET:
                self.ui_idle_t = 0.0
                if ev in ("up", "down"):
                    self.sel = (self.sel + (1 if ev == "down" else -1)) % 3
                elif ev in ("press", "a"):
                    if self.sel == 2:
                        self.running = False
                    else:
                        key = ("night_off", "web")[self.sel]
                        self.cfg[key] = not self.cfg[key]
                        self.save_cfg()
                else:
                    self.view = VIEW_TANK
                return
            if not self.menu_open and self.view == VIEW_DIARY and ev in ("up", "down"):
                self.ui_idle_t = 0.0
                last = max(0, len(self.pet.mem.get("diary", [])) - 4)
                self.scroll = max(0, min(last, self.scroll + (1 if ev == "down" else -1)))
                return
        was_tank = not self.menu_open and self.view == VIEW_TANK
        if (was_tank and self.alive() and self.scare_cd <= 0.0
                and ev in ("up", "down", "press") and (self.pet.sleeping or self._is_night())):
            self.startle()
            return
        BaseGame.handle_event(self, ev)
        # tanıma: güveniyorsa yanına gelir, çekingense yosuna kaçar
        if was_tank and ev in ("up", "down") and self.alive() and not self.pet.sleeping:
            bond = self.pet.mem.get("bond", 40)
            act = self._begin_activity("greet")
            if bond < 25:
                act["tx"], act["ty"] = 28.0, 38.0
                self.say("...blub?", 1.4)

    def _stage_speed(self):
        m = self.pet.mem
        k = {"kış": 0.75, "yaz": 1.15, "ılık": 1.0}[self.season()]
        k *= 0.5 if m.get("ill") else 0.7 if m.get("fat", 0) >= 5 else 1.0
        return BaseGame._stage_speed(self) * k

    def _draw_fish(self, d, x, y, *args, **kw):
        m, args = self.pet.mem, list(args)
        fat = m.get("fat", 0) >= 5
        sc = args[8] = args[8] * (1.0 + m.get("girth", 0.0))
        if fat:  # şiş balık dengede duramaz
            y += math.sin(self.t * 3.0) * 2.5
        BaseGame._draw_fish(self, d, x, y, *args, **kw)
        x, y = int(round(x)), int(round(y))
        dx = 1 if self.turn >= 0 else -1
        sleeping = args[2]
        if fat:
            d.ellipse((x - 6, y + int(3 * sc), x + 6, y + int(11 * sc)), fill=INK)
        if self.season() == "kış":  # atkı
            for off in (0, 2):
                d.line((x - dx * off, y - int(6 * sc), x - dx * off, y + int(6 * sc)), fill=BG)
            d.line((x - dx, y + int(6 * sc), x - dx * 5, y + int(11 * sc)), fill=INK, width=3)
        elif self.season() == "yaz" and not sleeping and 11 <= time.localtime().tm_hour < 17:
            ex, ey = x + int(dx * 5 * sc), y - int(2 * sc)
            d.rectangle((ex - 4, ey - 3, ex + 4, ey + 2), fill=INK, outline=BG)
            d.point((ex - 2, ey - 1), fill=BG)
            d.line((ex - dx * 4, ey - 1, ex - dx * 8, ey - 2), fill=BG)
        if self.scare_t > 0.0:
            for ox in (-3, 3):
                d.rectangle((x + ox, y - 19, x + ox + 1, y - 14), fill=INK)
                d.rectangle((x + ox, y - 12, x + ox + 1, y - 11), fill=INK)
        if self.pet.mem.get("ill"):
            for ox, oy in ((-7, -3), (-4, 3), (-1, -5), (-9, 2), (0, 5)):
                d.rectangle((x + ox, y + oy, x + ox + 1, y + oy + 1), fill=BG)

    def update(self, dt):
        m = self.pet.mem
        stage = self.pet.stage
        if self.alive():
            if self.pet.cleanliness < 25:
                m["foul_s"] = m.get("foul_s", 0.0) + dt
            elif not m.get("ill"):
                m["foul_s"] = 0.0
            if not m.get("ill") and m.get("foul_s", 0) > 86400:
                m.update(ill=True, doses=0, ill_s=0.0)
                self.note("Hastalandım")
                self.say("Kendimi kötü hissediyorum", 2.5)
            if m.get("ill"):
                m["ill_s"] = m.get("ill_s", 0.0) + dt
                if m["ill_s"] > 10 * 86400:
                    self.pet.neglect_s = NEGLECT_LIMIT_S * 2
            # yem saatini öğrenme
            now = time.localtime()
            slot = (now.tm_yday, now.tm_hour)
            if (self.waited != slot and m.get("hours", []).count(now.tm_hour) >= 3
                    and self.pet.fullness < 75 and not self.pet.sleeping and not self.food
                    and self.ball is None):
                self.waited = slot
                act = self._begin_activity("greet")
                act.update(t=20.0, dur=20.0, ty=29.0)
                self.say("Yem saati!", 2.5)
                self.note("Yem bekledim")
        if self.alive():
            self.extras(dt)
        BaseGame.update(self, dt)
        if self.pet.stage != stage and self.pet.stage in ("juvenile", "adult", "elder"):
            self.note("Büyüdüm: " + STAGE_TR[self.pet.stage])
        self.run_web()

    def run_web(self):
        while self.web_queue:
            self.web_queue.pop(0)
            self.do_action("feed")
        if self.cfg["web"] and self.web is None:
            try:
                self.web = start_web(self)
            except OSError:
                self.cfg["web"] = False
                self.say("Web açılamadı", 2.0)
        elif not self.cfg["web"] and self.web is not None:
            self.web.shutdown()
            self.web.server_close()
            self.web = None

    def render(self, draw):
        if self.menu_open or self.view not in (VIEW_DIARY, VIEW_SET) or not (
                self.alive() or self.pet.stage == "egg"):
            return BaseGame.render(self, draw)
        draw.rectangle((0, 0, WIDTH, HEIGHT), fill=BG)
        if self.view == VIEW_DIARY:
            ptext(draw, (2, 0), "Günlük   Bağ %%%d" % self.pet.mem.get("bond", 40), font=FONT_SM, fill=INK)
            log = self.pet.mem.get("diary", [])[::-1]
            for i, (day, text) in enumerate(log[self.scroll:self.scroll + 4]):
                ptext(draw, (2, 14 + i * 12), "%s %s" % (day, text), font=FONT_SM, fill=INK)
            if not log:
                ptext(draw, (2, 20), "Henüz anı yok", font=FONT_SM, fill=INK)
            return
        rows = ("Gece: " + ("kapalı" if self.cfg["night_off"] else "loş"),
                "Telefon: " + ("açık" if self.cfg["web"] else "kapalı"), "Çıkış")
        for i, label in enumerate(rows):
            ptext(draw, (2, i * 13), (">" if i == self.sel else " ") + label, font=FONT, fill=INK)
        if self.cfg["web"]:
            ptext(draw, (2, 41), "%s:%d" % (self._ip or "IP yok", WEB_PORT), font=FONT_SM, fill=INK)
            ptext(draw, (2, 52), "PIN " + self.cfg["pin"], font=FONT_SM, fill=INK)


def start_web(game):
    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def page(self, note=""):
            p = game.pet
            body = ('<meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                    '<h2>%s</h2><p>Tokluk %d%% · Mutluluk %d%% · Temizlik %d%%</p><p>%s</p>'
                    '<form method="post">PIN <input name="pin" type="password" inputmode="numeric">'
                    ' <button>Yem ver</button></form>') % (
                        html.escape(p.name), p.fullness, p.happiness, p.cleanliness, note)
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))

        def do_GET(self):
            self.page()

        def do_POST(self):
            try:
                size = max(0, min(100, int(self.headers.get("Content-Length", 0))))
            except ValueError:
                size = 0
            data = self.rfile.read(size).decode("ascii", "ignore")
            if time.monotonic() < game.locked:
                return self.page("Çok fazla deneme, 10 dakika bekle.")
            if data != "pin=" + game.cfg["pin"]:
                game.fails += 1
                if game.fails >= 5:
                    game.fails, game.locked = 0, time.monotonic() + 600
                return self.page("PIN yanlış.")
            game.fails = 0
            if not game.web_queue:
                game.web_queue.append("feed")
            self.page("Yem gönderildi.")

        def log_message(self, *args):
            pass

    server = HTTPServer(("", WEB_PORT), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


Game = GameEx


# --------------------------------------------------------------------------
# Donanım katmanı
# --------------------------------------------------------------------------
class Hardware(object):
    def __init__(self):
        self.pins = {
            PIN_UP: "up",
            PIN_DOWN: "down",
            PIN_LEFT: "left",
            PIN_RIGHT: "right",
            PIN_PRESS: "press",
            PIN_KEY1: "a",
            PIN_KEY2: "b",
            PIN_KEY3: "c",
        }
        GPIO.setmode(GPIO.BCM)
        GPIO.setwarnings(False)
        for pin in self.pins:
            GPIO.setup(pin, GPIO.IN, pull_up_down=GPIO.PUD_UP)
        self.last = dict((pin, 1) for pin in self.pins)
        self.last_t = dict((pin, 0.0) for pin in self.pins)

        self.disp = SH1106.SH1106()
        self.disp.Init()
        self.disp.clear()
        self.set_bright(0xCF)

        self.image = Image.new("1", (WIDTH, HEIGHT), 1)
        self.draw = ImageDraw.Draw(self.image)

    def set_bright(self, level):
        try:
            self.disp.command(0x81)
            self.disp.command(level)
        except Exception:
            pass

    def poll(self):
        now = time.monotonic()
        events = []
        for pin, name in self.pins.items():
            val = GPIO.input(pin)
            if val != self.last[pin]:
                self.last[pin] = val
                if val == 0 and now - self.last_t[pin] > 0.05:
                    self.last_t[pin] = now
                    events.append(name)
        return events

    def show(self, off=False):
        frame = Image.new("1", (WIDTH, HEIGHT), 1)
        if not off:  # dakikada bir 1 piksel kaydır (yanma önlemi)
            dx, dy = ((0, 0), (1, 0), (1, 1), (0, 1))[int(time.monotonic() / 60) % 4]
            frame.paste(self.image, (dx, dy))
        self.disp.ShowImage(self.disp.getbuffer(frame))

    def cleanup(self):
        try:
            self.disp.clear()
        except Exception:
            pass
        try:
            GPIO.cleanup()
        except Exception:
            pass


def main():
    if not HAS_HW:
        print("Bu program Raspberry Pi uzerinde calisir.")
        print("Gerekli: RPi.GPIO, spidev ve SH1106.py / config.py dosyalari.")
        return 1

    hw = Hardware()
    game = Game()
    last_frame = time.monotonic()
    last_save = time.monotonic()
    signal.signal(signal.SIGTERM, lambda *a: setattr(game, "running", False))
    screen_off = False
    frames, busy, last_log = 0, 0.0, time.monotonic()
    idle = 0.0
    dimmed = False
    level = None

    try:
        while game.running:
            now = time.monotonic()
            dt = now - last_frame
            last_frame = now

            events = hw.poll()
            woke = bool(events) and screen_off
            if events:
                idle = 0.0
            for ev in ([] if woke else events):  # ilk tuş sadece ekranı açar
                game.handle_event(ev)

            game.update(dt)
            game.render(hw.draw)
            screen_off = (game.cfg["night_off"] and idle > 120.0 and game.pet.sleeping
                          and game._is_night())
            game.quiet = dimmed
            hw.show(screen_off)
            frames += 1
            busy += time.monotonic() - now
            if now - last_log > 60.0:
                print("kare süresi: %.0f ms" % (1000 * busy / frames), flush=True)
                frames, busy, last_log = 0, 0.0, now

            idle += dt
            dimmed = idle > 120.0
            hour = time.localtime().tm_hour
            want = (0x60 if 7 <= hour < 9 else 0xCF if 9 <= hour < 20
                    else 0x40 if 20 <= hour < 23 else 0x01)
            if not dimmed:
                want = max(want, 0x40)  # tuşa basınca gece de görünsün
            elif want > 0x10:
                want = 0x10
            if want != level:
                level = want
                hw.set_bright(level)

            if now - last_save > 20.0:
                last_save = now
                game.pet.save()

            time.sleep(0.02)
    except KeyboardInterrupt:
        pass
    finally:
        game.pet.save()
        hw.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
