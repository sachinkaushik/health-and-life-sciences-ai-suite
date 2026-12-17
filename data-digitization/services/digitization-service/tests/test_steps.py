# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""The pure steps of the pipeline: comparing readings, linking to a sample, lab tags, uploads."""

import io

import pytest
from PIL import Image

from app import compare, config, documents, samples, tags


def _image(image_format: str = "PNG") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (64, 48), "white").save(out, format=image_format)
    return out.getvalue()


class TestCompare:
    def test_same_words_agree_whatever_the_case_and_punctuation(self) -> None:
        result = compare.compare("S-12 looks cloudy", "S-12 Looks cloudy.")
        assert result["agreement"] == 1.0
        assert [s["same"] for s in result["segments"]] == [True]

    def test_a_word_read_differently_is_its_own_segment(self) -> None:
        result = compare.compare("S-1Z looks cloudy", "S-12 looks cloudy")
        assert result["segments"][0] == {"same": False, "ocr": "S-1Z", "vision": "S-12"}
        assert result["segments"][1] == {"same": True, "ocr": "looks cloudy", "vision": "looks cloudy"}
        assert 0 < result["agreement"] < 1

    def test_the_segments_rebuild_both_readings(self) -> None:
        ocr_text, vision_text = "sample S-12 slight yelow tint", "S-12 looks cloudy, slight yellow tint"
        segments = compare.compare(ocr_text, vision_text)["segments"]
        assert " ".join(s["ocr"] for s in segments if s["ocr"]) == ocr_text
        assert " ".join(s["vision"] for s in segments if s["vision"]) == vision_text


class TestSamples:
    def test_the_id_written_in_the_note_is_proposed(self) -> None:
        assert samples.resolve("S-12 looks cloudy, slight yellow tint") == {"sample_id": "S-12", "suggestions": []}

    @pytest.mark.parametrize("written", ["s12 looks cloudy", "Sample S 12 looks cloudy", "(S-12): cloudy"])
    def test_spacing_case_and_punctuation_do_not_matter(self, written: str) -> None:
        assert samples.resolve(written)["sample_id"] == "S-12"

    def test_a_misread_id_is_kept_as_written_with_the_nearest_valid_ids(self) -> None:
        result = samples.resolve("S-1Z looks cloudy")
        assert result["sample_id"] == "S-1Z"
        assert "S-12" in result["suggestions"]
        assert samples.find(result["sample_id"]) is None

    def test_a_number_alone_is_not_taken_for_an_id(self) -> None:
        assert samples.resolve("added 12 mL at pH 7, looks cloudy") == {"sample_id": None, "suggestions": []}

    def test_the_sample_picked_by_the_person_wins(self) -> None:
        assert samples.resolve("S-12 next to S-13", hint="s-13") == {"sample_id": "S-13", "suggestions": ["S-12"]}

    def test_the_batch_comes_from_the_registry(self) -> None:
        sample = samples.find("s 12")
        assert sample is not None and sample.batch_id == "B-7"


class TestTags:
    def test_only_the_vocabulary_is_kept(self) -> None:
        reply = 'Here you go: {"Appearance": "Turbid", "colour": "yellow", "mood": "great", "foam": "purple"}'
        assert tags.parse(reply) == {"appearance": "turbid", "colour": "yellow"}

    def test_a_reply_without_json_gives_no_tags(self) -> None:
        assert tags.parse("I cannot tell.") == {}

    def test_the_model_can_always_answer_not_stated_and_that_is_never_a_tag(self) -> None:
        schema = tags.schema()
        assert schema["required"] == list(tags.vocabulary())
        assert all(tags.NOT_STATED in choice["enum"] for choice in schema["properties"].values())
        assert tags.parse('{"appearance": "turbid", "deviation": "not stated"}') == {"appearance": "turbid"}
        with pytest.raises(tags.InvalidTags):
            tags.validate({"deviation": tags.NOT_STATED}, strict=True)

    def test_a_reviewer_cannot_save_a_tag_outside_the_vocabulary(self) -> None:
        with pytest.raises(tags.InvalidTags):
            tags.validate({"appearance": "sparkly"}, strict=True)

    def test_the_prompt_lists_every_category(self) -> None:
        prompt = tags.system_prompt()
        assert all(category in prompt for category in tags.vocabulary())


class TestUploads:
    def test_the_content_decides_the_type_not_the_name(self) -> None:
        source = documents.inspect("../../etc/note.jpg", _image("PNG"))
        assert (source.kind, source.extension, source.media_type) == ("image", ".png", "image/png")
        assert source.name == "note.jpg"

    def test_a_file_that_is_not_what_its_name_says_is_refused(self) -> None:
        with pytest.raises(documents.Rejected):
            documents.inspect("note.png", b"<script>alert(1)</script>")
        with pytest.raises(documents.Rejected):
            documents.inspect("note.wav", b"not audio at all")

    def test_other_file_types_are_refused(self) -> None:
        with pytest.raises(documents.Rejected):
            documents.inspect("note.svg", b"<svg/>")

    def test_a_voice_note_is_recognised_by_its_container(self) -> None:
        source = documents.inspect("voice.webm", b"\x1a\x45\xdf\xa3" + b"\0" * 32)
        assert (source.kind, source.media_type) == ("audio", "audio/webm")

    def test_a_scanned_pdf_becomes_page_images(self) -> None:
        out = io.BytesIO()
        Image.new("RGB", (200, 300), "white").save(out, format="PDF")
        source = documents.inspect("scan.pdf", out.getvalue())
        assert (source.kind, source.pages) == ("pdf", 1)
        pages = documents.render("pdf", out.getvalue())
        assert len(pages) == 1 and max(pages[0].size) <= config.PAGE_MAX_SIDE

    def test_a_pdf_with_too_many_pages_is_refused(self, monkeypatch: pytest.MonkeyPatch) -> None:
        out = io.BytesIO()
        page = Image.new("RGB", (50, 50), "white")
        page.save(out, format="PDF", save_all=True, append_images=[page, page])
        monkeypatch.setattr(config, "MAX_PAGES", 2)
        with pytest.raises(documents.Rejected, match="3 pages"):
            documents.inspect("scan.pdf", out.getvalue())
