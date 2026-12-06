"""Protocol and state tests. Live X11 cases run on CI's isolated X server."""

from mdviewer.history_x11 import decode_text, choose_target, Transfer


def test_decode_does_not_repair_text():
    assert decode_text(b"a\r\n\tb\n", "UTF8_STRING", 9) == "a\r\n\tb\n"
    assert decode_text(b"\xe9", "STRING", 2) == "é"
    assert decode_text(b"\xe9", "STRING", 1) is None
    assert decode_text(b"\xff", "UTF8_STRING", 100) is None
    assert decode_text(b"x\0", "UTF8_STRING", 100) is None


def test_offer_selects_one_plain_target_and_honors_hints():
    assert choose_target({"text/html", "UTF8_STRING", "STRING"}) == "UTF8_STRING"
    assert choose_target({"text/plain;charset=UTF-8"}) == "text/plain;charset=UTF-8"
    assert choose_target({"text/html", "text/uri-list", "image/png"}) is None
    assert choose_target({"UTF8_STRING", "x-kde-passwordManagerHint"}) is None
    assert choose_target({"UTF8_STRING", "application/x-keepassxc"}) is None


def test_incremental_transfer_buffer_is_bounded():
    transfer = Transfer(2, 3, 4, 1024, False)
    assert transfer.append(b"a" * 1022)
    assert transfer.append(b"bc")
    assert not transfer.append(b"d")
    assert len(transfer.data) == 1024
