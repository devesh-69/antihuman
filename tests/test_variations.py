import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app as aw_app


def test_parse_variations_standard_markers():
    raw = "<<<AW_VAR_1>>>\nFirst rewrite.\n<<<AW_VAR_2>>>\nSecond rewrite."
    assert aw_app._parse_variations(raw, expected=2) == ["First rewrite.", "Second rewrite."]


def test_parse_variations_malformed_markers():
    raw = "<<AW_VAR_1>>\nOne.\n<<<AW_VAR_2>>\nTwo.\n**<<<AW_VAR_3>>>**:\nThree."
    assert aw_app._parse_variations(raw, expected=3) == ["One.", "Two.", "Three."]


def test_parse_variations_plain_paragraph_blob_fallback():
    para = " ".join(["word"] * 25)
    raw = "\n\n".join([f"V{i} {para}" for i in range(1, 5)])
    res = aw_app._parse_variations(raw, expected=4, source_words=26)
    assert len(res) == 4
    assert res[0].startswith("V1 ")
    assert res[3].startswith("V4 ")


def test_parse_variations_does_not_split_single_multipara_output():
    raw = "Short paragraph one.\n\nShort paragraph two.\n\nShort paragraph three.\n\nShort paragraph four."
    res = aw_app._parse_variations(raw, expected=4, source_words=60)
    assert len(res) == 1


def test_strip_spurious_backticks_only_when_source_has_none():
    src = "Add data-nosnippet to your cookie banner HTML."
    out = "Put `data-nosnippet` inside your cookie banner HTML."
    assert aw_app._strip_spurious_backticks(src, out) == "Put data-nosnippet inside your cookie banner HTML."

    src_with_bt = "Add `data-nosnippet` to your cookie banner HTML."
    assert aw_app._strip_spurious_backticks(src_with_bt, out) == out


def test_strip_spurious_backticks_preserves_fenced_blocks():
    src = "Use this attribute on the banner."
    out = "Use it like:\n```\n<div data-nosnippet></div>\n```\nAnd keep `data-nosnippet` off the body."
    res = aw_app._strip_spurious_backticks(src, out)
    assert "```\n<div data-nosnippet></div>\n```" in res
    assert "And keep data-nosnippet off the body." in res


def test_strip_em_dashes_preserves_bullets_hyphens_and_en_dashes():
    txt = (
        "Add data-nosnippet — not nosnippet — to the banner.\n"
        "- Bullet one (2027–29)\n"
        "* Bullet two\n"
        "• Bullet three\n"
        "— Leading dash bullet\n"
        "Keep this line clean —."
    )
    res = aw_app._strip_em_dashes(txt)
    assert "\u2014" not in res
    assert "data-nosnippet, not nosnippet, to the banner." in res
    assert "- Bullet one (2027–29)" in res
    assert "* Bullet two" in res
    assert "• Bullet three" in res
    assert "- Leading dash bullet" in res
    assert "Keep this line clean." in res

