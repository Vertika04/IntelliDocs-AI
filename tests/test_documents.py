import io
import unittest

from tests.helpers import SAMPLE_TEXT, Server


def make_pdf(text: str, pages: int = 1) -> bytes:
    from fpdf import FPDF
    pdf = FPDF()
    pdf.set_font("Helvetica", size=12)
    for i in range(pages):
        pdf.add_page()
        pdf.multi_cell(0, 8, f"Page {i + 1}. " + text)
    return bytes(pdf.output())


def make_docx() -> bytes:
    import docx
    d = docx.Document()
    d.add_heading("Plant Biology", level=1)
    d.add_paragraph(SAMPLE_TEXT)
    d.add_heading("Respiration", level=2)
    d.add_paragraph("Cells release energy from glucose through cellular respiration in the mitochondria of every cell.")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text, t.cell(1, 0).text, t.cell(1, 1).text = "Process", "Site", "Calvin cycle", "Stroma"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def make_pptx() -> bytes:
    from pptx import Presentation
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Photosynthesis"
    s.placeholders[1].text = "Plants convert light energy into chemical energy in chloroplasts."
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


class DocumentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = Server().start()
        cls.a = cls.srv.user("a@example.com")
        cls.b = cls.srv.user("b@example.com")

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()

    def upload(self, client, name, data, ctype="application/octet-stream"):
        return client.post("/documents/upload", files={"file": (name, data, ctype)})

    # ---------------------------------------------------------------- supported formats
    def test_txt_upload_with_indian_language_text(self):
        text = "यह एक परीक्षण दस्तावेज़ है। प्रकाश संश्लेषण एक महत्वपूर्ण प्रक्रिया है।"
        r = self.upload(self.a, "hindi.txt", text.encode("utf-8"))
        self.assertEqual(r.status_code, 201, r.text)
        doc = r.json()
        self.assertEqual(doc["language"], "hi")
        got = self.a.get(f"/documents/{doc['id']}/text").json()["text"]
        self.assertEqual(got, text)

    def test_pdf_extraction_multi_page_with_page_labels(self):
        r = self.upload(self.a, "bio.pdf", make_pdf(SAMPLE_TEXT, pages=3))
        self.assertEqual(r.status_code, 201, r.text)
        doc = r.json()
        self.assertEqual(doc["page_count"], 3)
        self.assertEqual(doc["content_type"], "pdf")
        text = self.a.get(f"/documents/{doc['id']}/text").json()["text"]
        for n in (1, 2, 3):
            self.assertIn(f"Page {n}.", text)
        self.assertIn("Chlorophyll", text)

    def test_docx_headings_and_tables(self):
        r = self.upload(self.a, "bio.docx", make_docx())
        self.assertEqual(r.status_code, 201, r.text)
        text = self.a.get(f"/documents/{r.json()['id']}/text").json()["text"]
        self.assertIn("## Plant Biology", text)
        self.assertIn("Calvin cycle | Stroma", text)

    def test_pptx_slides(self):
        r = self.upload(self.a, "deck.pptx", make_pptx())
        self.assertEqual(r.status_code, 201, r.text)
        text = self.a.get(f"/documents/{r.json()['id']}/text").json()["text"]
        self.assertIn("Photosynthesis", text)
        self.assertIn("chloroplasts", text)

    # ---------------------------------------------------------------- invalid input
    def test_invalid_files_are_rejected_with_clear_messages(self):
        cases = {
            "empty.txt": (b"", "empty"),
            "malware.exe": (b"MZ\x90\x00", "Unsupported"),
            "noext": (b"hello", "Unsupported"),
            "fake.pdf": (b"this is not a pdf at all", "not a valid PDF"),
            "broken.pdf": (b"%PDF-1.4\n1 0 obj\n<< /Broken", ""),
            "fake.docx": (b"not a zip", "corrupted"),
            "old.docx": (b"\xd0\xcf\x11\xe0" + b"\x00" * 100, "password-protected"),
            "binary.txt": (b"\x00\x01\x02\x03" * 100, "binary"),
        }
        for name, (data, fragment) in cases.items():
            r = self.upload(self.a, name, data)
            self.assertEqual(r.status_code, 422, f"{name}: {r.text}")
            self.assertIn(fragment.lower(), r.json()["detail"].lower(), name)

    def test_oversized_file_rejected(self):
        r = self.upload(self.a, "big.txt", b"a" * (2 * 1024 * 1024))  # limit is 1 MB in tests
        self.assertEqual(r.status_code, 413)

    def test_password_protected_pdf(self):
        from pypdf import PdfReader, PdfWriter
        writer = PdfWriter()
        for page in PdfReader(io.BytesIO(make_pdf("secret"))).pages:
            writer.add_page(page)
        try:
            writer.encrypt("pw123", algorithm="RC4-128")
        except Exception as exc:  # pragma: no cover - crypto backend missing
            self.skipTest(f"pypdf cannot encrypt here: {exc}")
        buf = io.BytesIO()
        writer.write(buf)
        r = self.upload(self.a, "locked.pdf", buf.getvalue())
        self.assertEqual(r.status_code, 422)
        self.assertIn("password", r.json()["detail"].lower())

    def test_scanned_pdf_ocr_or_clear_message(self):
        from fpdf import FPDF
        from PIL import Image, ImageDraw, ImageFont
        img = Image.new("RGB", (1200, 300), "white")
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.load_default(size=90)
        except TypeError:
            self.skipTest("Pillow too old for scalable default font")
        draw.text((30, 80), "Photosynthesis", fill="black", font=font)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        buf.seek(0)
        pdf = FPDF()
        pdf.add_page()
        pdf.image(buf, x=10, y=20, w=190)
        r = self.upload(self.a, "scan.pdf", bytes(pdf.output()))
        if r.status_code == 201:
            self.assertEqual(r.json()["ocr_used"], 1)
            self.assertIn("photosynthesis", self.a.get(f"/documents/{r.json()['id']}/text").json()["text"].lower())
        else:
            self.assertEqual(r.status_code, 422)
            self.assertIn("scanned", r.json()["detail"].lower())

    # ---------------------------------------------------------------- text input
    def test_pasted_text_validation_and_listing_search(self):
        self.assertEqual(self.a.post("/documents/text", json={"title": "x", "text": "short"}).status_code, 422)
        doc = self.a.add_text(title="Unique Quokka Title")
        found = self.a.get("/documents", params={"q": "quokka"}).json()
        self.assertEqual([d["id"] for d in found], [doc["id"]])
        self.assertEqual(self.a.get("/documents", params={"q": "%"}).json(), [])  # LIKE wildcards are escaped
        self.assertTrue(all(d["source_type"] == "text" for d in self.a.get("/documents", params={"source_type": "text"}).json()))

    # ---------------------------------------------------------------- URLs
    def test_url_ssrf_protection(self):
        for url in ["http://127.0.0.1/", "http://localhost:8000/", "http://169.254.169.254/latest/meta-data/",
                    "http://10.0.0.5/admin", "http://[::1]/", "file:///etc/passwd", "ftp://example.com/x",
                    "http://user:pw@example.com/", "http://192.168.1.1/", "http://example.com:22/"]:
            r = self.a.post("/documents/url", json={"url": url})
            self.assertEqual(r.status_code, 422, url)
        self.assertEqual(self.a.get("/documents", params={"source_type": "url"}).json(), [])

    def test_youtube_link_validation(self):
        for url in ["https://example.com/watch?v=dQw4w9WgXcQ", "not a url", "https://www.youtube.com/watch?v=short"]:
            r = self.a.post("/documents/youtube", json={"url": url})
            self.assertEqual(r.status_code, 422, url)
            self.assertIn("YouTube", r.json()["detail"])

    # ---------------------------------------------------------------- isolation
    def test_users_cannot_touch_each_others_data(self):
        doc = self.a.add_text(title="Private A")
        did = doc["id"]
        summary = self.a.post("/summaries", json={"document_id": did, "mode": "short"}).json()
        quiz = self.a.post("/quizzes", json={"document_id": did, "qtype": "mcq", "count": 2}).json()
        cards = self.a.post("/flashcards/generate", json={"document_id": did, "count": 3}).json()
        trans = self.a.post("/translate", json={"source": "document", "document_id": did, "target_lang": "hi"}).json()
        self.a.post("/chat", json={"document_id": did, "question": "What is chlorophyll?"})
        attempt = self.a.post(f"/quizzes/{quiz['id']}/submit", json={"answers": {}}).json()

        b = self.b
        self.assertNotIn(did, [d["id"] for d in b.get("/documents").json()])
        probes = [
            ("GET", f"/documents/{did}"), ("GET", f"/documents/{did}/text"), ("DELETE", f"/documents/{did}"),
            ("GET", f"/summaries/{summary['id']}"), ("DELETE", f"/summaries/{summary['id']}"),
            ("GET", f"/quizzes/{quiz['id']}"), ("POST", f"/quizzes/{quiz['id']}/submit"), ("GET", f"/quizzes/{quiz['id']}/attempts"),
            ("GET", f"/quizzes/attempts/{attempt['attempt_id']}"), ("DELETE", f"/quizzes/{quiz['id']}"),
            ("GET", f"/flashcards/sets/{cards['id']}"), ("DELETE", f"/flashcards/sets/{cards['id']}"),
            ("PATCH", f"/flashcards/cards/{cards['cards'][0]['id']}"), ("GET", f"/translations/{trans['id']}"),
            ("GET", f"/chat/{did}"), ("DELETE", f"/chat/{did}"),
            ("GET", f"/export/summary/{summary['id']}"), ("GET", f"/export/document/{did}"), ("GET", f"/export/quiz/{quiz['id']}"),
            ("GET", f"/export/flashcards/{cards['id']}"), ("GET", f"/export/translation/{trans['id']}"), ("GET", f"/export/chat/{did}"),
        ]
        for method, path in probes:
            kwargs = {"json": {"status": "known"}} if method == "PATCH" else {"json": {"answers": {}}} if method == "POST" else {}
            r = b.req(method, path, **kwargs)
            self.assertEqual(r.status_code, 404, f"{method} {path} -> {r.status_code} {r.text[:100]}")
        for body, path in [({"document_id": did, "mode": "short"}, "/summaries"), ({"document_id": did}, "/quizzes"),
                           ({"document_id": did}, "/flashcards/generate"), ({"document_id": did, "question": "hi"}, "/chat"),
                           ({"source": "document", "document_id": did, "target_lang": "hi"}, "/translate")]:
            self.assertEqual(b.post(path, json=body).status_code, 404, path)
        self.assertEqual(b.get("/history").json()["summaries"], [])
        self.assertEqual(b.get("/stats").json()["documents"], len([d for d in b.get("/documents").json()]))
        # and the owner still has everything
        self.assertEqual(self.a.get(f"/documents/{did}").status_code, 200)

    def test_delete_removes_files_and_related_rows(self):
        import sqlite3
        from backend.config import get_settings
        doc = self.a.add_text(title="To delete")
        did = doc["id"]
        self.a.post("/summaries", json={"document_id": did, "mode": "short"})
        self.a.post("/chat", json={"document_id": did, "question": "chlorophyll?"})  # builds the vector index on disk
        conn = sqlite3.connect(get_settings().db_path)
        folder, uid = conn.execute("SELECT folder, user_id FROM documents WHERE id = ?", (did,)).fetchone()
        conn.close()
        path = get_settings().users_dir / str(uid) / "docs" / folder
        self.assertTrue((path / "segments.json").exists())
        self.assertTrue((path / "index" / "chunks.json").exists())
        self.assertEqual(self.a.delete(f"/documents/{did}").status_code, 200)
        self.assertFalse(path.exists())
        self.assertEqual(self.a.get(f"/documents/{did}").status_code, 404)
        self.assertEqual(self.a.get("/summaries", params={"document_id": did}).json(), [])
        self.assertEqual(self.a.get(f"/chat/{did}").status_code, 404)


if __name__ == "__main__":
    unittest.main()
