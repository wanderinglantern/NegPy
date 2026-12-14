"""Title, caption, tags, photo ID and export time in the XMP packet."""

import io
import xml.etree.ElementTree as ET

import piexif
import pytest
import tifffile
from PIL import Image

from negpy.features.metadata.gear_models import GearLibrary
from negpy.features.metadata.models import MetadataConfig
from negpy.features.metadata.payload import build_metadata_payload
from negpy.features.metadata.writer import (
    _extract_jpeg_xmp,
    _webp_chunks,
    embed_metadata,
    export_embed_plan,
)
from negpy.features.metadata.xmp import build_xmp_xml
from negpy.infrastructure.loaders.jxl_boxes import read_jxl_xmp
from tests.metadata.test_writer import _jpeg_bytes, _jxl_bytes, _make_tiff_bytes, _webp_bytes

NS = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "dc": "http://purl.org/dc/elements/1.1/",
    "xmp": "http://ns.adobe.com/xap/1.0/",
    "negpy": "https://negpy.app/ns/1.0/",
}
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
PHOTO_ID = "ab" * 16
EXPORT_TIME = "2026-12-14T17:05:00-06:00"


def _png_bytes() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (16, 16), (10, 20, 30)).save(buf, "PNG")
    return buf.getvalue()


def _packet(data: bytes, fmt: str) -> bytes:
    if fmt == "jpeg":
        raw = _extract_jpeg_xmp(data)
    elif fmt == "png":
        with Image.open(io.BytesIO(data)) as im:
            raw = im.info["XML:com.adobe.xmp"].encode("utf-8")
    elif fmt == "webp":
        raw = next(data[s:e] for fourcc, s, e in _webp_chunks(data) if fourcc == b"XMP ")
    elif fmt == "tiff":
        with tifffile.TiffFile(io.BytesIO(data)) as tf:
            raw = tf.pages[0].tags[700].value
    else:
        raw = read_jxl_xmp(data)
    assert raw
    return raw if isinstance(raw, bytes) else raw.encode("utf-8")


def _desc(packet: bytes) -> ET.Element:
    text = packet.decode("utf-8")
    text = text[text.index("<x:xmpmeta") : text.rindex("</x:xmpmeta>") + len("</x:xmpmeta>")]
    found = ET.fromstring(text).find("rdf:RDF/rdf:Description", NS)
    assert found is not None
    return found


def _xmp(config: MetadataConfig, **kw: str) -> ET.Element:
    payload = build_metadata_payload(config, GearLibrary(), None, **kw)
    return _desc(build_xmp_xml(payload).encode("utf-8"))


def _alt(desc: ET.Element, name: str) -> list[ET.Element]:
    return desc.findall(f"dc:{name}/rdf:Alt/rdf:li", NS)


def _subjects(desc: ET.Element) -> list[str | None]:
    return [li.text for li in desc.findall("dc:subject/rdf:Bag/rdf:li", NS)]


def _text(desc: ET.Element, path: str) -> str | None:
    el = desc.find(path, NS)
    return None if el is None else el.text


def test_title_and_caption_are_language_alternatives() -> None:
    desc = _xmp(MetadataConfig(photo_title="Harbor", photo_caption="line one\nline two"))
    title, caption = _alt(desc, "title"), _alt(desc, "description")
    assert len(title) == 1 and len(caption) == 1
    assert title[0].get(XML_LANG) == "x-default" and title[0].text == "Harbor"
    assert caption[0].get(XML_LANG) == "x-default" and caption[0].text == "line one\nline two"


def test_tags_follow_film_keywords_without_repeats() -> None:
    config = MetadataConfig(film="Ilford HP5+", format="35mm", photo_tags=("harbor", "35mm", "Nikon FM2"))
    assert _subjects(_xmp(config)) == ["Ilford HP5+", "35mm", "harbor", "Nikon FM2"]


def test_photo_id_and_export_time_are_written() -> None:
    desc = _xmp(MetadataConfig(), photo_id=PHOTO_ID, export_time=EXPORT_TIME)
    assert _text(desc, "negpy:PhotoID") == PHOTO_ID
    assert _text(desc, "xmp:MetadataDate") == EXPORT_TIME


def test_no_id_or_time_when_not_given() -> None:
    desc = _xmp(MetadataConfig(photo_caption="only a caption"))
    assert desc.find("negpy:PhotoID", NS) is None
    assert desc.find("xmp:MetadataDate", NS) is None
    assert desc.find("dc:title", NS) is None


def test_default_config_still_writes_id_and_time() -> None:
    out = embed_metadata(_jpeg_bytes(), MetadataConfig(), None, GearLibrary(), photo_id=PHOTO_ID, export_time=EXPORT_TIME)
    desc = _desc(_packet(out, "jpeg"))
    assert _text(desc, "negpy:PhotoID") == PHOTO_ID
    assert _text(desc, "xmp:MetadataDate") == EXPORT_TIME


@pytest.mark.parametrize(
    "caption",
    ["<b>A & B</b> \"q\" 's'", "📷 фото 写真", "line one\nline two\n\nline four", "x" * 9000],
    ids=["markup", "unicode", "line-breaks", "long"],
)
def test_hostile_text_round_trips(caption: str) -> None:
    config = MetadataConfig(photo_caption=caption)
    out = embed_metadata(_jpeg_bytes(), config, None, GearLibrary(), photo_id=PHOTO_ID)
    desc = _desc(_packet(out, "jpeg"))
    assert _alt(desc, "description")[0].text == config.photo_caption
    assert _text(desc, "negpy:PhotoID") == PHOTO_ID


_IMAGES = {"jpeg": _jpeg_bytes, "png": _png_bytes, "tiff": _make_tiff_bytes, "webp": _webp_bytes, "jxl": _jxl_bytes}


@pytest.mark.parametrize("fmt", list(_IMAGES))
def test_each_format_carries_the_text_and_id(fmt: str) -> None:
    config = MetadataConfig(photo_title="Harbor", photo_caption="two\nlines", photo_tags=("boats", "dawn"))
    out = embed_metadata(_IMAGES[fmt](), config, None, GearLibrary(), photo_id=PHOTO_ID, export_time=EXPORT_TIME)
    desc = _desc(_packet(out, fmt))
    assert _alt(desc, "title")[0].text == "Harbor"
    assert _alt(desc, "description")[0].text == "two\nlines"
    assert _subjects(desc) == ["boats", "dawn"]
    assert _text(desc, "negpy:PhotoID") == PHOTO_ID


def test_image_description_ignores_the_caption() -> None:
    base = MetadataConfig(film="Portra 400", camera_make="Nikon")
    with_text = MetadataConfig(film="Portra 400", camera_make="Nikon", photo_title="T", photo_caption="A caption")
    a = embed_metadata(_jpeg_bytes(), base, None, GearLibrary())
    b = embed_metadata(_jpeg_bytes(), with_text, None, GearLibrary())
    desc_a = piexif.load(a)["0th"].get(piexif.ImageIFD.ImageDescription)
    desc_b = piexif.load(b)["0th"].get(piexif.ImageIFD.ImageDescription)
    assert desc_a and desc_a == desc_b


def test_export_embed_plan_carries_id_and_time() -> None:
    plan = export_embed_plan(MetadataConfig(photo_title="T"), None, "", GearLibrary(), photo_id=PHOTO_ID, export_time=EXPORT_TIME)
    assert plan is not None and plan[1]
    desc = _desc(plan[1])
    assert _text(desc, "negpy:PhotoID") == PHOTO_ID
    assert _text(desc, "xmp:MetadataDate") == EXPORT_TIME


def test_preview_lists_title_caption_tags() -> None:
    config = MetadataConfig(film="Portra 400", photo_title="Harbor", photo_caption="Dawn", photo_tags=("harbor", "boats"))
    sections = build_metadata_payload(config, GearLibrary(), None).to_preview_sections()
    assert sections[0] == ("Text", [("Title", "Harbor"), ("Caption", "Dawn"), ("Tags", "harbor, boats")])
    plain = build_metadata_payload(MetadataConfig(film="Portra 400"), GearLibrary(), None).to_preview_sections()
    assert all(title != "Text" for title, _rows in plain)
