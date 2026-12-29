"""Engine-level checks on sticker geometry: the readability promise.

Fixtures are the two real tracklists (public Discogs metadata) where a
render of the collection broke it: Angelic's AAA1 drawn over the title,
and Romanthony's remix names cut off with "…" at the smallest font.
"""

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

# One made-up duration, so the column exists and titles have less room.
ROMANTHONY_TIMED = {
    **ROMANTHONY,
    "tracks": [{**t, "duration": "6:30" if t["position"] == "B2" else ""} for t in ROMANTHONY["tracks"]],
}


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
        drawer, fit = draw(ROMANTHONY_TIMED)
        _, titles = track_rows(drawer)
        drawn = " ".join(t["text"] for t in titles)
        self.assertNotIn("…", drawn)
        for track in ROMANTHONY_TIMED["tracks"]:
            self.assertIn(track["title"], drawn)
        self.assertTrue(fit.tracks.wrapped)
        self.assertEqual(fit.tracks.truncated, ())
        self.assertTrue(fit.uses_fallback)
        self.assertTrue(fit.lossless)

    def test_wrapped_lines_stay_inside_the_title_column_and_the_sticker(self):
        layout = L.derive_layout()
        drawer, fit = draw(ROMANTHONY_TIMED, layout)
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
        svg = "".join(render_release_stickers_svg(ROMANTHONY_TIMED, {}, L.derive_layout()))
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


class EmptyDurationColumnTests(SimpleTestCase):
    KEYS = {t["position"]: {"bpm": 128, "key_camelot": "12B"} for t in ROMANTHONY["tracks"]}

    def test_the_title_gets_exactly_the_duration_column(self):
        for size in L.TRACK_FONT_CANDIDATES:
            pos, middle, dur, key, bpm = L.column_widths(size, 250)
            pos2, middle2, dur2, key2, bpm2 = L.column_widths(size, 250, with_duration=False)
            self.assertEqual((pos2, dur2, key2, bpm2), (pos, 0.0, key, bpm))
            self.assertAlmostEqual(middle2, middle + dur)

    def test_titles_no_longer_wrap_for_an_empty_column(self):
        _, timed = draw(ROMANTHONY_TIMED)
        _, fit = draw(ROMANTHONY)
        self.assertEqual(timed.tracks.wrapped, ("A1",))
        self.assertEqual(fit.tracks.wrapped, ())
        self.assertFalse(fit.uses_fallback)

    def test_wider_titles_stay_clear_of_the_key(self):
        layout = L.derive_layout()
        drawer = RecordingDrawer()
        L.draw_sticker(
            drawer, 0.0, 0.0, ROMANTHONY, L.group_tracks_by_side(ROMANTHONY["tracks"]),
            self.KEYS, layout,
        )
        _, titles = track_rows(drawer, layout)
        keys = [t for t in drawer.texts if t["text"] == "12B"]
        self.assertEqual(len(keys), len(titles))
        key_left = keys[0]["x"] - stringWidth("12B", keys[0]["font"], keys[0]["size"])
        for t in titles:
            self.assertLess(t["x"] + stringWidth(t["text"], t["font"], t["size"]), key_left)

    def test_decided_per_sticker_not_per_release(self):
        release = {
            **ROMANTHONY,
            "tracks": ROMANTHONY_TIMED["tracks"]
            + [{**t, "position": t["position"].translate(str.maketrans("AB", "CD"))}
               for t in ROMANTHONY["tracks"]],
        }
        stickers = L.split_release_into_stickers(release)
        self.assertEqual([sorted(s) for s in stickers], [["A", "B"], ["C", "D"]])
        layout = L.derive_layout()
        timed, untimed = (
            L.draw_sticker(RecordingDrawer(), 0.0, 0.0, release, s, {}, layout, 2).tracks
            for s in stickers
        )
        self.assertEqual(timed, draw(ROMANTHONY_TIMED)[1].tracks)
        self.assertEqual(untimed.middle_w, draw(ROMANTHONY)[1].tracks.middle_w)
        self.assertGreater(untimed.middle_w, timed.middle_w)


class LoggingDrawer:
    """Writes every drawing call, with all its arguments, as one line."""

    def __init__(self):
        self.lines: list[str] = []

    def __getattr__(self, name):
        def call(*args, **kw):
            values = [*args, *(f"{k}={self._fmt(v)}" for k, v in sorted(kw.items()))]
            self.lines.append(" | ".join([name, *map(self._fmt, values)]))
        return call

    @staticmethod
    def _fmt(value):
        return f"{value:.2f}" if isinstance(value, float) else str(value)


def stickers_with_durations_log() -> str:
    bpm = {
        "A1": {"bpm": 138, "key_camelot": "8A", "bpm_confidence": "high"},
        "A2": {"bpm": 92, "key_camelot": "12B", "bpm_confidence": "single"},
    }
    default, small = L.derive_layout(), L.derive_layout(70, 42.4)
    lines: list[str] = []
    for name, release, layout, options in (
        ("every track timed", ANGELIC, default, {}),
        ("one track timed, title wraps", ROMANTHONY_TIMED, default, {}),
        ("small sticker, titles cut", ROMANTHONY_TIMED, small, {"qr": False, "show_rpm": False}),
        ("duration toggle off", ROMANTHONY_TIMED, default, {"show_duration": False}),
        ("no side labels", ROMANTHONY_TIMED, default, {"show_sides": False}),
    ):
        drawer = LoggingDrawer()
        fit = L.draw_sticker(
            drawer, 0.0, 0.0, release, L.group_tracks_by_side(release["tracks"]), bpm, layout,
            **options,
        )
        lines += [f"# {name}", *drawer.lines]
        lines.append(
            f"fit | wrapped={fit.tracks.wrapped} | truncated={fit.tracks.truncated}"
            f" | overflows={fit.tracks.overflows} | header={fit.header_truncated}"
        )
    return "\n".join(lines) + "\n"


class StickersWithDurationsUnchangedTests(SimpleTestCase):
    """The expected file was written by the layout code of a21f29b, before the
    empty duration column was given away. After a deliberate layout change,
    write ``stickers_with_durations_log()`` to it again and review the diff.
    """

    EXPECTED = Path(__file__).parent / "testdata" / "stickers_with_durations.txt"

    def test_full_output_is_the_same_as_before(self):
        self.maxDiff = None
        self.assertEqual(
            stickers_with_durations_log().splitlines(),
            self.EXPECTED.read_text(encoding="utf-8").splitlines(),
        )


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
