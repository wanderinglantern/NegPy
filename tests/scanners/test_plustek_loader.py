# SPDX-License-Identifier: GPL-3.0-or-later
"""PlustekBackend driving the OpticFilm 135i film loader against the pyopticfilm mock."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from negpy.infrastructure.scanners.params import ScanParams

pytest.importorskip("pyopticfilm")

from negpy.infrastructure.scanners.plustek_backend import PlustekBackend  # noqa: E402
from pyopticfilm.device.model_135i import MODEL_135I  # noqa: E402
from pyopticfilm.scanner import Scanner  # noqa: E402
from pyopticfilm.usb.device import PID_OPTICFILM_135I, VID_PLUSTEK, UsbDeviceInfo  # noqa: E402
from pyopticfilm.usb.fake import MockFilmLoaderTransport  # noqa: E402
from tests.scanners.test_plustek_backend import _BACKEND, _fake_scanner, _params, _patch_enum  # noqa: E402
import threading  # noqa: E402
from negpy.infrastructure.scanners.plustek_backend import _loader_area  # noqa: E402


def _info_135i() -> UsbDeviceInfo:
    return UsbDeviceInfo(vendor_id=VID_PLUSTEK, product_id=PID_OPTICFILM_135I, bus=6, address=2)


@pytest.fixture
def _loader_ready(monkeypatch):
    monkeypatch.setattr(f"{_BACKEND}.model_is_scan_ready", lambda _m: True)


def _caps(monkeypatch):
    _patch_enum(monkeypatch, [_info_135i()])
    return PlustekBackend().list_devices()[0].capabilities


def test_135i_scan_ready_caps_describe_a_six_frame_feeder(monkeypatch, _loader_ready):
    caps = _caps(monkeypatch)
    assert caps.adapter_frame_capacity == 6
    assert caps.adapter_frame_control is True
    assert caps.can_eject is True
    assert caps.frame_pitch_mm == pytest.approx(MODEL_135I.frame_slot_mm()[1])
    assert caps.max_area_mm == MODEL_135I.frame_slot_mm()
    assert (caps.prescan, caps.prescan_dpi, caps.prescan_mirror_x, caps.prescan_default_crop) == (False, 0, False, None)
    assert (caps.roll_discovery, caps.strip_pass) == (False, False)


def test_flatbed_gl128_caps_keep_prescan_and_no_adapter(monkeypatch):
    _patch_enum(monkeypatch)
    caps = PlustekBackend().list_devices()[0].capabilities
    assert caps.prescan is True
    assert caps.prescan_dpi == 1200
    assert caps.adapter_frame_capacity is None
    assert caps.can_eject is False


def _loader_scanner():
    scanner = _fake_scanner()
    scanner.model = MODEL_135I
    return scanner


def _backend(monkeypatch) -> PlustekBackend:
    _patch_enum(monkeypatch, [_info_135i()])
    return PlustekBackend()


def _scan(monkeypatch, scanner, **kwargs):
    return _backend(monkeypatch)._scan_on_scanner(scanner, _params(dpi=600, **kwargs), lambda *_: None, threading.Event())


@pytest.mark.parametrize(("frame", "expected"), [(2, 1), (None, 0)])
def test_loader_frame_is_passed_zero_based(monkeypatch, _loader_ready, frame, expected):
    scanner = _loader_scanner()
    _scan(monkeypatch, scanner, frame=frame)
    assert scanner.scan.call_args.kwargs["frame"] == expected


@pytest.mark.parametrize("frame", [0, 7])
def test_loader_rejects_a_frame_past_the_holder(monkeypatch, _loader_ready, frame):
    scanner = _loader_scanner()
    with pytest.raises(RuntimeError, match="is not on the holder"):
        _scan(monkeypatch, scanner, frame=frame)
    scanner.scan.assert_not_called()


def test_flatbed_still_rejects_a_frame(monkeypatch):
    scanner = _fake_scanner()
    with pytest.raises(RuntimeError, match="no frame-selection option"):
        _backend(monkeypatch)._scan_on_scanner(scanner, _params(frame=1), lambda *_: None, threading.Event())
    scanner.scan.assert_not_called()


def test_flatbed_scan_passes_no_frame_kwarg(monkeypatch):
    scanner = _fake_scanner()
    _backend(monkeypatch)._scan_on_scanner(scanner, _params(), lambda *_: None, threading.Event())
    assert "frame" not in scanner.scan.call_args.kwargs


@pytest.mark.parametrize(
    ("window", "offset_mm", "expected"),
    [
        (None, 0.0, None),
        ((0.1, 0.2, 0.9, 0.8), 0.0, (0.1, 0.2, 0.9, 0.8)),
        (None, 10.0, (0.0, 0.25, 1.0, 1.0)),
        ((0.0, 0.0, 1.0, 1.0), 10.0, (0.0, 0.25, 1.0, 1.0)),
        ((0.0, 0.5, 1.0, 1.0), 10.0, (0.0, 0.75, 1.0, 1.0)),
        ((0.0, 0.2, 1.0, 0.8), 20.0, (0.0, 0.7, 1.0, 1.0)),
    ],
)
def test_loader_area_composes_window_and_offset(window, offset_mm, expected):
    area = _loader_area(window, offset_mm, 40.0)
    if expected is None:
        assert area is None
    else:
        assert area == pytest.approx(expected)
