"""Capture time and place, and development time: parse, validate, and convert for EXIF/XMP."""

from __future__ import annotations

from negpy.kernel.system.i18n import mark, tr
import math
import re
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from typing import Callable, Optional

import piexif

PRECISIONS = ("year", "month", "day", "minute", "second", "approximate")

CAPTURE_DATE_HINT = mark("1998-07-14, Summer 1998, circa 1998 or 1998 - 1999")
CAPTURE_DATE_ERROR = mark("NegPy cannot read this date. Type it like 1998-07-14, Jul 1998, Summer 1998, circa 1998 or 1998 - 1999.")
CAPTURE_SPAN_ERROR = mark("This span must end after it starts. Type the earlier date first.")

_OFFSET = r"Z|[+-]\d{2}:?\d{2}"
_DATE_RE = re.compile(
    r"^(?P<y>\d{4})"
    r"(?:-(?P<mo>\d{1,2})"
    r"(?:-(?P<d>\d{1,2})"
    r"(?:[ T](?P<h>\d{1,2}):(?P<mi>\d{2})"
    r"(?::(?P<s>\d{2}))?"
    rf"\s*(?P<tz>{_OFFSET})?)?)?)?$"
)

_MIN_YEAR = 1800
_MAX_YEAR = 2999

_POINT = r"\d{4}(?:-(?:0[1-9]|1[0-2])(?:-[0-3]\d)?)?"  # year, month or day
_SEASON = r"(\d{4})-2([1-4])"  # 21 spring, 22 summer, 23 fall, 24 winter
_DECADE = r"(\d{3})X"
_SIDE = rf"(?:{_SEASON}|{_POINT}~?)"
_APPROX_RE = re.compile(rf"^(?:{_DECADE}~?|{_SEASON}|{_POINT}~|{_SIDE}/{_SIDE})$")

_MONTH_NAMES = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip
_SEASON_NAMES = (mark("Spring"), mark("Summer"), mark("Fall"), mark("Winter"))  # codes 21 to 24
_SPAN_JOINER = " \u2013 "
_MONTH_WORDS = frozenset({name.casefold() for name in _MONTH_NAMES} | {name[:3].casefold() for name in _MONTH_NAMES} | {"sept"})
_MONTH_OR_SEASON_WORDS = _MONTH_WORDS | {name.casefold() for name in _SEASON_NAMES} | {"autumn"}
_WORDS = _MONTH_OR_SEASON_WORDS | {"circa", "s"}
_CIRCA_WORDS = ("circa", "c", "ca", "about", "around", "approx", "approximately")
_WORD_YEAR_RE = re.compile(rf"(?<![\w-])({'|'.join(sorted(_MONTH_OR_SEASON_WORDS | set(_CIRCA_WORDS)))})-(\d{{4}})(?![\w-])", re.IGNORECASE)
_CIRCA_RE = re.compile(rf"\b(?:{'|'.join(_CIRCA_WORDS)})\b\.?", re.IGNORECASE)
_APOSTROPHE_DECADE_RE = re.compile(r"(\d{4})['\u2019]s")
_YEAR4_RE = re.compile(r"(?<!\d)\d{4}(?!\d)")
_LETTER_DASH_RE = re.compile(r"(?<=[^\W\d_])\s*-\s*|\s*-\s*(?=[^\W\d_])")
_TIME_RE = re.compile(rf"^(?P<date>.*?\S)\s+(?P<time>\d{{1,2}}:\d{{2}}(?::\d{{2}})?\s*(?:{_OFFSET})?)$")


_month_name_provider: Callable[[int], str] | None = None  # shown names only: typed words stay English


def set_month_names(provider: Callable[[int], str] | None) -> None:
    """Install the short month names the display uses (1 to 12); None restores English."""
    global _month_name_provider
    _month_name_provider = provider


def _month_name(month: int) -> str:
    return _month_name_provider(month) if _month_name_provider is not None else _MONTH_NAMES[month - 1][:3]


_SHOWN_SEASON_RE = re.compile(rf"^{_SEASON}$")
_SHOWN_DECADE_RE = re.compile(rf"^{_DECADE}$")
_SHOWN_POINT_RE = re.compile(r"^(\d{4})(?:-(\d\d)(?:-(\d\d)(?: (.+))?)?)?$")


def _show_side(side: str, date_only: bool) -> tuple[str, str, str]:
    """(kind, year, text without the year) of one stored side; kind is season, month or other."""
    if (m := _SHOWN_SEASON_RE.match(side)) is not None:
        return "season", m.group(1), tr(_SEASON_NAMES[int(m.group(2)) - 1])
    if (m := _SHOWN_DECADE_RE.match(side)) is not None:
        first = f"{m.group(1)}0"
        if first.endswith("00"):  # "1900s" reads as the century
            return "other", "", f"{first}{_SPAN_JOINER}{first[:3]}9"
        return "other", "", tr("{decade}s", decade=first)
    m = _SHOWN_POINT_RE.match(side)
    assert m is not None  # every stored side is a season, a decade or a point
    year, month, day, time = m.groups()
    if month is None:
        return "other", "", year
    name = _month_name(int(month))
    if day is None:
        return "month", year, name
    shown = f"{name} {int(day)},"
    return "other", "", f"{shown} {year}" + (f" {time}" if time and not date_only else "")


@dataclass(frozen=True)
class CaptureDate:
    """A capture instant known only to some precision. `text` is ISO-8601 truncated, or approximate EDTF."""

    text: str
    precision: str
    tz_offset: str = ""
    points: tuple[str, ...] = ()  # approximate only: the first point of each side, as truncated ISO

    @property
    def start(self) -> str:
        return self.points[0] if self.points else ""

    @property
    def year(self) -> int:
        return int((self.start or self.text)[:4])

    def xmp_text(self) -> str:
        return f"{self.text}{self.tz_offset}"

    def exif_text(self) -> str:
        """EXIF cannot hold a partial date, so the unknown parts are padded."""
        y, mo, d, h, mi, s = _parts(self)
        return f"{y:04d}:{mo:02d}:{d:02d} {h:02d}:{mi:02d}:{s:02d}"

    def compact(self) -> str:
        y, mo, d, _h, _mi, _s = _parts(self)
        return f"{y:04d}{mo:02d}{d:02d}"

    def created_text(self) -> str:
        """The XMP DateCreated: the stored text, or for an approximate date its first day."""
        if not self.start:
            return self.xmp_text()
        y, mo, d, _h, _mi, _s = _parts(self)
        return f"{y:04d}-{mo:02d}-{d:02d}"

    def sort_text(self) -> str:
        return self.start or self.text

    def search_text(self) -> str:
        """The first point of each side, so a span matches its end year."""
        return " ".join(self.points) or self.text

    def display(self, date_only: bool = False) -> str:
        """The text a person reads; `date_only` drops the time of an exact date."""
        stored = f"{self.text}{self.tz_offset}"
        sides = [_show_side(side.rstrip("~"), date_only) for side in stored.split("/")]
        if len(sides) == 2 and sides[0][0] == sides[1][0] != "other" and sides[0][1] == sides[1][1]:
            sides[0] = ("other", "", sides[0][2])  # one year names both ends once
        shown = _SPAN_JOINER.join(name if not year else f"{name} {year}" for kind, year, name in sides)
        return tr("circa {date}", date=shown) if "~" in stored else shown


def _parts(cd: CaptureDate) -> tuple[int, int, int, int, int, int]:
    text = cd.start or cd.text
    m = _DATE_RE.match(text)
    if m is None:
        return int(text[:4]), 1, 1, 0, 0, 0

    def num(key: str, default: int) -> int:
        raw = m.group(key)
        return int(raw) if raw else default

    return num("y", 1), num("mo", 1), num("d", 1), num("h", 0), num("mi", 0), num("s", 0)


def _normalize_offset(raw: str) -> str:
    if raw == "Z":
        return "+00:00"
    body = raw.replace(":", "")
    return f"{body[:3]}:{body[3:]}"


def _offset_in_range(offset: str) -> bool:
    """Real zones run from -12:00 to +14:00."""
    sign, hours, minutes = offset[0], int(offset[1:3]), int(offset[4:6])
    return minutes < 60 and hours * 60 + minutes <= (840 if sign == "+" else 720)


def _parse_exact(text: str) -> Optional[CaptureDate]:
    """A CaptureDate from a truncated ISO-8601 string, or None when it is not a real instant."""
    stripped = text.strip()
    date_end = re.search(r"[ T]", stripped)
    split = date_end.start() if date_end else len(stripped)
    cleaned = stripped[:split].replace("/", "-") + stripped[split:]  # a slash after the time is no date separator
    if not cleaned:
        return None

    m = _DATE_RE.match(cleaned)
    if m is None:
        return None

    year = int(m.group("y"))
    if not _MIN_YEAR <= year <= _MAX_YEAR:
        return None

    month, day = m.group("mo"), m.group("d")
    hour, minute, second = m.group("h"), m.group("mi"), m.group("s")

    try:
        datetime(
            year,
            int(month) if month else 1,
            int(day) if day else 1,
            int(hour) if hour else 0,
            int(minute) if minute else 0,
            int(second) if second else 0,
        )
    except ValueError:
        return None

    normalized = f"{year:04d}"
    precision = "year"
    if month:
        normalized += f"-{int(month):02d}"
        precision = "month"
    if day:
        normalized += f"-{int(day):02d}"
        precision = "day"
    if hour:
        normalized += f" {int(hour):02d}:{minute}"
        precision = "minute"
    if second:
        normalized += f":{second}"
        precision = "second"

    tz = m.group("tz")
    offset = _normalize_offset(tz) if tz and hour else ""
    if offset and not _offset_in_range(offset):
        return None
    return CaptureDate(normalized, precision, offset)


def _words(text: str) -> list[str]:
    return [word.casefold() for word in re.findall(r"[^\W\d_]+", text)]


def _prepare(text: str) -> Optional[str]:
    """Tidy the text. Refuse any word or number the library would drop or guess."""
    tidy = _APOSTROPHE_DECADE_RE.sub(r"\1s", text.replace("\u2013", "-").replace("\u2014", "-"))
    if re.search(r"_|[^\w\s.,'\u2019-]", tidy):  # the library drops any other symbol
        return None
    tidy = _WORD_YEAR_RE.sub(r"\1 \2", tidy.replace(",", " "))  # a comma would make the library read a list and drop the rest
    tidy = _CIRCA_RE.sub("circa", _LETTER_DASH_RE.sub(" - ", tidy))
    tidy = re.sub(r"\s+", " ", tidy).strip()
    words = set(_words(tidy))
    if not words <= _WORDS or re.search(r"\d\d00s", tidy):
        return None
    if any(sum(word in _MONTH_OR_SEASON_WORDS for word in _words(part)) > 1 for part in tidy.split(" - ")):  # the library drops one
        return None
    if not words & _MONTH_WORDS and any(len(number) != 4 for number in re.findall(r"\d+", tidy)):
        return None
    return tidy


def _numbers_are_days(text: str, answer: str) -> bool:
    """With a month word present, each 1-2 digit number is a day of the answer and sits beside a month word."""
    tokens = text.split()
    is_month = [_words(token)[:1] != [] and _words(token)[0] in _MONTH_WORDS for token in tokens]
    if not any(is_month):
        return True
    days = {int(m.group(1)) for side in answer.split("/") if (m := re.match(r"\d{4}-\d\d-(\d\d)", side))}
    beside = [(i > 0 and is_month[i - 1]) or (i + 1 < len(tokens) and is_month[i + 1]) for i in range(len(tokens))]
    return all(int(token) in days and beside[i] for i, token in enumerate(tokens) if token.isdigit() and len(token) <= 2)


def _ask_library(text: str) -> Optional[str]:
    """The library's EDTF for text it must read in full, else None."""
    from edtf import text_to_edtf

    answer = text_to_edtf(text)
    if not answer:
        return None
    years = {side[:4].replace("X", "0") for side in answer.split("/")}
    if set(_YEAR4_RE.findall(text)) != years:
        return None
    if not _numbers_are_days(text, answer):  # the library drops a number that is no day
        return None
    if "-" in text and "/" not in answer:  # a lone dash the library drops would make the date look certain
        return None
    if "circa" in text and "/" in answer:  # a circa word qualifies both ends of a span
        return "/".join(side if side.endswith("~") else f"{side}~" for side in answer.split("/"))
    return answer


def _first_days(edtf: str) -> Optional[list[tuple[int, int, int]]]:
    """The first day of each side of an approximate EDTF text, or None when the library cannot read a side."""
    from edtf import parse_edtf
    from edtf.parser.edtf_exceptions import EDTFParseException

    days = []
    for side in edtf.split("/"):
        try:
            day = parse_edtf(side).lower_strict()
            datetime(day.tm_year, day.tm_mon, day.tm_mday)
        except (EDTFParseException, ValueError):  # ValueError: a 29 February the library lets through
            return None
        days.append((day.tm_year, day.tm_mon, day.tm_mday))
    return days


def _point(day: tuple[int, int, int], side: str) -> str:
    """A first day at its side's own precision: summer 1998 is 1998-06."""
    y, m, d = day
    return f"{y:04d}-{m:02d}-{d:02d}"[: len(side.rstrip("~"))]


def _build_approximate(edtf: str) -> CaptureDate | str:
    """An approximate CaptureDate, or the problem to show."""
    days = _first_days(edtf)
    if days is None or any(not _MIN_YEAR <= day[0] <= _MAX_YEAR for day in days):
        return CAPTURE_DATE_ERROR
    if len(days) == 2 and days[1] <= days[0]:
        return CAPTURE_SPAN_ERROR
    points = tuple(_point(day, side) for day, side in zip(days, edtf.split("/")))
    return CaptureDate(edtf, "approximate", "", points)


def _from_library(text: str) -> CaptureDate | str:
    """An exact or approximate CaptureDate for typed words, or the problem to show."""
    prepared = _prepare(text)
    if prepared is None:
        return CAPTURE_DATE_ERROR
    left, sep, right = prepared.partition(" - ")
    candidates = [prepared]
    if sep and not _YEAR4_RE.search(left) and _YEAR4_RE.search(right):
        year = int(_YEAR4_RE.findall(right)[-1])  # the start takes the end's year, else the year before
        candidates = [f"{left} {year} - {right}"]
        if set(_words(right)) & _MONTH_OR_SEASON_WORDS:
            candidates.append(f"{left} {year - 1} - {right}")
    for index, candidate in enumerate(candidates):
        answer = _ask_library(candidate)
        if answer is None:
            return CAPTURE_DATE_ERROR
        if not _APPROX_RE.match(answer):
            return _parse_exact(answer) or CAPTURE_DATE_ERROR
        days = _first_days(answer)
        if index == 0 and len(candidates) == 2 and days is not None and len(days) == 2 and days[0] > days[1]:
            continue
        return _build_approximate(answer)
    return CAPTURE_DATE_ERROR


def _day_from_words(text: str) -> Optional[str]:
    """The ISO text a typed date part names. A time follows only a day, so any other part is refused."""
    prepared = _prepare(text)
    answer = _ask_library(prepared) if prepared is not None else None
    parsed = _parse_exact(answer) if answer else None
    return parsed.text if parsed is not None else None


def _read(text: str) -> CaptureDate | str | None:
    """The CaptureDate for typed text, the problem text when unreadable, None when blank."""
    cleaned = text.strip()
    if not cleaned:
        return None
    exact = _parse_exact(cleaned)
    if exact is not None:
        return exact
    if _APPROX_RE.match(cleaned):
        return _build_approximate(cleaned)
    timed = _TIME_RE.match(cleaned)
    if timed is not None:
        day = _day_from_words(timed.group("date"))
        return (_parse_exact(f"{day} {timed.group('time')}") if day else None) or CAPTURE_DATE_ERROR
    return _from_library(cleaned)


@lru_cache(maxsize=4096)
def parse_capture_date(text: str) -> Optional[CaptureDate]:
    """A CaptureDate from typed text, or None when blank or unreadable."""
    result = _read(text)
    return result if isinstance(result, CaptureDate) else None


def capture_date_problem(text: str) -> str:
    """The message for unreadable text; empty when the text is blank or readable."""
    result = _read(text)
    return result if isinstance(result, str) else ""


def capture_date_text(stored: str, *, date_only: bool = False) -> str:
    """What every surface shows for a stored capture date."""
    parsed = parse_capture_date(stored)
    if parsed is None:
        text = stored.strip()
        return text[:10] if date_only else text
    return parsed.display(date_only)


def capture_date_from_entry(typed: str, stored: str) -> str:
    """What a form saves: the stored text when the field was left as shown, else the typed date."""
    text = typed.strip()
    if not text:
        return ""
    if text == capture_date_text(stored):
        return stored
    parsed = parse_capture_date(text)
    return parsed.xmp_text() if parsed is not None else stored


def capture_entry_problem(typed: str, stored: str) -> str:
    """What a form shows as its error; empty for blank text or the field left as shown."""
    text = typed.strip()
    if not text or text == capture_date_text(stored):
        return ""
    return capture_date_problem(text)


_OSM_HASH_RE = re.compile(r"map=\d+(?:\.\d+)?/(-?\d+(?:\.\d+)?)/(-?\d+(?:\.\d+)?)")
_MARKER_RE = re.compile(r"mlat=(-?\d+(?:\.\d+)?)[^0-9-]+mlon=(-?\d+(?:\.\d+)?)")
_AT_RE = re.compile(r"[@=](-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)")
_PAIR_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*[,; ]\s*(-?\d+(?:\.\d+)?)\s*$")


def parse_coords(text: str) -> Optional[tuple[float, float]]:
    """Latitude/longitude from a typed pair or a pasted OpenStreetMap / Google Maps link."""
    stripped = text.strip()
    if not stripped:
        return None

    for pattern in (_OSM_HASH_RE, _MARKER_RE, _AT_RE, _PAIR_RE):
        m = pattern.search(stripped)
        if m is None:
            continue
        lat, lon = float(m.group(1)), float(m.group(2))
        if abs(lat) <= 90.0 and abs(lon) <= 180.0:
            return lat, lon
    return None


def format_coords(lat: float, lon: float) -> str:
    return f"{lat:.5f}, {lon:.5f}"


def place_summary(city: str, state: str, country: str, lat: Optional[float], lon: Optional[float]) -> str:
    """One-line place label: names when known, otherwise the coordinates."""
    names = [part.strip() for part in (city, state, country) if part.strip()]
    if names:
        return ", ".join(names)
    if lat is not None and lon is not None:
        return format_coords(lat, lon)
    return ""


def _dms(value: float) -> tuple[tuple[int, int], tuple[int, int], tuple[int, int]]:
    total = abs(value)
    degrees = int(total)
    minutes_full = (total - degrees) * 60.0
    minutes = int(minutes_full)
    seconds = round((minutes_full - minutes) * 60.0 * 100.0)
    # Rounding the hundredths can carry seconds to 60.00, an invalid GPS
    # rational; fold that carry into minutes, and minutes into degrees.
    if seconds >= 6000:
        seconds -= 6000
        minutes += 1
    if minutes >= 60:
        minutes -= 60
        degrees += 1
    return (degrees, 1), (minutes, 1), (int(seconds), 100)


def exif_gps_rationals(lat: float, lon: float) -> dict:
    """A piexif GPS IFD for a WGS-84 position."""
    return {
        piexif.GPSIFD.GPSVersionID: (2, 3, 0, 0),
        piexif.GPSIFD.GPSLatitudeRef: b"N" if lat >= 0 else b"S",
        piexif.GPSIFD.GPSLatitude: _dms(lat),
        piexif.GPSIFD.GPSLongitudeRef: b"E" if lon >= 0 else b"W",
        piexif.GPSIFD.GPSLongitude: _dms(lon),
        piexif.GPSIFD.GPSMapDatum: b"WGS-84",
    }


def xmp_gps(lat: float, lon: float) -> tuple[str, str]:
    """XMP exif:GPSLatitude / exif:GPSLongitude in the spec's `DDD,MM.mmK` form."""

    def one(value: float, positive: str, negative: str) -> str:
        total = abs(value)
        degrees = int(total)
        minutes = round((total - degrees) * 60.0, 4)
        # Rounding to four decimals can carry minutes to 60.0000, an invalid XMP
        # rational; fold that carry into degrees, same shape as the EXIF seconds
        # carry in _dms().
        if minutes >= 60.0:
            minutes -= 60.0
            degrees += 1
        return f"{degrees},{minutes:.4f}{positive if value >= 0 else negative}"

    return one(lat, "N", "S"), one(lon, "E", "W")


def deg2tile(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    """Fractional Web Mercator tile coordinates."""
    lat = max(-85.05112878, min(85.05112878, lat))
    n = float(2**zoom)
    x = (lon + 180.0) / 360.0 * n
    rad = math.radians(lat)
    y = (1.0 - math.asinh(math.tan(rad)) / math.pi) / 2.0 * n
    return x, min(max(y, 0.0), n)


def tile2deg(x: float, y: float, zoom: int) -> tuple[float, float]:
    n = float(2**zoom)
    lon = x / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1.0 - 2.0 * y / n))))
    return lat, lon


DEV_TIME_HINT = mark("mm:ss or minutes")


def parse_dev_time(text: str) -> Optional[int]:
    """Seconds from "9:30" or from plain minutes ("9", "9.5"). None when unreadable."""
    raw = (text or "").strip()
    if not raw:
        return None
    if ":" in raw:
        mins, _, secs = raw.partition(":")
        try:
            minutes, seconds = int(mins or 0), int(secs)
        except ValueError:
            return None
        if seconds >= 60 or minutes < 0 or seconds < 0:
            return None
        return minutes * 60 + seconds
    try:
        minutes_only = float(raw)
    except ValueError:
        return None
    if not math.isfinite(minutes_only) or minutes_only < 0:
        return None
    return round(minutes_only * 60)


def format_dev_time(seconds: Optional[int]) -> str:
    """Seconds as mm:ss; empty when unset."""
    if seconds is None:
        return ""
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def parse_temperature(text: str) -> Optional[float]:
    """Degrees Celsius from free text ("20", "20.5", "20°C"). None when unreadable."""
    raw = (text or "").strip().rstrip("Cc°").strip()
    if not raw:
        return None
    try:
        celsius = float(raw)
    except ValueError:
        return None
    return celsius if math.isfinite(celsius) else None


def format_temperature(celsius: Optional[float]) -> str:
    if celsius is None:
        return ""
    return f"{celsius:g}"
