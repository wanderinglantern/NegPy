"""The export worker stamps each file with the frame's photo ID and the export time."""

import inspect
import io
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import datetime
from unittest.mock import MagicMock

import numpy as np
import pytest
from PIL import Image

import negpy.desktop.workers.contact_sheet as contact_sheet_worker
import negpy.services.export.linear_output as linear_output
from negpy.desktop.workers.export import ExportTask, ExportWorker, export_identity
from negpy.domain.models import ExportFormat, ExportPresetOutputMode, preset_from_export_config
from negpy.features.metadata.models import MetadataConfig
from negpy.features.metadata.writer import _extract_jpeg_xmp
from negpy.kernel.system.config import DEFAULT_WORKSPACE_CONFIG
from negpy.services.assets.gear import GearProfiles
from negpy.services.assets.photo_id import photo_id_for_edit_key

NS = {
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "xmp": "http://ns.adobe.com/xap/1.0/",
    "negpy": "https://negpy.app/ns/1.0/",
}
EMPTY_EXIF = {"0th": {}, "Exif": {}, "GPS": {}, "Interop": {}, "1st": {}}


@pytest.fixture(autouse=True)
def _gear_folder(tmp_path, monkeypatch):
    gear = tmp_path / "gear"
    gear.mkdir()
    monkeypatch.setattr(GearProfiles, "_gear_dir", staticmethod(lambda: str(gear)))


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (10, 20, 30)).save(buf, "JPEG")
    return buf.getvalue()


def _preset(out, **overrides):
    preset = preset_from_export_config(DEFAULT_WORKSPACE_CONFIG.export)
    return replace(preset, output_mode=ExportPresetOutputMode.ABSOLUTE, output_path=str(out), **overrides)


def _task(out, key: str, name: str = "a.cr2", preset=None, protect: bool = False, **kwargs) -> ExportTask:
    return ExportTask(
        file_info={"name": name, "path": str(out / name), "hash": key},
        params=DEFAULT_WORKSPACE_CONFIG,
        export_settings=preset if preset is not None else _preset(out),
        metadata_config=MetadataConfig(protect_original_metadata=protect),
        source_exif=EMPTY_EXIF,
        **kwargs,
    )


def _worker(encode=None):
    worker = ExportWorker()
    proc = MagicMock()
    proc.render_export.return_value = (np.zeros((4, 4, 3), np.float32), "sRGB")
    proc.encode_export.return_value = encode if encode is not None else (_jpeg(), "jpg")
    worker._processor = proc
    return worker, proc


def _desc(raw: bytes) -> ET.Element:
    text = raw.decode("utf-8")
    text = text[text.index("<x:xmpmeta") : text.rindex("</x:xmpmeta>") + len("</x:xmpmeta>")]
    found = ET.fromstring(text).find("rdf:RDF/rdf:Description", NS)
    assert found is not None
    return found


def _written_desc(path) -> ET.Element:
    raw = _extract_jpeg_xmp(path.read_bytes())
    assert raw
    return _desc(raw if isinstance(raw, bytes) else raw.encode("utf-8"))


def _attr(desc: ET.Element, ns: str, name: str) -> str | None:
    found = desc.find(f"{ns}:{name}", NS)
    return found.text if found is not None else None


def _export(out, key: str, name: str = "a.cr2", **kwargs):
    worker, _ = _worker()
    worker.run_batch([_task(out, key, name, **kwargs)])
    return sorted(out.glob("*.jpg"))


def test_export_writes_the_frames_id_and_a_zoned_time(tmp_path) -> None:
    start = datetime.now().astimezone()
    (written,) = _export(tmp_path, "h")
    desc = _written_desc(written)

    assert _attr(desc, "negpy", "PhotoID") == photo_id_for_edit_key("h")
    stamp = datetime.fromisoformat(_attr(desc, "xmp", "MetadataDate") or "")
    assert stamp.tzinfo is not None
    assert stamp >= start.replace(microsecond=0)


def test_re_export_keeps_the_id(tmp_path) -> None:
    worker, _ = _worker()
    worker.run_batch([_task(tmp_path, "h", "a.cr2")])
    worker.run_batch([_task(tmp_path, "h", "b.cr2")])

    ids = {_attr(_written_desc(p), "negpy", "PhotoID") for p in tmp_path.glob("*.jpg")}
    assert len(list(tmp_path.glob("*.jpg"))) == 2
    assert ids == {photo_id_for_edit_key("h")}


def test_fork_and_frame_export_the_same_id(tmp_path) -> None:
    worker, _ = _worker()
    worker.run_batch([_task(tmp_path, "h", "a.cr2"), _task(tmp_path, "h#roll:r1", "b.cr2")])

    ids = {_attr(_written_desc(p), "negpy", "PhotoID") for p in tmp_path.glob("*.jpg")}
    assert ids == {photo_id_for_edit_key("h")}


def test_half_frames_export_different_ids(tmp_path) -> None:
    worker, _ = _worker()
    worker.run_batch([_task(tmp_path, "h#1", "a.cr2"), _task(tmp_path, "h#2", "b.cr2")])

    ids = {_attr(_written_desc(p), "negpy", "PhotoID") for p in tmp_path.glob("*.jpg")}
    assert len(ids) == 2
    assert None not in ids


def test_diptych_task_gets_the_whole_scans_id(tmp_path) -> None:
    cfg = DEFAULT_WORKSPACE_CONFIG
    task = _task(tmp_path, "h", diptych=(cfg, cfg))

    assert export_identity(task)[0] == photo_id_for_edit_key("h")


def test_protect_original_metadata_writes_no_id(tmp_path) -> None:
    (written,) = _export(tmp_path, "h", protect=True)

    assert b"PhotoID" not in written.read_bytes()


def test_first_encode_plan_carries_the_id(tmp_path) -> None:
    worker, proc = _worker(encode=(b"TIFFDATA", "tif"))
    task = _task(tmp_path, "h", preset=_preset(tmp_path, export_fmt=ExportFormat.TIFF))

    worker.run_batch([task])

    plan = proc.encode_export.call_args.kwargs["embed_plan"]
    assert plan is not None
    assert photo_id_for_edit_key("h").encode() in plan[1]


def test_hash_error_key_writes_no_id(tmp_path) -> None:
    (written,) = _export(tmp_path, "err_1234")
    desc = _written_desc(written)

    assert _attr(desc, "xmp", "MetadataDate")
    assert desc.find("negpy:PhotoID", NS) is None


def test_only_the_export_worker_stamps_an_id() -> None:
    assert "photo_id" not in inspect.getsource(linear_output)
    assert "photo_id" not in inspect.getsource(contact_sheet_worker)
