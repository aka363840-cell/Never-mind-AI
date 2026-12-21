"""services/igbest.py: Instagram best-stream picking (no network: the ffprobe probe is replaced)."""
from services import igbest


def _probe(table):
    return lambda url: table.get(url, {})


def test_hidden_h264_progressive_beats_vp9_dash():
    info = {"formats": [
        {"format_id": "dash-v", "url": "u1", "vcodec": "vp09", "acodec": "none", "width": 720, "height": 1280, "tbr": 807},
        {"format_id": "dash-a", "url": "u2", "vcodec": "none", "acodec": "mp4a", "abr": 128},
        {"format_id": "0", "url": "u3"},                                     # no metadata at all
    ]}
    probe = _probe({"u3": {"streams": [{"codec_type": "video", "codec_name": "h264", "width": 720, "height": 1280}, {"codec_type": "audio", "codec_name": "aac"}],
                           "format": {"bit_rate": "970000"}}})
    assert igbest.plan(info, probe=probe) == ("0", "720x1280 h264")


def test_merge_when_best_is_video_only_and_cap():
    info = {"formats": [
        {"format_id": "v1080", "url": "a", "vcodec": "avc1", "acodec": "none", "width": 1080, "height": 1920, "tbr": 2000},
        {"format_id": "v720", "url": "b", "vcodec": "avc1", "acodec": "none", "width": 720, "height": 1280, "tbr": 1000},
        {"format_id": "a1", "url": "c", "vcodec": "none", "acodec": "mp4a", "abr": 64},
        {"format_id": "a2", "url": "d", "vcodec": "none", "acodec": "mp4a", "abr": 128}]}
    assert igbest.plan(info, probe=_probe({}))[0] == "v1080+a2"
    assert igbest.plan(info, max_height=1280, probe=_probe({}))[0] == "v720+a2"


def test_nothing_usable_returns_none():
    assert igbest.plan({"formats": []}) is None
    assert igbest.plan({"formats": [{"format_id": "x", "url": "u", "vcodec": "avc1", "acodec": "none", "width": 10, "height": 10}]}, probe=_probe({})) is None
