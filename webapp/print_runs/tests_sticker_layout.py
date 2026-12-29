"""Engine-level checks on sticker geometry: the readability promise.

Fixtures are the two real tracklists (public Discogs metadata) where a
render of the collection broke it: Angelic's AAA1 drawn over the title,
and Romanthony's remix names cut off with "…" at the smallest font.
"""

import json
from pathlib import Path

from django.test import SimpleTestCase
from reportlab.pdfbase.pdfmetrics import stringWidth

from sleeve_notes import sticker_layout as L
from sleeve_notes.preview import render_release_stickers_svg


ANGELIC = {
    "id": 14893,
    "artist": "Angelic",
    "title": "It's My Turn",
    "compilation": False,
    "rpm": ["33⅓"],
    "tracks": [
        {"position": "A1", "title": "It's My Turn (Rank 1 Mix)", "duration": "7:58"},
        {"position": "A2", "title": "It's My Turn (Ariel Mix)", "duration": "7:35"},
        {"position": "AA1", "title": "It's My Turn (4 Strings Mix)", "duration": "8:04"},
        {"position": "AAA1", "title": "It's My Turn (Original Mix)", "duration": "7:59"},
    ],
}

ROMANTHONY = {
    "id": 14892,
    "artist": "Romanthony Presents Naida",
    "title": "Do You Think You Can Love Me",
    "compilation": False,
    "rpm": ["33⅓"],
    "tracks": [
        {"position": "A1", "title": "Do You Think You Can Love Me (Lookin' Glasgow Remix Vox #40)", "duration": ""},
        {"position": "A2", "title": "Do You Think You Can Love Me (Soundsystem Vocal #40)", "duration": ""},
        {"position": "B1", "title": "Do You Think You Can Love Me (Tru-Skool Vocal #14)", "duration": ""},
        {"position": "B2", "title": "Do You Think You Can Love Me (DJ MK Vocal #66)", "duration": ""},
    ],
}


# The one release in the owner's collection whose header was cut at the
# default size; the tracks are placeholders that split it over two stickers.
AGE_OF_LOVE = {
    "id": 1,
    "artist": "Various",
    "title": "Age Of Love 15 Years Anniversary Vinyl Sampler 1/3",
    "compilation": True,
    "rpm": ["33⅓"],
    "tracks": [
        {"position": f"{side}{n}", "artist": "Age Of Love", "title": "The Age Of Love", "duration": "6:30"}
        for side in "ABCD" for n in (1, 2)
    ],
}

# Headers that fit at full size. Every track has a duration, so the golden
# file only pins the header and an ordinary track block.
FITTING_HEADERS = {
    "plain": ANGELIC,
    "split": {**AGE_OF_LOVE, "title": "Age Of Love", "rpm": ["33⅓", "45"]},
    # Without its suffix this title only just fits: 211.6 of the 215.4 pt.
    "just_fits": {**ANGELIC, "title": AGE_OF_LOVE["title"]},
    "no_rpm": {**ANGELIC, "artist": "Romanthony Presents Naida", "rpm": []},
}
GOLDEN = Path(__file__).parent / "testdata" / "stickers_fitting_headers.json"


class RecordingDrawer:
    def __init__(self):
        self.texts: list[dict] = []

    def text(self, x, y, text, *, font, size, color, anchor="start"):
        self.texts.append(dict(x=x, y=y, text=text, font=font, size=size, anchor=anchor))

    def rect(self, *a, **kw): pass
    def line(self, *a, **kw): pass
    def circle(self, *a, **kw): pass
    def qr(self, *a, **kw): pass


def draw(release, layout=None, **kw):
    layout = layout or L.derive_layout()
    drawer = RecordingDrawer()
    fit = L.draw_sticker(
        drawer, 0.0, 0.0, release, L.group_tracks_by_side(release["tracks"]), {}, layout, **kw
    )
    return drawer, fit


class FullRecordingDrawer:
    """Every drawing call with all its arguments, as comparable text."""

    def __init__(self):
        self.calls: list[str] = []

    def __getattr__(self, name):
        def record(*args, **kw):
            values = [*args, *(f"{k}={self._fmt(v)}" for k, v in sorted(kw.items()))]
            self.calls.append(" ".join([name, *map(self._fmt, values)]))
        return record

    @staticmethod
    def _fmt(value):
        return f"{value:.3f}" if isinstance(value, float) else str(value)


def full_output(release, layout):
    bpm = {
        t["position"]: {"bpm": 138, "key_camelot": "8A", "bpm_confidence": "high"}
        for t in release["tracks"][::2]
    }
    drawer = FullRecordingDrawer()
    L.draw_sticker_pages(drawer, [release], {release["id"]: bpm}, layout, lambda page: None)
    return drawer.calls


def header_lines(release, layout=None, **kw):
    """The artist and title line drawn on a release's first sticker, the fit, and the drawer."""
    layout = layout or L.derive_layout()
    drawer = RecordingDrawer()
    sides = L.split_release_into_stickers(release)
    fit = L.draw_sticker(drawer, 0.0, 0.0, release, sides[0], {}, layout, len(sides), **kw)
    top = layout.sticker_h - L.PAD_Y
    artist_y = top - L.HEADER_ARTIST_PT
    by_y = {round(t["y"], 3): t for t in drawer.texts if t["anchor"] == "start"}
    return (
        by_y.get(round(artist_y, 3)),
        by_y.get(round(artist_y - L.HEADER_TITLE_PT - 1, 3)),
        fit,
        drawer,
    )


def track_rows(drawer, layout=None):
    """Position texts and title lines: everything drawn below the header."""
    layout = layout or L.derive_layout()
    below_header = layout.sticker_h - L.PAD_Y - L.HEADER_H
    positions = [t for t in drawer.texts if t["font"] == "Courier-Bold"]
    titles = [
        t for t in drawer.texts
        if t["font"] == "Helvetica" and t["anchor"] == "start" and t["y"] < below_header
    ]
    return positions, titles


class HeaderFitTests(SimpleTestCase):
    maxDiff = None

    def test_fitting_headers_draw_exactly_what_they_did_before(self):
        """The golden file was recorded with the engine from before header
        shrinking (commit a21f29b), so this compares against real old output."""
        golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
        self.assertEqual(set(golden), set(FITTING_HEADERS))
        for name, release in FITTING_HEADERS.items():
            with self.subTest(name):
                self.assertEqual(full_output(release, L.derive_layout()), golden[name])

    def test_long_title_shrinks_instead_of_being_cut(self):
        artist, title, fit, _ = header_lines(AGE_OF_LOVE)
        self.assertEqual(title["text"], f"{AGE_OF_LOVE['title']}  [A·B]")
        self.assertEqual(title["size"], 8.0)
        self.assertEqual(artist["size"], L.HEADER_ARTIST_PT)
        self.assertEqual(fit.header_truncated, ())
        self.assertTrue(fit.lossless)
        self.assertFalse(fit.uses_fallback)

    def test_long_artist_shrinks_and_stays_clear_of_the_rpm(self):
        release = {**ANGELIC, "artist": "Romanthony Presents Naida And The Others"}
        artist, title, fit, drawer = header_lines(release)
        self.assertEqual(artist["text"], release["artist"])
        self.assertLess(artist["size"], L.HEADER_ARTIST_PT)
        self.assertGreaterEqual(artist["size"], L.HEADER_FONT_FLOOR)
        self.assertEqual(title["size"], L.HEADER_TITLE_PT)
        self.assertTrue(fit.lossless)
        rpm = next(t for t in drawer.texts if t["text"] == "33 1/3")
        rpm_left = rpm["x"] - stringWidth(rpm["text"], rpm["font"], rpm["size"])
        artist_right = artist["x"] + stringWidth(artist["text"], artist["font"], artist["size"])
        self.assertLess(artist_right, rpm_left)

    def test_cut_only_at_the_floor_and_reported(self):
        release = {**ANGELIC, "artist": "Endless Artist " * 10, "title": "Endless Title " * 10}
        artist, title, fit, _ = header_lines(release)
        for line in (artist, title):
            self.assertEqual(line["size"], L.HEADER_FONT_FLOOR)
            self.assertTrue(line["text"].endswith("…"))
        self.assertEqual(fit.header_truncated, ("artist", "title"))
        self.assertTrue(fit.uses_fallback)
        self.assertFalse(fit.lossless)

    def test_hidden_header_lines_never_count_as_cut(self):
        release = {**ANGELIC, "artist": "Endless Artist " * 10, "title": "Endless Title " * 10}
        _, _, fit, _ = header_lines(release, show_artist=False, show_title=False)
        self.assertEqual(fit.header_truncated, ())

    def test_track_block_does_not_move_when_the_header_shrinks(self):
        def below_header(release):
            _, _, _, drawer = header_lines(release)
            return drawer.texts[3:]  # after the RPM, artist and title

        short = {**AGE_OF_LOVE, "title": "Age Of Love"}
        self.assertEqual(below_header(AGE_OF_LOVE), below_header(short))

    def test_header_floor_is_not_below_the_track_floor(self):
        self.assertGreaterEqual(L.HEADER_FONT_FLOOR, L.TRACK_FONT_FLOOR)


class PositionColumnTests(SimpleTestCase):
    def test_long_vinyl_position_does_not_overlap_the_title(self):
        drawer, _ = draw(ANGELIC)
        positions, titles = track_rows(drawer)
        self.assertEqual([p["text"] for p in positions], ["A1", "A2", "AA1", "AAA1"])
        for pos in positions:
            title = next(t for t in titles if abs(t["y"] - pos["y"]) < 0.01)
            pos_right = pos["x"] + stringWidth(pos["text"], pos["font"], pos["size"])
            self.assertLess(pos_right, title["x"], f"{pos['text']} runs into its title")

    def test_titles_share_one_left_edge(self):
        drawer, _ = draw(ANGELIC)
        _, titles = track_rows(drawer)
        self.assertEqual(len({round(t["x"], 3) for t in titles}), 1)

    def test_ordinary_positions_keep_the_old_column(self):
        for size in L.TRACK_FONT_CANDIDATES:
            self.assertEqual(
                L.column_widths(size, 250, ["A1", "B2", "AA1"]),
                L.column_widths(size, 250),
            )


class LongTitleTests(SimpleTestCase):
    def test_no_track_text_below_the_floor(self):
        drawer, fit = draw(ROMANTHONY)
        _, titles = track_rows(drawer)
        self.assertTrue(titles)
        for t in titles:
            self.assertGreaterEqual(t["size"], L.TRACK_FONT_FLOOR)
        self.assertGreaterEqual(fit.tracks.font, L.TRACK_FONT_FLOOR)

    def test_wraps_instead_of_cutting_off(self):
        drawer, fit = draw(ROMANTHONY)
        _, titles = track_rows(drawer)
        drawn = " ".join(t["text"] for t in titles)
        self.assertNotIn("…", drawn)
        for track in ROMANTHONY["tracks"]:
            self.assertIn(track["title"], drawn)
        self.assertTrue(fit.tracks.wrapped)
        self.assertEqual(fit.tracks.truncated, ())
        self.assertTrue(fit.uses_fallback)
        self.assertTrue(fit.lossless)

    def test_wrapped_lines_stay_inside_the_title_column_and_the_sticker(self):
        layout = L.derive_layout()
        drawer, fit = draw(ROMANTHONY, layout)
        _, titles = track_rows(drawer, layout)
        left = titles[0]["x"]
        for t in titles:
            self.assertLessEqual(
                stringWidth(t["text"], t["font"], t["size"]), fit.tracks.middle_w + 0.01
            )
            self.assertAlmostEqual(t["x"], left)
            self.assertGreaterEqual(t["y"], L.PAD_Y - 0.01)
        self.assertLessEqual(max(t["x"] for t in titles), layout.sticker_w)

    def test_svg_preview_shows_the_same_lines(self):
        svg = "".join(render_release_stickers_svg(ROMANTHONY, {}, L.derive_layout()))
        self.assertNotIn("…", svg)
        self.assertIn("#40)", svg)

    def test_truncation_only_with_the_flag(self):
        release = {
            **ROMANTHONY,
            "tracks": [
                {"position": f"A{i}", "title": "Endless Remix " * 30, "duration": ""}
                for i in range(1, 5)
            ],
        }
        layout = L.derive_layout(70, 42.4)
        drawer, fit = draw(release, layout)
        _, titles = track_rows(drawer, layout)
        cut = [t for t in titles if "…" in t["text"]]
        self.assertTrue(cut)
        self.assertTrue(fit.tracks.truncated)
        self.assertFalse(fit.lossless)
        for t in titles:
            self.assertGreaterEqual(t["size"], L.TRACK_FONT_FLOOR)

    def test_a_sticker_that_fits_uses_no_fallback(self):
        _, fit = draw(ANGELIC)
        self.assertEqual(fit.tracks.font, L.TRACK_FONT_CANDIDATES[0])
        self.assertFalse(fit.uses_fallback)

    def test_hidden_titles_never_count_as_cut(self):
        _, fit = draw(ROMANTHONY, show_track_title=False)
        self.assertFalse(fit.uses_fallback)


class WrapTextTests(SimpleTestCase):
    def test_breaks_on_words_and_flags_only_real_loss(self):
        lines, truncated = L.wrap_text("one two three four", 40, "Helvetica", 10, 4)
        self.assertEqual(" ".join(lines), "one two three four")
        self.assertFalse(truncated)
        lines, truncated = L.wrap_text("one two three four", 40, "Helvetica", 10, 2)
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[-1].endswith("…"))
        self.assertTrue(truncated)

    def test_terminates_when_the_column_is_narrower_than_one_glyph(self):
        for max_w in (2, 0, -10):
            lines, truncated = L.wrap_text("A Bc", max_w, "Helvetica", 10, 2)
            self.assertEqual(len(lines), 2)
            self.assertTrue(truncated)

    def test_hard_breaks_a_word_wider_than_the_line(self):
        lines, truncated = L.wrap_text("Supercalifragilistic", 30, "Helvetica", 10, 5)
        self.assertEqual("".join(lines), "Supercalifragilistic")
        self.assertFalse(truncated)
        for line in lines:
            self.assertLessEqual(stringWidth(line, "Helvetica", 10), 30)
