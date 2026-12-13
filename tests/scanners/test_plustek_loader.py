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
from tests.scanners.test_plustek_backend import _BACKEND, _patch_enum  # noqa: E402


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
