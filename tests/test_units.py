import unittest

from backend import security
from backend.services import chunking, grading, languages, llm, sections, study
from backend.services.ingestion import safe_url, web, youtube
from backend.services.ingestion.common import IngestionError


class SecurityTests(unittest.TestCase):
    def test_hash_and_verify(self):
        h = security.hash_password("Passw0rdX")
        self.assertNotIn("Passw0rdX", h)
        self.assertTrue(security.verify_password("Passw0rdX", h))
        self.assertFalse(security.verify_password("passw0rdx", h))
        self.assertNotEqual(h, security.hash_password("Passw0rdX"))  # salted
        self.assertTrue(security.verify_password("x" * 200, security.hash_password("x" * 200)))  # >72 bytes ok

    def test_password_rules(self):
        self.assertEqual(security.validate_password("Abcdef12"), [])
        self.assertEqual(len(security.validate_password("abc")), 3)
        self.assertFalse(security.validate_email("a@b"))
        self.assertTrue(security.validate_email("a.b+c@mail.example.co"))


class TextTests(unittest.TestCase):
    def test_split_text_respects_limit_and_loses_nothing(self):
        text = "\n\n".join("Sentence number %d is here. " % i * 30 for i in range(20)) + "x" * 5000
        chunks = chunking.split_text(text, 1000)
        self.assertTrue(all(len(c) <= 1000 for c in chunks))
        self.assertEqual("".join(text.split()), "".join("".join(chunks).split()))

    def test_chunk_segments_keep_labels(self):
        segs = [{"label": f"p.{i}", "text": "word " * 100} for i in range(1, 6)]
        chunks = chunking.chunk_segments(segs, 1000, ranges=True)
        self.assertEqual(chunks[0]["label"].split(" – ")[0], "p.1")
        self.assertIn("p.5", chunks[-1]["label"])

    def test_sections(self):
        segs = [{"label": "p.1", "text": "Chapter 1\n" + "alpha " * 200 + "\nChapter 2\n" + "beta " * 200}]
        secs = sections.split_sections(segs)
        self.assertEqual([s["title"] for s in secs], ["Chapter 1", "Chapter 2"])

    def test_json_parsing(self):
        self.assertEqual(llm.parse_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(llm.parse_json('Sure! {"a": [1,2]} hope that helps'), {"a": [1, 2]})
        self.assertIsNone(llm.parse_json("no json"))

    def test_grounding(self):
        ctx = "The mitochondria is the powerhouse of the cell."
        self.assertTrue(study.grounded("mitochondria is the powerhouse", ctx))
        self.assertFalse(study.grounded("Paris is the capital of France", ctx))


class GradingTests(unittest.TestCase):
    def test_all_question_types(self):
        q = {"id": "q1", "type": "mcq", "question": "?", "options": ["a", "b", "c", "d"], "answer": 2}
        self.assertTrue(grading.grade_question(q, 2)["correct"])
        self.assertTrue(grading.grade_question(q, "2")["correct"])
        self.assertFalse(grading.grade_question(q, 1)["correct"])
        self.assertFalse(grading.grade_question(q, None)["correct"])
        tf = {"id": "q2", "type": "tf", "question": "?", "answer": False}
        self.assertTrue(grading.grade_question(tf, False)["correct"])
        self.assertFalse(grading.grade_question(tf, True)["correct"])
        fill = {"id": "q3", "type": "fill", "question": "_", "answer": "Chlorophyll", "accepted": ["chlorophyl a"]}
        self.assertTrue(grading.grade_question(fill, " chlorophyll. ")["correct"])
        self.assertTrue(grading.grade_question(fill, "Chlorophyl")["correct"])  # small typo
        self.assertFalse(grading.grade_question(fill, "Carotene")["correct"])
        short = {"id": "q4", "type": "short", "question": "?", "answer": "Plants convert light energy into chemical energy"}
        g = grading.grade_question(short, "they turn light energy to chemical energy")
        self.assertTrue(g["correct"] and g["approximate"])
        self.assertFalse(grading.grade_question(short, "I do not know")["correct"])

    def test_totals(self):
        qs = [{"id": "q1", "type": "tf", "question": "a", "answer": True}, {"id": "q2", "type": "tf", "question": "b", "answer": True}]
        r = grading.grade_quiz(qs, {"q1": True, "q2": False})
        self.assertEqual((r["score"], r["total"], r["percentage"]), (1, 2, 50.0))


class LanguageTests(unittest.TestCase):
    def test_twenty_languages_and_detection(self):
        self.assertEqual(len(languages.LANGUAGES), 20)
        self.assertEqual(languages.detect_language("Hello world")[0], "en")
        self.assertEqual(languages.detect_language("வணக்கம் உலகம்")[0], "ta")
        self.assertEqual(languages.detect_language("ᱥᱟᱱᱛᱟᱲᱤ ᱯᱟᱲᱦᱟᱣ")[0], "sat")
        self.assertIn("shared by", languages.detect_language("नमस्ते दुनिया")[1])


class SafeUrlTests(unittest.TestCase):
    def test_blocked(self):
        for u in ["http://127.0.0.1", "http://localhost", "http://0.0.0.0", "http://[::1]/", "http://169.254.169.254/",
                  "http://10.1.2.3", "http://172.16.0.1", "http://192.168.0.1", "http://100.64.0.1", "gopher://x.com",
                  "http://a@example.com", "http://foo.internal", "https://example.com:6379", "http://2130706433/"]:
            with self.assertRaises(IngestionError, msg=u):
                safe_url.validate_public_url(u)

    def test_public_ip_literal_allowed(self):
        self.assertEqual(safe_url.validate_public_url("http://93.184.216.34/x"), "http://93.184.216.34/x")


class WebExtractTests(unittest.TestCase):
    def test_main_content_only(self):
        html = """<html><head><title>My Page</title></head><body>
        <nav><a href='/'>Home</a><p>Navigation link text that is long enough to count</p></nav>
        <div class='cookie-banner'><p>We use cookies. Accept all cookies to continue browsing this site.</p></div>
        <article><h1>Photosynthesis</h1><p>Photosynthesis is how plants make food from light, water and carbon dioxide in leaves.</p>
        <h2>Light reactions</h2><p>The light reactions happen in the thylakoid membranes and produce ATP and NADPH for later use.</p>
        <ul><li>Chlorophyll absorbs light</li></ul>
        <p>""" + "More detail about the process. " * 20 + """</p></article>
        <footer><p>Copyright 2026 all rights reserved by the publisher of this page</p></footer></body></html>"""
        ex = web.extract_html(html, "https://example.com")
        text = "\n".join(s["text"] for s in ex.segments)
        self.assertEqual(ex.title, "My Page")
        self.assertIn("thylakoid", text)
        self.assertIn("## Light reactions", text)
        self.assertNotIn("cookies", text)
        self.assertNotIn("Copyright", text)
        self.assertNotIn("Navigation link", text)

    def test_empty_js_page(self):
        with self.assertRaises(IngestionError):
            web.extract_html("<html><body><div id='root'></div><script>x</script></body></html>", "https://x.com")


class YoutubeTests(unittest.TestCase):
    def test_ids(self):
        ok = ["https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://youtu.be/dQw4w9WgXcQ?t=5", "youtube.com/shorts/dQw4w9WgXcQ",
              "https://m.youtube.com/watch?v=dQw4w9WgXcQ&list=x", "https://www.youtube.com/embed/dQw4w9WgXcQ"]
        for u in ok:
            self.assertEqual(youtube.parse_video_id(u), "dQw4w9WgXcQ", u)
        for u in ["https://evil.com/watch?v=dQw4w9WgXcQ", "https://www.youtube.com/watch?v=bad", "", "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ"]:
            self.assertIsNone(youtube.parse_video_id(u), u)

    def test_segments_with_timestamps(self):
        items = [(i * 5.0, "caption line number %d with some words" % i) for i in range(60)]
        segs = youtube.build_segments(items, 300)
        self.assertEqual(segs[0]["label"], "00:00")
        self.assertGreater(len(segs), 3)
        self.assertEqual(youtube._stamp(3725), "1:02:05")

    def test_missing_captions_message(self):
        original, orig_meta = youtube.fetch_transcript, youtube.fetch_metadata
        youtube.fetch_metadata = lambda vid: {}

        def disabled(*a, **k):
            raise IngestionError("Captions are disabled for this video, so it cannot be processed.")
        youtube.fetch_transcript = disabled
        try:
            with self.assertRaises(IngestionError) as cm:
                youtube.extract_youtube("https://youtu.be/dQw4w9WgXcQ")
            self.assertIn("disabled", str(cm.exception))
        finally:
            youtube.fetch_transcript, youtube.fetch_metadata = original, orig_meta


class ExportTests(unittest.TestCase):
    def test_csv_injection_neutralised(self):
        from backend.services import exporters
        data = exporters.flashcards_csv([{"front": "=SUM(A1)", "back": "ok", "topic": "t", "status": "new"}]).decode("utf-8-sig")
        self.assertIn("'=SUM(A1)", data)

    def test_pdf_latin_and_missing_glyph_message(self):
        from backend.services import exporters
        try:
            pdf = exporters.text_to_pdf("Title", "# Heading\nHello **world**\n\n" + "word " * 500)
        except exporters.PdfUnavailable:
            self.skipTest("no system font")
        self.assertTrue(pdf.startswith(b"%PDF"))
        try:
            exporters.text_to_pdf("T", "ᱥᱟᱱᱛᱟᱲᱤ")
        except exporters.PdfUnavailable as exc:
            self.assertIn("font", str(exc))


class SmallContextTests(unittest.TestCase):
    """With LLM_NUM_CTX=2048 (8 GB laptops) prompts + answers must still fit, or Ollama cuts the answer off."""

    def setUp(self):
        import os
        from backend.config import get_settings
        self._old = os.environ.get("LLM_NUM_CTX")
        os.environ["LLM_NUM_CTX"] = "2048"
        get_settings.cache_clear()
        self.addCleanup(self._restore)

    def _restore(self):
        import os
        from backend.config import get_settings
        if self._old is None:
            os.environ.pop("LLM_NUM_CTX", None)
        else:
            os.environ["LLM_NUM_CTX"] = self._old
        get_settings.cache_clear()

    def test_translation_chunk_leaves_room_for_longer_indic_output(self):
        size = chunking.translation_chunk_chars(source_non_latin=False, target_non_latin=True)
        # ~0.3 tokens/char in + ~1 token/char out, plus the prompt, must stay inside 2048 tokens
        self.assertLessEqual(size * 1.3 + 350, 2048)
        self.assertLessEqual(chunking.translation_chunk_chars(True, True), size)

    def test_fit_chars_shrinks_with_small_context(self):
        self.assertLess(chunking.fit_chars(6000, out_tokens=700), 6000)
        self.assertGreaterEqual(chunking.fit_chars(6000, out_tokens=700), 300)

    def test_translator_sends_small_pieces_with_instruction_in_user_turn(self):
        from backend.services import translator
        seen = []
        orig = llm.chat

        def fake(messages, **kw):
            seen.append((messages[-1]["content"], kw))
            return "यह एक परीक्षण अनुवाद है और यह काफी लंबा वाक्य है ताकि जांच हो सके।"
        llm.chat = fake
        try:
            text = "\n\n".join(f"This is paragraph number {i} with several simple words in it. " * 6 for i in range(12))
            out, _ = translator.translate(text, "en", "hi")
        finally:
            llm.chat = orig
        self.assertGreater(len(seen), 3)
        for user, kw in seen:
            self.assertIn("Hindi", user.split("\n\n", 1)[0])  # the instruction is repeated in the user turn
            self.assertLessEqual(len(user), 700 + 200)
            self.assertIn("max_tokens", kw)
        self.assertEqual(out.count("यह एक परीक्षण"), len(seen))


if __name__ == "__main__":
    unittest.main()
