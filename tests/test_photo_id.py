import re

import pytest

from negpy.services.assets.half_frame import half_hash
from negpy.services.assets.photo_id import photo_id_for_edit_key
from negpy.services.assets.rolls import roll_edit_hash


@pytest.mark.parametrize(
    ("edit_key", "expected"),
    [
        ("abc", "fce1c86185e225c21a675b8690f0e19d"),
        ("abc#1", "ad3f9be1f491ec2186102216a6844a46"),
        ("abc#roll:r1", "fce1c86185e225c21a675b8690f0e19d"),
        ("abc#1#roll:r1", "ad3f9be1f491ec2186102216a6844a46"),
        ("d#stitch", "5976c51dcf1079566dbd6556805047c2"),
    ],
)
def test_known_vectors(edit_key, expected):
    assert photo_id_for_edit_key(edit_key) == expected


def test_fork_shares_its_frames_id():
    h = "k" * 64
    assert photo_id_for_edit_key(roll_edit_hash(h, "r9")) == photo_id_for_edit_key(h)


def test_half_frames_and_composites_have_their_own_ids():
    h = "k" * 64
    ids = {
        photo_id_for_edit_key(h),
        photo_id_for_edit_key(half_hash(h, 1)),
        photo_id_for_edit_key(half_hash(h, 2)),
        photo_id_for_edit_key(h + "#hdr"),
        photo_id_for_edit_key(h + "#stitch"),
    }
    assert len(ids) == 5


@pytest.mark.parametrize("edit_key", ["", "err_3f0c"])
def test_unusable_keys_have_no_id(edit_key):
    assert photo_id_for_edit_key(edit_key) == ""


def test_id_is_32_lowercase_hex():
    assert re.fullmatch(r"[0-9a-f]{32}", photo_id_for_edit_key("abc"))
