"""Tests for capture date/place parsing and conversion."""

import piexif
import pytest

from negpy.features.metadata.exif_read import gps_decimal
from negpy.features.metadata.capture import (
    CAPTURE_DATE_ERROR,
    CAPTURE_SPAN_ERROR,
    PRECISIONS,
    capture_date_from_entry,
    capture_date_problem,
    capture_date_text,
    capture_entry_problem,
    deg2tile,
    exif_gps_rationals,
    format_coords,
    parse_capture_date,
    parse_coords,
    place_summary,
    set_month_names,
    tile2deg,
    xmp_gps,
)


class TestParseCaptureDate:
    @pytest.mark.parametrize(
        "text, normalized, precision",
        [
            ("1998", "1998", "year"),
            ("1998-07", "1998-07", "month"),
            ("1998-7", "1998-07", "month"),
            ("1998/07/14", "1998-07-14", "day"),
            ("1998-07-14 16:30", "1998-07-14 16:30", "minute"),
            ("1998-07-14T16:30:05", "1998-07-14 16:30:05", "second"),
            ("  2024-02-29  ", "2024-02-29", "day"),
        ],
    )
    def test_accepts_partial_forms(self, text: str, normalized: str, precision: str) -> None:
        parsed = parse_capture_date(text)
        assert parsed is not None
        assert (parsed.text, parsed.precision) == (normalized, precision)

    @pytest.mark.parametrize(
        "text",
        ["", "   ", "98", "1998-13", "1998-02-30", "2026-02-29", "1998-07-14 25:00", "yesterday", "1700", "3200"],
    )
    def test_rejects_impossible_instants(self, text: str) -> None:
        assert parse_capture_date(text) is None

    def test_offset_needs_a_time(self) -> None:
        assert parse_capture_date("1998-07-14 16:30+02:00").tz_offset == "+02:00"
        assert parse_capture_date("1998-07-14T16:30Z").tz_offset == "+00:00"
        assert parse_capture_date("1998-07-14").tz_offset == ""

    def test_exif_pads_the_unknown_parts(self) -> None:
        assert parse_capture_date("1998").exif_text() == "1998:01:01 00:00:00"
        assert parse_capture_date("1998-07").exif_text() == "1998:07:01 00:00:00"
        assert parse_capture_date("1998-07-14 16:30").exif_text() == "1998:07:14 16:30:00"

    def test_xmp_keeps_the_truncation(self) -> None:
        assert parse_capture_date("1998-07").xmp_text() == "1998-07"
        assert parse_capture_date("1998-07-14 16:30+02:00").xmp_text() == "1998-07-14 16:30+02:00"

    def test_compact_and_year_for_filenames(self) -> None:
        parsed = parse_capture_date("1998-07")
        assert (parsed.compact(), parsed.year) == ("19980701", 1998)


class TestParseCoords:
    @pytest.mark.parametrize(
        "text",
        [
            "35.6762, 139.6503",
            "35.6762 139.6503",
            "https://www.openstreetmap.org/#map=13/35.6762/139.6503",
            "https://www.openstreetmap.org/?mlat=35.6762&mlon=139.6503#map=16/35.6762/139.6503",
            "https://www.google.com/maps/@35.6762,139.6503,15z",
            "https://maps.google.com/?q=35.6762,139.6503",
        ],
    )
    def test_accepts_pairs_and_map_links(self, text: str) -> None:
        lat, lon = parse_coords(text)
        assert lat == pytest.approx(35.6762)
        assert lon == pytest.approx(139.6503)

    @pytest.mark.parametrize("text", ["", "Tokyo", "91.0, 139.0", "35.0, 200.0", "35.0"])
    def test_rejects_non_positions(self, text: str) -> None:
        assert parse_coords(text) is None

    def test_negative_pair(self) -> None:
        assert parse_coords("-33.8688, -151.2093") == (-33.8688, -151.2093)


class TestPlaceSummary:
    def test_names_win_over_coordinates(self) -> None:
        assert place_summary("Tokyo", "", "Japan", 35.0, 139.0) == "Tokyo, Japan"

    def test_coordinates_when_no_names(self) -> None:
        assert place_summary("", "", "", 35.0, 139.0) == format_coords(35.0, 139.0)

    def test_empty_when_nothing_is_set(self) -> None:
        assert place_summary("", "", "", None, None) == ""


class TestGps:
    def test_exif_rationals_and_hemispheres(self) -> None:
        gps = exif_gps_rationals(-33.8688, 151.2093)
        assert gps[piexif.GPSIFD.GPSLatitudeRef] == b"S"
        assert gps[piexif.GPSIFD.GPSLongitudeRef] == b"E"
        assert gps[piexif.GPSIFD.GPSMapDatum] == b"WGS-84"
        degrees, minutes, seconds = gps[piexif.GPSIFD.GPSLatitude]
        decimal = degrees[0] + minutes[0] / 60.0 + (seconds[0] / seconds[1]) / 3600.0
        assert decimal == pytest.approx(33.8688, abs=1e-4)

    def test_xmp_form(self) -> None:
        lat, lon = xmp_gps(35.6762, -139.6503)
        assert lat.startswith("35,40.57") and lat.endswith("N")
        assert lon.startswith("139,39.01") and lon.endswith("W")

    def test_seconds_do_not_round_up_to_sixty(self) -> None:
        # 45 degrees plus exactly one arc-minute. Float error puts the fractional
        # minute so close to 1.0 that the raw seconds computation rounds to 60.00,
        # an invalid GPS rational that should instead have carried into minutes.
        gps = exif_gps_rationals(45.016666666666666, 0.0)
        degrees, minutes, seconds = gps[piexif.GPSIFD.GPSLatitude]
        assert seconds[0] / seconds[1] < 60.0
        assert minutes[0] < 60
        assert (degrees[0], minutes[0], seconds[0]) == (45, 1, 0)

    def test_xmp_minutes_do_not_round_up_to_sixty(self) -> None:
        # 52 degrees minus a hair. The fractional-minute computation lands so close
        # to 60 that formatting to four decimal places rounds it up to "60.0000", an
        # invalid XMP GPSLatitude/GPSLongitude minute that should instead carry into
        # degrees, the same shape as the EXIF seconds carry above.
        lat, lon = xmp_gps(51.9999995, -51.9999995)
        assert lat == "52,0.0000N"
        assert lon == "52,0.0000W"


class TestTileMath:
    @pytest.mark.parametrize("zoom", [2, 8, 18])
    @pytest.mark.parametrize("lat, lon", [(0.0, 0.0), (35.6762, 139.6503), (-33.8688, 151.2093)])
    def test_round_trip(self, lat: float, lon: float, zoom: int) -> None:
        back_lat, back_lon = tile2deg(*deg2tile(lat, lon, zoom), zoom)
        assert back_lat == pytest.approx(lat, abs=1e-6)
        assert back_lon == pytest.approx(lon, abs=1e-6)

    def test_zoom_zero_centre_is_the_tile_middle(self) -> None:
        assert deg2tile(0.0, 0.0, 1) == (1.0, 1.0)

    def test_latitude_clamps_at_the_mercator_limit(self) -> None:
        _x, y = deg2tile(89.9, 0.0, 4)
        assert 0.0 <= y <= 16.0


class TestGpsDecimal:
    @pytest.mark.parametrize(
        "dms, ref, expected",
        [
            (((51, 1), (30, 1), (0, 100)), b"N", 51.5),
            (((0, 1), (7, 1), (3900, 100)), b"W", -0.1275),
            (((33, 1), (52, 1), (768, 100)), b"S", -33.8688),
        ],
    )
    def test_hemisphere_signs_the_value(self, dms, ref, expected: float) -> None:
        assert gps_decimal(dms, ref) == pytest.approx(expected, abs=1e-6)

    @pytest.mark.parametrize("dms", [None, (), ((1, 1), (2, 1)), ((1, 0), (2, 1), (3, 1)), "50"])
    def test_malformed_triplets_are_none(self, dms) -> None:
        assert gps_decimal(dms, b"N") is None

    def test_round_trips_the_exif_writer(self) -> None:
        rationals = exif_gps_rationals(35.6762, -139.6503)
        lat = gps_decimal(rationals[piexif.GPSIFD.GPSLatitude], rationals[piexif.GPSIFD.GPSLatitudeRef])
        lon = gps_decimal(rationals[piexif.GPSIFD.GPSLongitude], rationals[piexif.GPSIFD.GPSLongitudeRef])
        assert (lat, lon) == pytest.approx((35.6762, -139.6503), abs=1e-4)


APPROX = [  # typed, stored, start
    ("circa 1998", "1998~", "1998"),
    ("c. 1998", "1998~", "1998"),
    ("ca 1998", "1998~", "1998"),
    ("approximately 1998", "1998~", "1998"),
    ("CIRCA  1998", "1998~", "1998"),
    ("circa June 1998", "1998-06~", "1998-06"),
    ("Spring 1998", "1998-21", "1998-03"),
    ("Summer 1998", "1998-22", "1998-06"),
    ("summer 1998", "1998-22", "1998-06"),
    ("Fall 1998", "1998-23", "1998-09"),
    ("Autumn 1998", "1998-23", "1998-09"),
    ("Winter 1998", "1998-24", "1998-12"),
    ("1998 - 1999", "1998/1999", "1998"),
    ("1998 \u2013 1999", "1998/1999", "1998"),
    ("1998\u20131999", "1998/1999", "1998"),
    ("1998-1999", "1998/1999", "1998"),
    ("Jun - Aug 1998", "1998-06/1998-08", "1998-06"),
    ("Jun \u2013 Aug 1998", "1998-06/1998-08", "1998-06"),
    ("Jun-Aug 1998", "1998-06/1998-08", "1998-06"),
    ("June 1998 - August 1998", "1998-06/1998-08", "1998-06"),
    ("Summer \u2013 Fall 1998", "1998-22/1998-23", "1998-06"),
    ("Fall 1998 - Spring 1999", "1998-23/1999-21", "1998-09"),
    ("Winter 1998 \u2013 Spring 1999", "1998-24/1999-21", "1998-12"),
    ("Nov 1998 - Feb 1999", "1998-11/1999-02", "1998-11"),
    ("Dec - Feb 1999", "1998-12/1999-02", "1998-12"),
    ("Dec \u2013 Feb 1999", "1998-12/1999-02", "1998-12"),
    ("Nov - Jan 1999", "1998-11/1999-01", "1998-11"),
    ("Winter \u2013 Spring 1999", "1998-24/1999-21", "1998-12"),
    ("Fall - Winter 1998", "1998-23/1998-24", "1998-09"),
    ("1990s", "199X", "1990"),
    ("circa 1990s", "199X~", "1990"),
    ("1998~", "1998~", "1998"),
    ("1998-22", "1998-22", "1998-06"),
    ("1998/1999", "1998/1999", "1998"),
    ("c. June 1998", "1998-06~", "1998-06"),
    ("ca. Jun 14, 1998", "1998-06-14~", "1998-06-14"),
    ("1998 ca.", "1998~", "1998"),
    ("ca. Jun - Aug 1998", "1998-06~/1998-08~", "1998-06"),
    ("1990's", "199X", "1990"),
    ("circa 1990\u2019s", "199X~", "1990"),
    ("Jun 14 - Aug 20 1998", "1998-06-14/1998-08-20", "1998-06-14"),
    ("Jun 14, 1998 - Jun 20, 1998", "1998-06-14/1998-06-20", "1998-06-14"),
    ("Summer-1998", "1998-22", "1998-06"),
    ("1998 - 1999, approx.", "1998~/1999~", "1998"),
    ("Jun 1998 - Aug 1998, circa", "1998-06~/1998-08~", "1998-06"),
    ("1998 - 1999, Summer", "1998/1999-22", "1998"),
    ("1998 - circa 1999", "1998~/1999~", "1998"),
    ("circa-1998", "1998~", "1998"),
    ("c-1998", "1998~", "1998"),
    ("199X", "199X", "1990"),
    ("1998-06-14/1998-06-20", "1998-06-14/1998-06-20", "1998-06-14"),
]

FIRST_DAY = [  # stored, exif_text, created_text, compact, year, sort_text
    ("1998~", "1998:01:01 00:00:00", "1998-01-01", "19980101", 1998, "1998"),
    ("1998-22", "1998:06:01 00:00:00", "1998-06-01", "19980601", 1998, "1998-06"),
    ("1998-24/1999-21", "1998:12:01 00:00:00", "1998-12-01", "19981201", 1998, "1998-12"),
    ("1998-06/1998-08", "1998:06:01 00:00:00", "1998-06-01", "19980601", 1998, "1998-06"),
    ("199X", "1990:01:01 00:00:00", "1990-01-01", "19900101", 1990, "1990"),
    ("1998-06-14/1998-06-20", "1998:06:14 00:00:00", "1998-06-14", "19980614", 1998, "1998-06-14"),
]

UNREADABLE = [
    "Sumer 1998",
    "early 1990s",
    "Juni 1998",
    "Xmas 1998",
    "summer 98",
    "98",
    "1998 - 99",
    "Summer",
    "hello",
    "1998?",
    "1800s",
    "before 1998",
    "6/14/1998",
    "1998-07-14 25:00",
    "1700~",
    "3200/3201",
    "Summer 1998 - Fall",
    "Jul 1998 16:30",
    "Summer 1998 16:30",
    "Jul 14, 1998 25:00",
    "c. Summer 1998",
    "05.06.1998",
    "05-06-1998",
    "5 6 1998",
    "6-14-1998",
    "05.06.1998 10:00",
    "1998.06",
    "circa 1900s",
    "ca. 1900s",
    "about 1800s",
    "circa 2000s",
    "1999-02-29~",
    "1900-02-29~",
    "1998-02-29/1998-12",
    "- 1998",
    "1998 -",
    "Summer 1998 -",
    "Jun 14/1998",
    "Jun-1998, Summer",
    "June Summer 1998",
    "Summer June 1998",
    "c. 1998 - Summer 1999",
    "Jun 14 98",
    "circa Jun 31, 1998",
    "Jun 31, 1998",
    "Feb 30, 1998",
    "1998 ~",
    "? 1998",
    "1998 (?)",
    "≈ 1998",
    "1990, 1990s",
    "Jun 1990, 1990s",
    "Jun 14 1998 15",
    "June 1998 2",
    "June 14 1998 16",
]

REVERSED = ["June - 1998", "1999 - 1998", "Aug 1998 - Jun 1998", "Jun - Jun 1998", "1998 - 1998", "1999/1998", "1998-23/1998-22"]


class TestApproximateDates:
    @pytest.mark.parametrize("typed, stored, start", APPROX)
    def test_typed_forms_store_edtf(self, typed, stored, start):
        parsed = parse_capture_date(typed)
        assert parsed is not None
        assert parsed.text == stored
        assert parsed.start == start
        assert parsed.precision == "approximate"
        assert parsed.tz_offset == ""
        assert parsed.xmp_text() == stored
        again = parse_capture_date(stored)
        assert again is not None and again.text == stored

    @pytest.mark.parametrize(
        "typed, text, precision",
        [
            ("June 1998", "1998-06", "month"),
            ("14 June 1998", "1998-06-14", "day"),
            ("Jun 14, 1998", "1998-06-14", "day"),
            ("Jul 1998", "1998-07", "month"),
            ("Jun-1998", "1998-06", "month"),
            ("June-1998", "1998-06", "month"),
            ("Dec-1998", "1998-12", "month"),
            ("Jul 4, 1998 16:30", "1998-07-04 16:30", "minute"),
            ("Jul 14, 1998 16:30:05", "1998-07-14 16:30:05", "second"),
        ],
    )
    def test_library_reads_exact_text(self, typed, text, precision):
        parsed = parse_capture_date(typed)
        assert parsed is not None
        assert (parsed.text, parsed.precision, parsed.start) == (text, precision, "")

    def test_library_reads_an_offset(self):
        parsed = parse_capture_date("Jul 14, 1998 16:30+02:00")
        assert parsed is not None
        assert (parsed.text, parsed.tz_offset) == ("1998-07-14 16:30", "+02:00")

    @pytest.mark.parametrize("stored, exif, created, compact, year, sort", FIRST_DAY)
    def test_first_day_of_each_form(self, stored, exif, created, compact, year, sort):
        parsed = parse_capture_date(stored)
        assert parsed is not None
        assert parsed.exif_text() == exif
        assert parsed.created_text() == created
        assert parsed.compact() == compact
        assert parsed.year == year
        assert parsed.sort_text() == sort

    @pytest.mark.parametrize(
        "text",
        ["1998", "1998-07", "1998-07-14", "1998-07-14 16:30", "1998-07-14 16:30:05", "1998-07-14 16:30+02:00"],
    )
    def test_exact_forms_are_unchanged(self, text):
        parsed = parse_capture_date(text)
        assert parsed is not None
        assert f"{parsed.text}{parsed.tz_offset}" == text
        assert parsed.start == ""
        assert parsed.created_text() == parsed.xmp_text()
        assert parsed.sort_text() == parsed.text
        assert parsed.precision in PRECISIONS[:5]

    @pytest.mark.parametrize("text", UNREADABLE)
    def test_unreadable_text_names_the_problem(self, text):
        assert parse_capture_date(text) is None
        assert capture_date_problem(text) == CAPTURE_DATE_ERROR

    @pytest.mark.parametrize("text", REVERSED)
    def test_a_span_must_end_after_it_starts(self, text):
        assert parse_capture_date(text) is None
        assert capture_date_problem(text) == CAPTURE_SPAN_ERROR

    @pytest.mark.parametrize("text", ["", "   "])
    def test_blank_has_no_problem(self, text):
        assert capture_date_problem(text) == ""


SHOWN = [  # stored, display() with the default English names
    ("1998", "1998"), ("1998-07", "Jul 1998"), ("1998-07-04", "Jul 4, 1998"), ("1998-07-14 16:30", "Jul 14, 1998 16:30"),
    ("1998-07-14 16:30:05", "Jul 14, 1998 16:30:05"), ("1998-07-14 16:30+02:00", "Jul 14, 1998 16:30+02:00"),
    ("1998-12/1999-02", "Dec 1998 – Feb 1999"),
    ("1998~", "circa 1998"), ("1998-06~", "circa Jun 1998"), ("1998-06-14~", "circa Jun 14, 1998"),
    ("1998-21", "Spring 1998"), ("1998-22", "Summer 1998"), ("1998-23", "Fall 1998"), ("1998-24", "Winter 1998"),
    ("1998/1999", "1998 – 1999"), ("1998-06/1998-08", "Jun – Aug 1998"), ("1998-11/1999-02", "Nov 1998 – Feb 1999"),
    ("1998-22/1998-23", "Summer – Fall 1998"), ("1998-23/1999-21", "Fall 1998 – Spring 1999"),
    ("1998-24/1999-24", "Winter 1998 – Winter 1999"), ("1998-06/1999", "Jun 1998 – 1999"),
    ("199X", "1990s"), ("199X~", "circa 1990s"), ("1998~/1999", "circa 1998 – 1999"),
    ("1998-06-14/1998-06-20", "Jun 14, 1998 – Jun 20, 1998"),
    ("190X", "1900 – 1909"), ("200X~", "circa 2000 – 2009"),
]  # fmt: skip
_NO_PARSE_BACK = {"1998~/1999", "190X", "200X~"}  # a 00 decade shows as a span of years, which parses to 1900/1909
_ITALIAN = "gen feb mar apr mag giu lug ago set ott nov dic".split()


@pytest.fixture
def italian_months():
    set_month_names(lambda m: _ITALIAN[m - 1])
    yield
    set_month_names(None)


class TestCaptureDateDisplay:
    @pytest.mark.parametrize("stored, shown", SHOWN)
    def test_each_form_reads_as_a_person_writes_it(self, stored, shown):
        parsed = parse_capture_date(stored)
        assert parsed is not None
        assert parsed.display() == shown
        assert capture_date_text(stored) == shown

    @pytest.mark.parametrize("stored, shown", [row for row in SHOWN if row[0] not in _NO_PARSE_BACK])
    def test_shown_text_parses_back(self, stored, shown):
        parsed = parse_capture_date(shown)
        assert parsed is not None
        assert parsed.xmp_text() == stored

    def test_a_decade_ending_in_00_is_not_shown_as_a_century(self):
        assert capture_date_text("190X") == "1900 – 1909"
        assert capture_date_text("199X") == "1990s"

    def test_every_shown_season_name_is_a_word_the_parser_reads(self):
        from negpy.features.metadata.capture import _MONTH_OR_SEASON_WORDS, _SEASON_NAMES

        assert {name.casefold() for name in _SEASON_NAMES} <= _MONTH_OR_SEASON_WORDS
        assert "autumn" in _MONTH_OR_SEASON_WORDS

    def test_a_legacy_exact_date_keeps_its_bytes(self):
        assert capture_date_from_entry("Jul 4, 1998", "1998-7-4") == "1998-7-4"
        assert capture_entry_problem("Jul 4, 1998", "1998-7-4") == ""

    def test_date_only_drops_the_time(self):
        assert capture_date_text("1998-07-14 16:30", date_only=True) == "Jul 14, 1998"
        assert capture_date_text("1998-22", date_only=True) == "Summer 1998"

    def test_unparseable_stored_text_is_shown_as_it_is(self):
        assert capture_date_text(" hello ") == "hello"
        assert capture_date_text(" hello world ", date_only=True) == "hello worl"

    def test_month_names_come_from_the_provider(self, italian_months):
        assert capture_date_text("1998-06/1998-08") == "giu – ago 1998"
        assert capture_date_text("1998-07-14") == "lug 14, 1998"

    def test_the_provider_leaves_typed_words_english(self, italian_months):
        parsed = parse_capture_date("Jun - Aug 1998")
        assert parsed is not None and parsed.xmp_text() == "1998-06/1998-08"
        assert parse_capture_date("giu 1998") is None

    def test_entry_rules(self):
        assert capture_date_from_entry("", "1998") == ""
        assert capture_date_from_entry("1998/7/4 16:30", "") == "1998-07-04 16:30"
        assert capture_date_from_entry("Summer 1998", "1998") == "1998-22"
        assert capture_date_from_entry("Sumer 1998", "1998-07") == "1998-07"
        assert capture_date_from_entry("1999 - 1998", "1998-07") == "1998-07"

    @pytest.mark.parametrize("stored, shown", SHOWN)
    def test_shown_text_saves_the_stored_bytes(self, stored, shown):
        assert capture_date_from_entry(shown, stored) == stored
        assert capture_entry_problem(shown, stored) == ""

    def test_shown_text_in_another_language_saves_the_stored_bytes(self, italian_months):
        assert capture_date_from_entry("giu – ago 1998", "1998-06/1998-08") == "1998-06/1998-08"
        assert capture_entry_problem("giu – ago 1998", "1998-06/1998-08") == ""
        assert parse_capture_date("giu – ago 1998") is None

    def test_entry_problem(self):
        assert capture_entry_problem("", "1998") == ""
        assert capture_entry_problem("Sumer 1998", "") == CAPTURE_DATE_ERROR
        assert capture_entry_problem("1999 - 1998", "") == CAPTURE_SPAN_ERROR


@pytest.mark.parametrize(
    "text",
    [
        "1998-06-14 10:00/1999",
        "1998-06-14T10:00/1999",
        "1998-06-14 10:00/1230",
        "1998-06-14 10:00/0100",
        "1998-07-14 16:30+25:99",
        "1998-07-14 16:30+15:00",
        "1998-07-14 16:30+02:60",
        "1998-07-14 16:30-13:00",
    ],
)
def test_a_slash_after_the_time_or_an_impossible_offset_is_unreadable(text):
    assert parse_capture_date(text) is None


@pytest.mark.parametrize(
    "text, stored",
    [
        ("1998/07/04 16:30", "1998-07-04 16:30"),
        ("1998/07/04", "1998-07-04"),
        ("1998-07-14 16:30+14:00", "1998-07-14 16:30+14:00"),
        ("1998-07-14 16:30-12:00", "1998-07-14 16:30-12:00"),
        ("1998-07-14 16:30+05:45", "1998-07-14 16:30+05:45"),
        ("1998-07-14 16:30Z", "1998-07-14 16:30+00:00"),
    ],
)
def test_a_date_slash_and_a_possible_offset_still_read(text, stored):
    parsed = parse_capture_date(text)
    assert parsed is not None
    assert parsed.xmp_text() == stored


@pytest.mark.parametrize(
    "stored, expected",
    [
        ("1998/1999", "1998 1999"),
        ("1998-24/1999-21", "1998-12 1999-03"),
        ("1998~/1999~", "1998 1999"),
        ("1998-22", "1998-06"),
    ],
)
def test_search_text_holds_the_first_point_of_each_side(stored, expected):
    parsed = parse_capture_date(stored)
    assert parsed is not None
    assert parsed.search_text() == expected


def test_search_text_reads_the_points_the_parse_kept(monkeypatch):
    import edtf

    parsed = parse_capture_date("1998/1999")
    assert parsed is not None
    calls = []
    real = edtf.parse_edtf
    monkeypatch.setattr(edtf, "parse_edtf", lambda *a, **k: calls.append(a) or real(*a, **k))
    for _ in range(1000):
        assert parsed.search_text() == "1998 1999"
    assert parsed.start == "1998"
    assert calls == []


@pytest.mark.parametrize("text", ["1998 - 1998", "Jun - Jun 1998", "1999 - 1998"])
def test_a_span_that_does_not_end_later_says_it_must_end_after_it_starts(text):
    assert capture_date_problem(text) == "This span must end after it starts. Type the earlier date first."


@pytest.mark.parametrize(
    "text, stored",
    [
        ("Jun 14 1998", "1998-06-14"),
        ("14 Jun 1998", "1998-06-14"),
        ("1998 Jun 2", "1998-06-02"),
        ("Jun 14, 1998 16:30", "1998-06-14 16:30"),
        ("Jun 4 1998", "1998-06-04"),
        ("Jun 14 - Jul 20 1998", "1998-06-14/1998-07-20"),
    ],
)
def test_a_day_beside_a_month_word_reads(text, stored):
    parsed = parse_capture_date(text)
    assert parsed is not None
    assert parsed.xmp_text() == stored
