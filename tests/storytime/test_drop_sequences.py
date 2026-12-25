"""stages._drop_sequences: the D28 shot frame folders go once final.mp4 exists; stills stay."""

from svp.storytime.stages import _drop_sequences


def _make(item):
    (item / "scenes" / "shot_00").mkdir(parents=True)
    (item / "scenes" / "shot_00" / "f_0000.png").write_bytes(b"x" * 100)
    (item / "scenes" / "shot_00.png").write_bytes(b"still")
    (item / "scenes" / "shot_extra").mkdir()


def test_drops_frames_keeps_stills(tmp_path):
    _make(tmp_path)
    (tmp_path / "final.mp4").write_bytes(b"mp4")
    assert _drop_sequences(tmp_path) == 100
    assert not (tmp_path / "scenes" / "shot_00").exists()
    assert (tmp_path / "scenes" / "shot_00.png").exists()
    assert (tmp_path / "scenes" / "shot_extra").exists()  # not a shot_NN folder


def test_keeps_everything_without_final(tmp_path):
    _make(tmp_path)
    assert _drop_sequences(tmp_path) == 0
    assert (tmp_path / "scenes" / "shot_00" / "f_0000.png").exists()
