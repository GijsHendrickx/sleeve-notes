"""SongBPM's HTML parser, on handwritten pages.

``real_page`` copies the structure of five pages looked at in Dec 2026. No test
notices when songbpm.com changes its pages after that.
"""

import socket
from unittest import mock

import requests
from django.test import SimpleTestCase

from sleeve_notes import fetch_bpm


BASE = "https://songbpm.com"


def page(track="Hubble", artist="Actress", body="<p>124 BPM</p>", title=None):
    title = title or f"BPM and key for {track} by {artist} | SongBPM"
    return f"<html><head><title>{title}</title></head><body>{body}</body></html>"


class OfflineTestCase(SimpleTestCase):
    """Fails any test that tries to reach the network.

    Raising alone is not enough: songbpm_lookup turns a failed connection
    into a miss. Hence the cleanup check.
    """

    def setUp(self):
        patcher = mock.patch.object(
            socket, "getaddrinfo", side_effect=OSError("network access in a parser test")
        )
        self.dns = patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.dns.assert_not_called)


class CandidateUrlTests(OfflineTestCase):
    def test_simple_track_gives_one_url(self):
        self.assertEqual(
            fetch_bpm.songbpm_candidate_urls("Actress", "Hubble"), [f"{BASE}/@actress/hubble"]
        )

    def test_primary_artist_and_bare_title_come_before_the_full_names(self):
        self.assertEqual(
            fetch_bpm.songbpm_candidate_urls("DJ Shadow & Friends", "Organ Donor (Live)"),
            [f"{BASE}/@shadow/organ-donor", f"{BASE}/@dj-shadow-and-friends/organ-donor-live"],
        )

    def test_accents_and_apostrophes_are_slugged(self):
        self.assertEqual(
            fetch_bpm.songbpm_candidate_urls("Björk", "Don’t Jóga"), [f"{BASE}/@bjork/dont-joga"]
        )

    def test_nothing_to_look_up(self):
        for artist, title in [("", "Hubble"), ("Actress", ""), (None, None), ("坂本龍一", "千のナイフ")]:
            with self.subTest(artist=artist, title=title):
                self.assertEqual(fetch_bpm.songbpm_candidate_urls(artist, title), [])


class ExtractKeyTests(OfflineTestCase):
    def test_each_place_a_key_can_be(self):
        cases = {
            "<p>8A Camelot</p>": "8A",
            "<p>11b – camelot</p>": "11B",
            '{"key": "A minor"}': "8A",
            '{"key": "F♯/G♭ Major"}': "2B",
            "<dt>Key</dt><dd>F♯ minor</dd>": "11A",
            "<dt>Key</dt>\n<dd> Bb Major</dd>": "6B",
            "<dt>Key</dt><dd>C#m</dd>": "12A",
        }
        for html, expected in cases.items():
            with self.subTest(html=html):
                self.assertEqual(fetch_bpm.songbpm_extract_key(html), expected)

    def test_camelot_then_json_then_text(self):
        camelot, json_key, text = "<p>3B Camelot</p>", '{"key": "G major"}', "<dt>Key</dt><dd>A minor</dd>"
        self.assertEqual(fetch_bpm.songbpm_extract_key(text + json_key + camelot), "3B")
        self.assertEqual(fetch_bpm.songbpm_extract_key(text + json_key), "9B")

    def test_unusable_json_key_falls_through_to_the_text(self):
        html = '{"key": "tempo"}<dt>Key</dt><dd>A minor</dd>'
        self.assertEqual(fetch_bpm.songbpm_extract_key(html), "8A")

    def test_no_key(self):
        for html in ("", "<p>124 BPM</p>", "<p>13A Camelot</p>", "<dt>Key</dt><dd>Duration</dd>"):
            with self.subTest(html=html):
                self.assertIsNone(fetch_bpm.songbpm_extract_key(html))


class ValidateTests(OfflineTestCase):
    def test_reads_bpm_and_key_of_the_right_song(self):
        html = page(body="<p>124 BPM</p><dt>Key</dt><dd>A minor</dd>")
        self.assertEqual(fetch_bpm.songbpm_validate(html, "Actress", "Hubble"), (124, "8A", 100.0))

    def test_other_song_is_rejected_with_its_key(self):
        html = page("Porcelain", "Moby", "<p>98 BPM</p><p>8A Camelot</p>")
        bpm, key, score = fetch_bpm.songbpm_validate(html, "Actress", "Hubble")
        self.assertEqual((bpm, key), (None, None))
        self.assertLess(score, fetch_bpm.ARTIST_TITLE_MIN_FUZZ)

    def test_bpm_range_is_inclusive(self):
        for shown, expected in [(49, None), (50, 50), (250, 250), (251, None)]:
            with self.subTest(shown=shown):
                bpm, _, _ = fetch_bpm.songbpm_validate(page(body=f"<p>{shown} BPM</p>"), "Actress", "Hubble")
                self.assertEqual(bpm, expected)

    def test_page_without_a_bpm(self):
        for html in ("", page(body="<p>8A Camelot</p>")):
            with self.subTest(html=html):
                self.assertEqual(fetch_bpm.songbpm_validate(html, "Actress", "Hubble"), (None, None, 0.0))

    def test_page_titles_that_are_awkward_to_parse(self):
        cases = [
            ("Rock &amp; Roll", "Led Zeppelin", "Rock & Roll", "Led Zeppelin"),
            ("Don&#x27;t", "Ed Sheeran", "Don't", "Ed Sheeran"),
            ("Jóga", "Björk", "Jóga", "Björk"),
            ("Stand by Me", "Ben E. King", "Stand by Me", "Ben E. King"),
        ]
        for page_track, page_artist, title, artist in cases:
            with self.subTest(page_track=page_track):
                bpm, _, _ = fetch_bpm.songbpm_validate(page(page_track, page_artist), artist, title)
                self.assertEqual(bpm, 124)


class LookupTestCase(OfflineTestCase):
    """Answers ``_SESSION.get`` from ``self.pages``; unknown URLs are a 404."""

    def setUp(self):
        super().setUp()
        self.pages = {}
        self.requested = []
        for patcher in (
            mock.patch.object(fetch_bpm._SESSION, "get", side_effect=self._get),
            mock.patch.object(fetch_bpm.http_get_html.retry, "sleep"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _get(self, url, **_kwargs):
        self.requested.append(url)
        status, html = self.pages.get(url, (404, "not found"))
        return mock.Mock(status_code=status, text=html, headers={})

    def lookup(self, artist, title):
        return fetch_bpm.songbpm_lookup(artist, title, mock.Mock())


def real_page(track, artist, bpm, note, mode):
    """The structure songbpm.com served in Dec 2026, with invented content.

    Above the song sits an example with another song's BPM. The key is a bare
    note in a card, and only the sentence says whether it is major or minor.
    """
    return f"""<!DOCTYPE html><html><head><meta charset="UTF-8">
<title>BPM and key for {track} by {artist} | Tempo for {track} | SongBPM | songbpm.com</title>
<meta name="description" content="The song {track} by {artist} has a tempo (BPM) and key of ...">
</head><body>
<p>For example:&nbsp;<a href="/@example/song">example - song</a>
<span>(which is&nbsp;<span>96</span>
&nbsp;BPM, by the way)</span></p>
<main><h2><a href="/@x">{artist}</a></h2> <h1 class="big">{track}</h1>
<span><svg><circle r="3"></circle></svg> {bpm} <span class="small"> BPM</span></span>
<dl><div><dt> Key </dt> <dd> {note} </dd></div><div><dt> Tempo (BPM) </dt> <dd> {bpm} </dd></div></dl>
<div>{track} is a <span>calm</span> song by <a href="/@x"> {artist} </a>
with a tempo of <span>{bpm} BPM</span>.  <span><span>
It can also be used <span>half-time</span> at  <span>{bpm // 2} BPM</span> or  <span>double-time</span> at  <span>{bpm * 2} BPM</span>.
</span></span>
The track runs <span> 3 minutes </span>
long with a <span>{note}</span> key and a  <span>{mode}</span> mode.
</div></main><svg><title>X (Twitter)</title></svg></body></html>"""


class RealStructureTests(LookupTestCase):
    def _get(self, url, **kwargs):
        # A real Response, because decoding the bytes is part of what is tested.
        answer = super()._get(url, **kwargs)
        response = requests.Response()
        response.status_code = answer.status_code
        response._content = answer.text.encode("utf-8")
        response.headers["Content-Type"] = "text/html"
        response.encoding = "ISO-8859-1"
        return response

    def test_bpm_and_key(self):
        cases = [("C♯/D♭", "minor", "12A"), ("G", "minor", "6A"), ("A", "major", "11B")]
        for note, mode, camelot in cases:
            with self.subTest(note=note, mode=mode):
                self.pages[f"{BASE}/@actress/hubble"] = (200, real_page("Hubble", "Actress", 124, note, mode))
                hit = self.lookup("Actress", "Hubble")
                self.assertEqual((hit["bpm"], hit["key_camelot"]), (124, camelot))

    def test_page_without_key_data(self):
        self.pages[f"{BASE}/@actress/hubble"] = (200, real_page("Hubble", "Actress", 124, "", ""))
        hit = self.lookup("Actress", "Hubble")
        self.assertEqual((hit["bpm"], hit["key_camelot"]), (124, None))

    def test_accents_survive_the_missing_charset(self):
        self.pages[f"{BASE}/@bjork/joga"] = (200, real_page("Jóga", "Björk", 124, "G", "minor"))
        self.assertEqual(self.lookup("Björk", "Jóga")["score"], 100.0)

    def test_remix_page_after_the_original(self):
        self.pages[f"{BASE}/@actress/hubble"] = (200, real_page("Hubble", "Actress", 124, "G", "minor"))
        self.pages[f"{BASE}/@actress/hubble-deetron-remix"] = (
            200, real_page("Hubble - Deetron Remix", "Actress", 130, "A", "minor"),
        )
        hit = self.lookup("Actress", "Hubble (Deetron Remix)")
        self.assertEqual((hit["bpm"], hit["key_camelot"]), (130, "8A"))

    def test_half_and_double_time_inside_tags_need_no_heading(self):
        html = real_page("Hubble", "Actress", 124, "G", "minor").replace("h1", "h4")
        self.assertEqual(fetch_bpm.songbpm_validate(html, "Actress", "Hubble")[:2], (124, "6A"))


class LookupTests(LookupTestCase):
    def test_hit_on_the_first_url(self):
        url = f"{BASE}/@actress/hubble"
        self.pages[url] = (200, page(body="<p>124 BPM</p><p>8A Camelot</p>"))
        self.assertEqual(
            self.lookup("Actress", "Hubble"),
            {"bpm": 124, "key_camelot": "8A", "score": 100.0, "url": url},
        )

    def test_404_then_hit_on_the_second_url(self):
        first, second = f"{BASE}/@beatles/help", f"{BASE}/@the-beatles/help"
        self.pages[second] = (200, page("Help!", "The Beatles", "<p>95 BPM</p>"))
        hit = self.lookup("The Beatles", "Help!")
        self.assertEqual((hit["bpm"], hit["url"]), (95, second))
        self.assertEqual(self.requested, [first, second])

    def test_wrong_song_on_the_first_url_tries_the_second(self):
        first, second = f"{BASE}/@beatles/help", f"{BASE}/@the-beatles/help"
        self.pages[first] = (200, page("Porcelain", "Moby", "<p>98 BPM</p>"))
        self.pages[second] = (200, page("Help!", "The Beatles", "<p>95 BPM</p>"))
        self.assertEqual(self.lookup("The Beatles", "Help!")["bpm"], 95)

    def test_404_everywhere_is_a_miss(self):
        self.assertIsNone(self.lookup("The Beatles", "Help!"))
        self.assertEqual(len(self.requested), 2)

    def test_nothing_to_look_up_makes_no_request(self):
        self.assertIsNone(self.lookup("", "Hubble"))
        self.assertEqual(self.requested, [])


class NetworkGuardTests(OfflineTestCase):
    def test_notices_a_request_that_the_lookup_swallows(self):
        self.assertIsNone(fetch_bpm.songbpm_lookup("Actress", "Hubble", mock.Mock()))
        self.dns.assert_called()
        self.dns.reset_mock()


class WrongValueTests(LookupTestCase):
    """Pages that once gave a wrong BPM or key. Nothing beats a guess."""

    def test_bpm_of_another_song_higher_on_the_page(self):
        html = page(body="<aside>Porcelain by Moby 98 BPM</aside><h1>Hubble</h1><p>124 BPM</p>")
        bpm, _, _ = fetch_bpm.songbpm_validate(html, "Actress", "Hubble")
        self.assertNotEqual(bpm, 98)

    def test_decimal_bpm(self):
        bpm, _, _ = fetch_bpm.songbpm_validate(page(body="<p>123.98 BPM</p>"), "Actress", "Hubble")
        self.assertNotEqual(bpm, 98)

    def test_unrecognised_page_title(self):
        html = page(title="Porcelain by Moby - tempo and key", body="<p>98 BPM</p>")
        bpm, _, _ = fetch_bpm.songbpm_validate(html, "Actress", "Hubble")
        self.assertIsNone(bpm)

    def test_remix_with_its_own_page(self):
        self.pages[f"{BASE}/@actress/hubble"] = (200, page())
        self.pages[f"{BASE}/@actress/hubble-deetron-remix"] = (
            200, page("Hubble (Deetron Remix)", body="<p>130 BPM</p>"),
        )
        self.assertEqual(self.lookup("Actress", "Hubble (Deetron Remix)")["bpm"], 130)

    def test_key_of_another_song_higher_on_the_page(self):
        html = "<aside>Porcelain 3B Camelot</aside><h1>Hubble</h1><p>8A Camelot</p>"
        self.assertNotEqual(fetch_bpm.songbpm_extract_key(html), "3B")

    def test_json_key_that_is_not_a_musical_key(self):
        html = '<script>{"key": "e"}</script><dt>Key</dt><dd>A minor</dd>'
        self.assertNotEqual(fetch_bpm.songbpm_extract_key(html), "12B")


class MissedValueTests(LookupTestCase):
    """Values that once got lost although the page had them."""

    def test_accents_written_as_html_entities(self):
        html = page("J&oacute;ga", "Bj&ouml;rk")
        bpm, _, _ = fetch_bpm.songbpm_validate(html, "Björk", "Jóga")
        self.assertEqual(bpm, 124)

    def test_slash_key_in_the_page_text(self):
        self.assertEqual(fetch_bpm.songbpm_extract_key("<dt>Key</dt><dd>F♯/G♭ minor</dd>"), "11A")

    def test_rate_limit_is_not_a_miss(self):
        self.pages[f"{BASE}/@actress/hubble"] = (429, "")
        with self.assertRaises(Exception):
            self.lookup("Actress", "Hubble")


class AttributionTests(OfflineTestCase):
    """Which of several values on a page belongs to the requested song."""

    RELATED = "<ul><li>Porcelain 98 BPM 3B Camelot</li></ul>"

    def validate(self, html, title="Hubble"):
        return fetch_bpm.songbpm_validate(html, "Actress", title)[:2]

    def test_first_value_below_the_songs_heading(self):
        html = page(body=f"<h1>Hubble</h1><p>124 BPM</p><p>8A Camelot</p>{self.RELATED}")
        self.assertEqual(self.validate(html), (124, "8A"))

    def test_heading_is_found_when_a_name_contains_by(self):
        for track, artist in [("Go", "Death by Stereo"), ("Stand by Me", "Ben E. King")]:
            with self.subTest(track=track):
                html = page(track, artist, f"<h1>{track}</h1><p>124 BPM</p>{self.RELATED}")
                self.assertEqual(fetch_bpm.songbpm_validate(html, artist, track)[0], 124)

    def test_value_in_the_meta_description(self):
        html = page().replace("</head>", '<meta name="description" content="124 BPM"></head>')
        html = html.replace("</body>", f"{self.RELATED}</body>")
        self.assertEqual(self.validate(html)[0], 124)

    def test_heading_of_another_song_does_not_count(self):
        html = page(body="<h1>Porcelain</h1><p>98 BPM</p><p>124 BPM</p>")
        self.assertEqual(self.validate(html), (None, None))

    def test_no_heading_and_different_values(self):
        self.assertEqual(self.validate(page(body=f"<p>124 BPM</p>{self.RELATED}")), (None, None))

    def test_repeated_value_needs_no_heading(self):
        self.assertEqual(self.validate(page(body="<p>124 BPM</p><p>123.98 BPM</p>"))[0], 124)

    def test_half_and_double_time_are_not_other_songs(self):
        body = "<p>A tempo of 124 BPM, half-time at 62 BPM or double-time at 248 BPM.</p>"
        self.assertEqual(self.validate(page(body=body))[0], 124)

    def test_different_json_keys_give_no_key(self):
        html = '{"key": "G major"}{"key": "A minor"}<dt>Key</dt><dd>A minor</dd>'
        self.assertIsNone(fetch_bpm.songbpm_extract_key(html))

    def test_page_title_with_attributes_or_without_a_suffix(self):
        for html in (page().replace("<title>", '<title data-x="1">'), page().replace(" | SongBPM", "")):
            with self.subTest(html=html):
                self.assertEqual(self.validate(html)[0], 124)
                self.assertIsNone(fetch_bpm.songbpm_validate(html, "Moby", "Porcelain")[0])


class VersionTests(LookupTestCase):
    def test_remix_without_its_own_page_is_a_miss(self):
        self.pages[f"{BASE}/@actress/hubble"] = (200, page())
        self.assertIsNone(self.lookup("Actress", "Hubble (Deetron Remix)"))
        self.assertEqual(len(self.requested), 2)

    def test_original_does_not_take_a_remix_page(self):
        self.pages[f"{BASE}/@actress/hubble"] = (200, page("Hubble - Deetron Remix"))
        self.assertIsNone(self.lookup("Actress", "Hubble"))

    def test_same_tempo_versions_use_the_first_page(self):
        self.pages[f"{BASE}/@actress/hubble"] = (200, page())
        self.assertEqual(self.lookup("Actress", "Hubble (Original Mix)")["bpm"], 124)
        self.assertEqual(len(self.requested), 1)


class UnavailableTests(LookupTestCase):
    """A run that gets no answer leaves the track open for the next one."""

    def cascade(self, title, prev, rl):
        others = {s: (lambda *_: None) for s in fetch_bpm.METADATA_SOURCES if s != "songbpm"}
        with mock.patch.dict(fetch_bpm._LOOKUP_FNS, others), \
             mock.patch.object(fetch_bpm, "_audio_analysis_lookup", return_value=None), \
             mock.patch.object(fetch_bpm.time, "sleep"):
            return fetch_bpm.cascade_all("Actress", title, prev, rl)

    def test_rate_limit_skips_the_rest_of_the_run_and_the_next_run_retries(self):
        url = f"{BASE}/@actress/hubble"
        self.pages[url] = (429, "")
        rl = fetch_bpm.RateLimiter()
        first = self.cascade("Hubble", None, rl)
        self.assertEqual(first["sources_unavailable"], ["songbpm"])
        self.assertFalse(fetch_bpm.cache_entry_complete(first))

        asked = len(self.requested)
        second = self.cascade("Ascending", None, rl)
        self.assertEqual(second["sources_unavailable"], ["songbpm"])
        self.assertEqual(len(self.requested), asked)

        self.pages[url] = (200, page())
        retried = self.cascade("Hubble", first, fetch_bpm.RateLimiter())
        self.assertEqual(retried["sources"]["songbpm"]["bpm"], 124)
        self.assertIn("songbpm", retried["sources_tried"])

    def test_server_error_only_skips_that_track(self):
        self.pages[f"{BASE}/@actress/hubble"] = (500, "")
        self.pages[f"{BASE}/@actress/ascending"] = (200, page("Ascending"))
        rl = fetch_bpm.RateLimiter()
        self.assertEqual(self.cascade("Hubble", None, rl)["sources_unavailable"], ["songbpm"])
        self.assertEqual(self.cascade("Ascending", None, rl)["sources"]["songbpm"]["bpm"], 124)

    def test_long_retry_after_does_not_hold_the_worker(self):
        response = mock.Mock(status_code=429, headers={"Retry-After": "3600"})
        with mock.patch.object(fetch_bpm._SESSION, "get", return_value=response), \
             mock.patch.object(fetch_bpm.time, "sleep") as sleep, \
             self.assertRaises(fetch_bpm.SourceUnavailable):
            self.lookup("Actress", "Hubble")
        self.assertLessEqual(max(c.args[0] for c in sleep.call_args_list), fetch_bpm.MAX_RETRY_AFTER_S)
