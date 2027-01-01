import csv
import io
import unittest

from tests.helpers import SAMPLE_TEXT, Server

LONG_TEXT = "\n\n".join(
    f"Chapter {i}\n\n" + " ".join(f"Section {i} sentence {j} explains topic number {i} in some detail for the reader." for j in range(40))
    for i in range(1, 9)
)


class FeatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = Server().start()
        cls.c = cls.srv.user("features@example.com")
        cls.doc = cls.c.add_text()
        cls.fake = cls.srv.fake

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()

    def setUp(self):
        self.fake.calls.clear()
        self.fake.fail_embed = False
        self.fake.translate_output = "यह एक परीक्षण अनुवाद है।"

    # ------------------------------------------------------------------ summaries
    def test_every_summary_mode_works_and_is_cached(self):
        for mode in ["short", "medium", "detailed", "bullets", "sections", "definitions", "takeaways", "terms", "topics"]:
            r = self.c.post("/summaries", json={"document_id": self.doc["id"], "mode": mode})
            self.assertEqual(r.status_code, 200, (mode, r.text))
            self.assertTrue(r.json()["content"].startswith("SUMMARY") or r.json()["content"].startswith("###"), mode)
        self.fake.calls.clear()
        again = self.c.post("/summaries", json={"document_id": self.doc["id"], "mode": "short"}).json()
        self.assertTrue(again["cached"])
        self.assertEqual(self.fake.calls, [])  # cached: the model was not called
        regen = self.c.post("/summaries", json={"document_id": self.doc["id"], "mode": "short", "regenerate": True}).json()
        self.assertFalse(regen["cached"])
        self.assertNotEqual(regen["id"], again["id"])
        self.assertEqual(self.c.post("/summaries", json={"document_id": self.doc["id"], "mode": "bogus"}).status_code, 422)

    def test_long_document_uses_map_reduce_over_all_chunks(self):
        doc = self.c.add_text(LONG_TEXT, "Long doc")
        self.fake.calls.clear()
        r = self.c.post("/summaries", json={"document_id": doc["id"], "mode": "medium"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertGreater(len(self.fake.calls), 3)  # several map calls + final reduce
        seen = "\n".join(call["user"] for call in self.fake.calls[:-1])
        self.assertIn("Section 1 sentence 0", seen)
        self.assertIn("Section 8 sentence 39", seen)  # the END of the document was processed, not just the start
        for call in self.fake.calls:
            self.assertLess(len(call["user"]), 9000)

    def test_section_summary_detects_chapters(self):
        doc = self.c.add_text(LONG_TEXT, "Chapters")
        r = self.c.post("/summaries", json={"document_id": doc["id"], "mode": "sections"}).json()
        self.assertGreaterEqual(r["content"].count("### Chapter"), 8)

    # ------------------------------------------------------------------ translation
    def test_language_list_has_20_languages_with_tiers(self):
        langs = self.c.get("/languages").json()["languages"]
        self.assertEqual(len(langs), 20)
        names = {l["name"] for l in langs}
        for n in ["Hindi", "English", "Bengali", "Telugu", "Marathi", "Tamil", "Urdu", "Gujarati", "Kannada", "Malayalam", "Odia",
                  "Punjabi", "Assamese", "Sanskrit", "Kashmiri", "Konkani", "Manipuri (Meitei)", "Bodo", "Dogri", "Santali"]:
            self.assertIn(n, names)
        self.assertEqual({l["tier"] for l in langs}, {"supported", "limited", "experimental"})

    def test_translation_of_document_and_summary_is_saved(self):
        r = self.c.post("/translate", json={"source": "document", "document_id": self.doc["id"], "target_lang": "hi"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["source_lang"], "en")
        self.assertEqual(body["warnings"], [])
        summ = self.c.post("/summaries", json={"document_id": self.doc["id"], "mode": "short"}).json()
        r2 = self.c.post("/translate", json={"source": "summary", "summary_id": summ["id"], "target_lang": "hi"})
        self.assertEqual(r2.status_code, 200)
        listed = self.c.get("/translations", params={"document_id": self.doc["id"]}).json()
        self.assertGreaterEqual(len(listed), 2)

    def test_translation_covers_whole_long_text_in_chunks(self):
        doc = self.c.add_text(LONG_TEXT, "Long translate")
        self.fake.calls.clear()
        r = self.c.post("/translate", json={"source": "document", "document_id": doc["id"], "target_lang": "ta"})
        self.assertEqual(r.status_code, 200)
        chunks = [c for c in self.fake.calls if c["task"] == "translate"]
        self.assertGreater(len(chunks), 3)
        self.assertIn("Section 8 sentence 39", "".join(c["user"] for c in chunks))
        self.assertEqual(r.json()["content"].count("यह एक परीक्षण अनुवाद है।"), len(chunks))

    def test_experimental_language_requires_acknowledgement(self):
        body = {"source": "text", "text": SAMPLE_TEXT, "target_lang": "sat"}
        blocked = self.c.post("/translate", json=body)
        self.assertEqual(blocked.status_code, 409)
        self.assertIn("experimental", blocked.json()["detail"])
        self.assertFalse([c for c in self.fake.calls if c["task"] == "translate"])  # model never called
        self.fake.translate_output = "ᱱᱚᱶᱟ ᱥᱟᱱᱛᱟᱲᱤ ᱯᱟᱲᱦᱟᱣ"
        ok = self.c.post("/translate", json={**body, "accept_limitations": True})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertTrue(any("experimental" in w for w in ok.json()["warnings"]))

    def test_untranslated_output_is_flagged(self):
        self.fake.translate_output = "This is still English and was not translated at all by the model."
        r = self.c.post("/translate", json={"source": "text", "text": SAMPLE_TEXT, "target_lang": "bn"}).json()
        self.assertTrue(any("do not appear to be written in Bengali" in w for w in r["warnings"]), r["warnings"])

    def test_translation_input_errors(self):
        post = lambda **kw: self.c.post("/translate", json=kw)  # noqa: E731
        self.assertEqual(post(source="text", text=SAMPLE_TEXT, target_lang="en", source_lang="en").status_code, 422)
        self.assertEqual(post(source="text", text=SAMPLE_TEXT, target_lang="xx").status_code, 422)
        self.assertEqual(post(source="text", text="  ", target_lang="hi").status_code, 422)
        self.assertEqual(post(source="document", target_lang="hi").status_code, 422)

    # ------------------------------------------------------------------ chat / RAG
    def test_chat_answers_with_sources_history_and_clear(self):
        r = self.c.post("/chat", json={"document_id": self.doc["id"], "question": "What does the Calvin cycle use?"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["retrieval"], "dense")
        self.assertTrue(body["sources"])
        self.assertIn("Calvin", body["sources"][0]["excerpt"])  # the relevant chunk was retrieved
        self.assertIn("[1]", body["answer"])
        self.c.post("/chat", json={"document_id": self.doc["id"], "question": "and why?"})  # short follow-up
        hist = self.c.get(f"/chat/{self.doc['id']}").json()
        self.assertEqual([m["role"] for m in hist][-4:], ["user", "assistant", "user", "assistant"])
        self.assertEqual(self.c.delete(f"/chat/{self.doc['id']}").status_code, 200)
        self.assertEqual(self.c.get(f"/chat/{self.doc['id']}").json(), [])

    def test_chat_retrieves_the_right_part_of_a_long_document(self):
        text = "\n\n".join(f"Topic {i} paragraph. " + ("filler words about nothing special. " * 25) for i in range(30))
        text += "\n\nThe zebrafish genome was sequenced in 2013 by the Sanger Institute."
        doc = self.c.add_text(text, "Needle")
        r = self.c.post("/chat", json={"document_id": doc["id"], "question": "Who sequenced the zebrafish genome?"}).json()
        self.assertIn("zebrafish", r["sources"][0]["excerpt"])

    def test_chat_falls_back_to_keyword_retrieval_when_embeddings_fail(self):
        self.fake.fail_embed = True
        doc = self.c.add_text(SAMPLE_TEXT + " Unique marker word: xylophone.", "Keyword doc")
        r = self.c.post("/chat", json={"document_id": doc["id"], "question": "xylophone"}).json()
        self.assertEqual(r["retrieval"], "keyword")
        self.assertIn("xylophone", r["sources"][0]["excerpt"])

    def test_chat_language_instruction_and_warning(self):
        self.c.post("/chat", json={"document_id": self.doc["id"], "question": "What is chlorophyll?", "language": "ta"})
        self.assertIn("Tamil", self.fake.calls[-1]["system"])
        r = self.c.post("/chat", json={"document_id": self.doc["id"], "question": "What is chlorophyll?", "language": "sat"}).json()
        self.assertIn("unreliable", r["warning"])

    # ------------------------------------------------------------------ quizzes
    def test_quiz_generation_all_types_and_grounding(self):
        for qtype in ["mcq", "tf", "fill", "short", "mixed"]:
            r = self.c.post("/quizzes", json={"document_id": self.doc["id"], "qtype": qtype, "count": 4, "difficulty": "medium"})
            self.assertEqual(r.status_code, 201, (qtype, r.text))
            qs = r.json()["questions"]
            self.assertTrue(qs, qtype)
            for q in qs:
                self.assertNotIn("answer", q)  # answers are never sent to the learner before submission
                self.assertNotIn("evidence", q)
                self.assertNotIn("Paris", q["question"])  # hallucinated question was discarded
            if qtype == "mixed":
                self.assertGreaterEqual(len({q["type"] for q in qs}), 3)
        self.assertTrue(any("discarded" in w for w in r.json()["warnings"]))

    def test_quiz_scoring_retake_and_attempt_history(self):
        quiz = self.c.post("/quizzes", json={"document_id": self.doc["id"], "qtype": "mcq", "count": 4}).json()
        self.assertEqual(len(quiz["questions"]), 4)
        # find the right answers by exporting the quiz (the exporter includes answers)
        export = self.c.get(f"/export/quiz/{quiz['id']}", params={"answers": "true"}).text
        self.assertIn("Answer:", export)
        # answer everything wrong (option index -1 is invalid) -> 0 points
        wrong = self.c.post(f"/quizzes/{quiz['id']}/submit", json={"answers": {q["id"]: 99 for q in quiz["questions"]}}).json()
        self.assertEqual((wrong["score"], wrong["total"], wrong["percentage"]), (0, 4, 0.0))
        # brute-force the correct option per question using the grader through repeated attempts
        correct = {}
        for q in quiz["questions"]:
            for opt in range(4):
                res = self.c.post(f"/quizzes/{quiz['id']}/submit", json={"answers": {q["id"]: opt}}).json()
                hit = [x for x in res["results"] if x["id"] == q["id"]][0]
                if hit["correct"]:
                    correct[q["id"]] = opt
        self.assertEqual(len(correct), 4)
        perfect = self.c.post(f"/quizzes/{quiz['id']}/submit", json={"answers": correct}).json()
        self.assertEqual((perfect["score"], perfect["percentage"]), (4, 100.0))
        half = self.c.post(f"/quizzes/{quiz['id']}/submit", json={"answers": dict(list(correct.items())[:2])}).json()
        self.assertEqual((half["score"], half["percentage"]), (2, 50.0))
        self.assertTrue(all(r["explanation"] and r["evidence"] for r in perfect["results"]))
        attempts = self.c.get(f"/quizzes/{quiz['id']}/attempts").json()
        self.assertGreaterEqual(len(attempts), 3)
        detail = self.c.get(f"/quizzes/attempts/{perfect['attempt_id']}").json()
        self.assertEqual(detail["score"], 4)

    def test_quiz_topic_and_validation(self):
        r = self.c.post("/quizzes", json={"document_id": self.doc["id"], "qtype": "tf", "count": 3, "topic": "Calvin cycle"})
        self.assertEqual(r.status_code, 201, r.text)
        self.assertEqual(self.c.post("/quizzes", json={"document_id": self.doc["id"], "count": 99}).status_code, 422)
        self.assertEqual(self.c.post("/quizzes", json={"document_id": self.doc["id"], "qtype": "essay"}).status_code, 422)
        self.fake.fail_embed = True  # keyword retrieval can truly find nothing
        doc = self.c.add_text(SAMPLE_TEXT, "Topic miss")
        miss = self.c.post("/quizzes", json={"document_id": doc["id"], "topic": "qqqqzzzz"})
        self.assertEqual(miss.status_code, 502)
        self.assertIn("matches the topic", miss.json()["detail"])

    # ------------------------------------------------------------------ flashcards
    def test_flashcards_generate_mark_and_export(self):
        r = self.c.post("/flashcards/generate", json={"document_id": self.doc["id"], "count": 5})
        self.assertEqual(r.status_code, 201, r.text)
        s = r.json()
        self.assertGreaterEqual(len(s["cards"]), 3)
        self.assertTrue(all(c["status"] == "new" and c["front"] and c["back"] for c in s["cards"]))
        cid = s["cards"][0]["id"]
        self.assertEqual(self.c.patch(f"/flashcards/cards/{cid}", json={"status": "known"}).status_code, 200)
        self.assertEqual(self.c.patch(f"/flashcards/cards/{cid}", json={"status": "bogus"}).status_code, 422)
        reopened = self.c.get(f"/flashcards/sets/{s['id']}").json()
        self.assertEqual(reopened["known"], 1)
        csv_resp = self.c.get(f"/export/flashcards/{s['id']}", params={"format": "csv"})
        rows = list(csv.reader(io.StringIO(csv_resp.content.decode("utf-8-sig"))))
        self.assertEqual(rows[0], ["front", "back", "topic", "status"])
        self.assertEqual(len(rows) - 1, len(s["cards"]))
        txt = self.c.get(f"/export/flashcards/{s['id']}").text
        self.assertIn("FRONT:", txt)

    # ------------------------------------------------------------------ exports / history / stats
    def test_exports_txt_pdf_and_unicode(self):
        summ = self.c.post("/summaries", json={"document_id": self.doc["id"], "mode": "bullets"}).json()
        txt = self.c.get(f"/export/summary/{summ['id']}")
        self.assertEqual(txt.status_code, 200)
        self.assertIn("attachment", txt.headers["content-disposition"])
        self.assertIn("SUMMARY", txt.text)
        pdf = self.c.get(f"/export/summary/{summ['id']}", params={"format": "pdf"})
        self.assertEqual(pdf.status_code, 200, pdf.text)
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        doc_txt = self.c.get(f"/export/document/{self.doc['id']}")
        self.assertIn("Chlorophyll", doc_txt.text)
        hindi = self.c.post("/translate", json={"source": "text", "text": SAMPLE_TEXT, "target_lang": "hi"}).json()
        t = self.c.get(f"/export/translation/{hindi['id']}")
        self.assertIn("यह एक परीक्षण अनुवाद है।", t.content.decode("utf-8"))  # Indian-language text survives TXT export
        p = self.c.get(f"/export/translation/{hindi['id']}", params={"format": "pdf"})
        self.assertIn(p.status_code, (200, 422))  # PDF needs a Devanagari font; otherwise a clear message
        if p.status_code == 422:
            self.assertIn("font", p.json()["detail"].lower())
        self.c.post("/chat", json={"document_id": self.doc["id"], "question": "What is chlorophyll?"})
        self.assertIn("IntelliDocs AI:", self.c.get(f"/export/chat/{self.doc['id']}").text)
        self.assertEqual(self.c.get("/export/nothing/1").status_code, 404)

    def test_history_and_stats(self):
        h = self.c.get("/history").json()
        self.assertEqual(set(h), {"summaries", "translations", "chats", "quiz_attempts", "flashcard_sets"})
        st = self.c.get("/stats").json()
        self.assertGreater(st["documents"], 0)
        self.assertGreater(st["summaries"], 0)
        self.assertTrue(st["recent_documents"])
        self.assertTrue(all(a["kind"] != "login" for a in st["recent_activity"]))

    def test_model_unavailable_gives_clear_503(self):
        from backend.services import llm

        def boom(*a, **k):
            raise llm.LLMUnavailable("Cannot reach Ollama")
        original = llm.chat
        llm.chat = boom
        try:
            r = self.c.post("/summaries", json={"document_id": self.doc["id"], "mode": "terms", "regenerate": True})
        finally:
            llm.chat = original
        self.assertEqual(r.status_code, 503)
        self.assertIn("Ollama", r.json()["detail"])


if __name__ == "__main__":
    unittest.main()
