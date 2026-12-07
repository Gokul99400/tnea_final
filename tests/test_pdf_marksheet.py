import io
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import pymupdf
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from streamlit.testing.v1 import AppTest

from core import chatbot
from services.pdf_marksheet_service import PDFMarksheetsError, PDFMarksheetsService


APP_PATH = str(Path(__file__).resolve().parent.parent / "frontend" / "app.py")
ROOT_DIR = Path(__file__).resolve().parent.parent
TN_MARKS = (
    "TAMIL NADU HIGHER SECONDARY CERTIFICATE\n"
    "Academic Year: 2024-2025\n"
    "Mathematics: 85/100\n"
    "Physics: 90/100\n"
    "Chemistry: 80/100"
)


def make_pdf(pages, encrypted=False):
    document = pymupdf.open()
    for text in pages:
        page = document.new_page()
        if text:
            page.insert_text((60, 70), text, fontsize=11)
    output = io.BytesIO()
    options = {}
    if encrypted:
        options = {
            "encryption": pymupdf.PDF_ENCRYPT_AES_256,
            "owner_pw": "owner",
            "user_pw": "student",
        }
    document.save(output, **options)
    document.close()
    return output.getvalue()


def make_scanned_pdf(pages_lines=None, blur_radius: float = 0.0):
    if pages_lines is None:
        pages_lines = [["Scanned marksheet"]]
    document = pymupdf.open()
    try:
        font = ImageFont.truetype("arial.ttf", 30)
    except Exception:
        font = ImageFont.load_default()
    for lines in pages_lines:
        image = Image.new("RGB", (1400, 1500), "white")
        draw = ImageDraw.Draw(image)
        y = 80
        for line in lines:
            draw.text((80, y), line, fill="black", font=font)
            y += 65
        if blur_radius > 0:
            image = image.filter(ImageFilter.GaussianBlur(radius=blur_radius))
        image_bytes = io.BytesIO()
        image.save(image_bytes, format="PNG")
        page = document.new_page()
        page.insert_image(page.rect, stream=image_bytes.getvalue())
    output = io.BytesIO()
    document.save(output)
    document.close()
    return output.getvalue()


class PDFMarksheetsServiceTests(unittest.TestCase):
    def setUp(self):
        self.service = PDFMarksheetsService()

    def test_native_pdf_extracts_embedded_marks_without_ocr(self):
        pdf = make_pdf([TN_MARKS])
        with patch.object(self.service, "extract_with_ocr", side_effect=AssertionError("OCR should not run")):
            result = self.service.extract_marksheet(pdf)
        self.assertEqual(result["extraction_method"], "native_text")
        self.assertEqual(result["board"], "Tamil Nadu State Board")
        self.assertEqual(result["subjects"]["mathematics"]["obtained_marks"], 85)
        self.assertEqual(result["subjects"]["physics"]["obtained_marks"], 90)
        self.assertEqual(result["subjects"]["chemistry"]["obtained_marks"], 80)

    def test_scanned_pdf_falls_back_to_ocr(self):
        pdf = make_scanned_pdf()
        ocr_pages = [{
            "page": 1,
            "text": "TAMIL NADU STATE BOARD\nMathematics: 85/100\nPhysics: 90/100\nChemistry: 80/100",
        }]
        with patch.object(self.service, "extract_with_ocr", return_value=ocr_pages) as ocr:
            result = self.service.extract_marksheet(pdf)
        ocr.assert_called_once_with(pdf, [1])
        self.assertEqual(result["extraction_method"], "OCR")
        self.assertEqual(result["subjects"]["mathematics"]["obtained_marks"], 85)

    def test_native_page_text_preserves_one_based_page_numbers(self):
        pages = self.service.extract_pdf_page_text(make_pdf(["First page text", "Second page text"]))
        self.assertEqual([page["page"] for page in pages], [1, 2])
        self.assertIn("Second page", self.service.extract_pdf_text(make_pdf(["First page text", "Second page text"])))

    def test_multi_page_marksheet_combines_subjects_without_losing_page_numbers(self):
        pdf = make_pdf([
            "TAMIL NADU HIGHER SECONDARY CERTIFICATE\nMathematics: 85/100",
            "Physics: 90/100\nChemistry: 80/100",
        ])
        result = self.service.extract_marksheet(pdf)
        self.assertTrue(result["is_valid"])
        self.assertEqual(result["subjects"]["mathematics"]["page"], 1)
        self.assertEqual(result["subjects"]["physics"]["page"], 2)
        self.assertEqual(result["subjects"]["chemistry"]["page"], 2)

    def test_mathematics_aliases_are_recognized(self):
        result = self.service.extract_from_text("Maths: 85\nPhysics: 90\nChemistry: 80")
        self.assertEqual(result["subjects"]["mathematics"]["obtained_marks"], 85)

    def test_physics_marks_are_extracted(self):
        result = self.service.extract_from_text("Mathematics: 85\nPhysics: 90\nChemistry: 80")
        self.assertEqual(result["subjects"]["physics"]["obtained_marks"], 90)

    def test_chemistry_marks_are_extracted(self):
        result = self.service.extract_from_text("Mathematics: 85\nPhysics: 90\nChemistry: 80")
        self.assertEqual(result["subjects"]["chemistry"]["obtained_marks"], 80)

    def test_explicit_theory_and_practical_components_are_summed_once(self):
        text = (
            "Mathematics\nTheory: 70\nPractical: 20\n"
            "Physics: 80\nChemistry: 75"
        )
        result = self.service.extract_from_text(text)
        self.assertEqual(result["subjects"]["mathematics"]["obtained_marks"], 90)

    def test_theory_and_practical_fractions_use_component_totals(self):
        result = self.service.extract_from_text(
            "Mathematics Theory: 70/80 Practical: 20/20\n"
            "Physics: 80/100\nChemistry: 75/100"
        )
        self.assertEqual(result["subjects"]["mathematics"]["obtained_marks"], 90)
        self.assertEqual(result["subjects"]["mathematics"]["maximum_marks"], 100)

    def test_subject_marks_table_uses_obtained_and_maximum_columns(self):
        result = self.service.extract_from_text(
            "SUBJECT  MAXIMUM MARKS  MARKS OBTAINED\n"
            "Mathematics  100  85\n"
            "Physics  100  90\n"
            "Chemistry  100  80"
        )
        self.assertEqual(result["subjects"]["mathematics"]["obtained_marks"], 85)
        self.assertEqual(result["subjects"]["mathematics"]["maximum_marks"], 100)
        self.assertTrue(result["is_valid"])

    def test_missing_subject_remains_unset_and_requires_confirmation(self):
        result = self.service.extract_from_text("Mathematics: 85\nPhysics: 90")
        self.assertIsNone(result["subjects"]["chemistry"]["obtained_marks"])
        self.assertFalse(result["is_valid"])
        self.assertTrue(result["needs_manual_confirmation"])

    def test_internal_exam_score_is_not_used_when_final_total_is_present(self):
        result = self.service.extract_from_text(
            "Mathematics\nInternal: 30\nTotal: 85\nPhysics: 90\nChemistry: 80"
        )
        self.assertEqual(result["subjects"]["mathematics"]["obtained_marks"], 85)

    def test_unlabeled_maximum_is_not_treated_as_an_obtained_mark(self):
        result = self.service.extract_from_text(
            "Mathematics 100\nPhysics: 90\nChemistry: 80"
        )
        self.assertIsNone(result["subjects"]["mathematics"]["obtained_marks"])

    def test_duplicate_marks_on_multiple_pages_are_not_double_counted(self):
        result = self.service.extract_marksheet(make_pdf([
            "Mathematics: 85/100\nPhysics: 90/100",
            "Mathematics: 85/100\nChemistry: 80/100",
        ]))
        self.assertEqual(result["subjects"]["mathematics"]["obtained_marks"], 85)
        self.assertEqual(result["subjects"]["mathematics"]["page"], 1)

    def test_conflicting_marks_are_not_chosen_arbitrarily(self):
        result = self.service.extract_marksheet(make_pdf([
            "Mathematics: 85/100\nPhysics: 90/100",
            "Mathematics: 82/100\nChemistry: 80/100",
        ]))
        maths = result["subjects"]["mathematics"]
        self.assertIsNone(maths["obtained_marks"])
        self.assertEqual(maths["conflicting_values"], [82, 85])
        self.assertFalse(result["is_valid"])

    def test_invalid_pdf_is_rejected(self):
        with self.assertRaisesRegex(PDFMarksheetsError, "valid PDF signature"):
            self.service.extract_marksheet(b"not a pdf")

    def test_corrupted_pdf_with_signature_is_rejected(self):
        with self.assertRaises(PDFMarksheetsError):
            self.service.extract_marksheet(b"%PDF-1.4\nthis is not a valid document")

    def test_pdf_size_limit_is_enforced(self):
        small_limit_service = PDFMarksheetsService(max_pdf_bytes=8)
        with self.assertRaisesRegex(PDFMarksheetsError, "upload limit"):
            small_limit_service.extract_marksheet(b"%PDF-1.4 too large")

    def test_encrypted_pdf_is_rejected_with_actionable_message(self):
        with self.assertRaisesRegex(PDFMarksheetsError, "password-protected"):
            self.service.extract_marksheet(make_pdf([TN_MARKS], encrypted=True))

    def test_unrecognized_board_is_not_guessed(self):
        result = self.service.extract_from_text(
            "Board of Secondary Education\nMathematics: 85\nPhysics: 90\nChemistry: 80"
        )
        self.assertEqual(result["board"], "Other recognized board")

    def test_cbse_marks_do_not_become_a_normalized_cutoff(self):
        result = self.service.extract_from_text(
            "CBSE Senior School Certificate\nMathematics: 85\nPhysics: 90\nChemistry: 80"
        )
        self.assertEqual(result["board"], "CBSE")
        self.assertNotIn("cutoff", result)

    def test_icse_marks_do_not_become_a_normalized_cutoff(self):
        result = self.service.extract_from_text(
            "ICSE Indian Certificate of Secondary Education\nMathematics: 85\nPhysics: 90\nChemistry: 80"
        )
        self.assertEqual(result["board"], "ICSE")
        self.assertNotIn("cutoff", result)

    def test_vocational_board_is_detected_and_requires_separate_rules(self):
        result = self.service.extract_from_text(
            "Tamil Nadu Vocational Higher Secondary\nMathematics: 85\nPhysics: 90\nChemistry: 80"
        )
        self.assertEqual(result["board"], "Tamil Nadu State Board")
        self.assertEqual(result["stream"], "Vocational")

    def test_ocr_engine_unavailable_reports_manual_fallback(self):
        with patch("utils.ocr_utils.shutil.which", return_value=None):
            with self.assertRaisesRegex(PDFMarksheetsError, "Install Tesseract OCR"):
                self.service.extract_marksheet(make_scanned_pdf())

    def test_extraction_confidence_is_reported_for_recognized_marks(self):
        result = self.service.extract_from_text(TN_MARKS)
        self.assertEqual(result["confidence"], 0.94)

    def test_academic_year_is_extracted_without_guessing(self):
        result = self.service.extract_from_text(TN_MARKS)
        self.assertEqual(result["academic_year"], "2024-2025")
        self.assertEqual(
            self.service.extract_from_text("Mathematics: 85")["academic_year"],
            "unavailable",
        )

    def test_empty_pdf_is_rejected(self):
        with self.assertRaisesRegex(PDFMarksheetsError, "empty"):
            self.service.extract_marksheet(b"")

    def test_invalid_out_of_range_marks_are_flagged(self):
        result = self.service.extract_from_text(
            "TAMIL NADU STATE BOARD\nMathematics: 125/100\nPhysics: 90/100\nChemistry: 80/100"
        )
        self.assertFalse(result["is_valid"])
        self.assertIsNone(result["subjects"]["mathematics"]["obtained_marks"])
        self.assertEqual(result["subjects"]["mathematics"]["invalid_values"], [125.0])
        self.assertTrue(any("out-of-range" in err for err in result["validation_errors"]))

    def test_student_name_registration_and_component_table_layouts_are_extracted(self):
        text = (
            "TAMIL NADU HIGHER SECONDARY CERTIFICATE\n"
            "Name of the Candidate: KAVYA R\n"
            "Register No: TN202698765\n"
            "SUBJECT   THEORY   PRACTICAL   INTERNAL   TOTAL\n"
            "MATHEMATICS   80   ---   10   90\n"
            "PHYSICS   65   20   10   95\n"
            "CHEMISTRY   60   19   09   88\n"
        )
        result = self.service.extract_from_text(text)
        self.assertTrue(result["is_valid"])
        self.assertEqual(result["student_name"], "KAVYA R")
        self.assertEqual(result["registration_number"], "TN202698765")
        self.assertEqual(result["subjects"]["mathematics"]["obtained_marks"], 90)
        self.assertEqual(result["subjects"]["physics"]["obtained_marks"], 95)
        self.assertEqual(result["subjects"]["chemistry"]["obtained_marks"], 88)

    def test_deployment_manifests_configure_pytesseract_and_system_tesseract(self):
        req_text = (ROOT_DIR / "requirements.txt").read_text(encoding="utf-8")
        pkg_text = (ROOT_DIR / "packages.txt").read_text(encoding="utf-8")
        self.assertIn("pytesseract", req_text)
        self.assertIn("PyMuPDF", req_text)
        self.assertIn("Pillow", req_text)
        self.assertNotIn("tesseract-ocr", req_text)
        self.assertNotIn("poppler-utils", req_text)
        self.assertIn("tesseract-ocr", pkg_text)

    @unittest.skipUnless(PDFMarksheetsService().is_ocr_available(), "Tesseract OCR not available")
    def test_real_ocr_extracts_scanned_pdf_and_metadata(self):
        pdf = make_scanned_pdf([[
            "TAMIL NADU HIGHER SECONDARY CERTIFICATE",
            "Name of the Candidate: ARUN KUMAR S",
            "Register No: TN202612345",
            "Mathematics: 85/100",
            "Physics: 90/100",
            "Chemistry: 80/100",
        ]])
        result = self.service.extract_marksheet(pdf)
        self.assertEqual(result["extraction_method"], "OCR")
        self.assertTrue(result["is_valid"])
        self.assertEqual(result["board"], "Tamil Nadu State Board")
        self.assertEqual(result["student_name"], "ARUN KUMAR S")
        self.assertEqual(result["registration_number"], "TN202612345")
        self.assertEqual(result["subjects"]["mathematics"]["obtained_marks"], 85)
        self.assertEqual(result["subjects"]["physics"]["obtained_marks"], 90)
        self.assertEqual(result["subjects"]["chemistry"]["obtained_marks"], 80)
        self.assertIsNotNone(result["ocr_confidence"])
        self.assertGreaterEqual(result["ocr_confidence"], 0.6)

    @unittest.skipUnless(PDFMarksheetsService().is_ocr_available(), "Tesseract OCR not available")
    def test_real_ocr_supports_multipage_scanned_pdf(self):
        pdf = make_scanned_pdf([
            [
                "TAMIL NADU HIGHER SECONDARY CERTIFICATE",
                "Mathematics: 85/100",
            ],
            [
                "Physics: 90/100",
                "Chemistry: 80/100",
            ],
        ])
        result = self.service.extract_marksheet(pdf)
        self.assertEqual(result["extraction_method"], "OCR")
        self.assertTrue(result["is_valid"])
        self.assertEqual(result["subjects"]["mathematics"]["page"], 1)
        self.assertEqual(result["subjects"]["physics"]["page"], 2)
        self.assertEqual(result["subjects"]["chemistry"]["page"], 2)

    @unittest.skipUnless(PDFMarksheetsService().is_ocr_available(), "Tesseract OCR not available")
    def test_real_ocr_blurry_scanned_pdf_warns_and_does_not_guess_marks(self):
        pdf = make_scanned_pdf([[
            "TAMIL NADU STATE BOARD",
            "Mathematics: 85/100",
            "Physics: 90/100",
            "Chemistry: 80/100",
        ]], blur_radius=4.5)
        result = self.service.extract_marksheet(pdf)
        self.assertEqual(result["extraction_method"], "OCR")
        self.assertFalse(result["is_valid"])
        self.assertTrue(result["warnings"])
        self.assertTrue(result["validation_errors"])

    def test_private_marksheet_feedback_is_excluded_from_openrouter_history(self):
        client = MagicMock()
        client.chat.completions.create.return_value.choices = [
            MagicMock(message=MagicMock(content="TNEA information"))
        ]
        history = [{
            "role": "assistant",
            "content": "Mathematics 85, Physics 90, Chemistry 80",
            "local_private": True,
        }]
        with patch.object(chatbot, "client", client):
            chatbot.ask_openrouter("Tell me about TNEA", chatbot.new_state(), "", history)
        sent_messages = client.chat.completions.create.call_args.kwargs["messages"]
        self.assertNotIn("Mathematics 85", str(sent_messages))


class PDFMarksheetsStreamlitTests(unittest.TestCase):
    def test_student_edits_extracted_marks_before_confirmation(self):
        at = AppTest.from_file(APP_PATH, default_timeout=20).run()
        self.assertFalse(at.exception)
        at.file_uploader[0].upload("marks.pdf", make_pdf([TN_MARKS]), "application/pdf").run()
        self.assertIsNone(at.session_state["chatbot_state"]["cutoff"])

        at.button(key="marksheet-edit").click().run()
        at.text_input(key="marksheet-edit-mathematics").set_value("88")
        at.text_input(key="marksheet-edit-physics").set_value("90")
        at.text_input(key="marksheet-edit-chemistry").set_value("80")
        at.button(key="FormSubmitter:marksheet_edit_form-Apply edited marks").click().run()
        self.assertEqual(at.session_state["marksheet_result"]["subjects"]["mathematics"]["obtained_marks"], 88)
        self.assertFalse(at.session_state["marksheet_result"]["confirmed"])
        self.assertIsNone(at.session_state["chatbot_state"]["cutoff"])

    def test_student_confirmation_saves_tamil_nadu_cutoff_and_preserves_flow(self):
        at = AppTest.from_file(APP_PATH, default_timeout=20).run()
        next(button for button in at.button if button.label == "Start college counselling").click().run()
        at.file_uploader[0].upload("marks.pdf", make_pdf([TN_MARKS]), "application/pdf").run()
        result = at.session_state["marksheet_result"]
        self.assertTrue(result["is_valid"])
        self.assertIsNone(at.session_state["counselling_state"]["cutoff"])
        at.button(key="marksheet-confirm").click().run()
        self.assertTrue(at.session_state["marksheet_result"]["confirmed"])
        self.assertEqual(at.session_state["counselling_state"]["cutoff"], 170)
        self.assertEqual(at.session_state["counselling_state"]["awaiting"], "category")

    def test_upload_state_is_preserved_and_duplicate_reruns_do_not_reextract(self):
        at = AppTest.from_file(APP_PATH, default_timeout=20).run()
        pdf = make_pdf([TN_MARKS])
        at.file_uploader[0].upload("marks.pdf", pdf, "application/pdf").run()
        signature = at.session_state["processed_upload_sig"]
        result = at.session_state["marksheet_result"]
        message_count = len(at.session_state["messages"])
        at.run()
        self.assertEqual(at.session_state["processed_upload_sig"], signature)
        self.assertEqual(at.session_state["marksheet_result"], result)
        self.assertEqual(len(at.session_state["messages"]), message_count)
        self.assertIsNone(at.session_state["chatbot_state"]["cutoff"])

    def test_check_uploaded_pdf_returns_session_extraction_locally(self):
        at = AppTest.from_file(APP_PATH, default_timeout=20).run()
        at.file_uploader[0].upload("marks.pdf", make_pdf([TN_MARKS]), "application/pdf").run()
        at.chat_input[0].set_value("Check my uploaded PDF").run()
        self.assertIn("Mathematics", at.session_state["messages"][-1]["content"])
        self.assertIn("Are these marks correct?", at.session_state["messages"][-1]["content"])
        self.assertTrue(at.session_state["messages"][-1]["local_private"])

    def test_cbse_confirmation_does_not_save_raw_marks_as_cutoff(self):
        at = AppTest.from_file(APP_PATH, default_timeout=20).run()
        cbse_marks = (
            "CBSE Senior School Certificate\n"
            "Mathematics: 85/100\nPhysics: 90/100\nChemistry: 80/100"
        )
        at.file_uploader[0].upload("cbse.pdf", make_pdf([cbse_marks]), "application/pdf").run()
        at.button(key="marksheet-confirm").click().run()
        self.assertEqual(at.session_state["chatbot_state"]["board"], "CBSE")
        self.assertIsNone(at.session_state["chatbot_state"]["cutoff"])
        self.assertEqual(
            at.session_state["chatbot_state"]["cutoff_status"],
            "awaiting_official_cutoff",
        )

    def test_new_upload_resets_the_previous_board_selection(self):
        at = AppTest.from_file(APP_PATH, default_timeout=20).run()
        at.file_uploader[0].upload("tn.pdf", make_pdf([TN_MARKS]), "application/pdf").run()
        at.button(key="marksheet-confirm").click().run()
        at.button(key="marksheet-another").click().run()

        cbse_marks = (
            "CBSE Senior School Certificate\n"
            "Mathematics: 85/100\nPhysics: 90/100\nChemistry: 80/100"
        )
        at.file_uploader[0].upload("cbse.pdf", make_pdf([cbse_marks]), "application/pdf").run()
        self.assertEqual(at.session_state["marksheet_board_choice"], "CBSE")

    def test_vocational_confirmation_uses_its_separate_cutoff_formula(self):
        at = AppTest.from_file(APP_PATH, default_timeout=20).run()
        next(button for button in at.button if button.label == "Start college counselling").click().run()
        vocational_text = (
            "Tamil Nadu Vocational Higher Secondary\n"
            "Mathematics: 85/100\nPhysics: 90/100\nChemistry: 80/100"
        )
        at.file_uploader[0].upload("vocational.pdf", make_pdf([vocational_text]), "application/pdf").run()
        self.assertEqual(at.session_state["marksheet_result"]["stream"], "Vocational")
        at.text_input(key="marksheet-related-subject").set_value("82")
        at.text_input(key="marksheet-vocational-score").set_value("88")
        at.button(key="FormSubmitter:marksheet_vocational_form-Calculate vocational cutoff").click().run()
        self.assertEqual(at.session_state["marksheet_result"]["vocational_cutoff_preview"], 170)
        at.button(key="marksheet-confirm").click().run()
        self.assertEqual(at.session_state["counselling_state"]["cutoff"], 170)
        self.assertEqual(at.session_state["counselling_state"]["stream"], "Vocational")
        self.assertEqual(at.session_state["counselling_state"]["awaiting"], "category")

    @unittest.skipUnless(PDFMarksheetsService().is_ocr_available(), "Tesseract OCR not available")
    def test_scanned_pdf_upload_calculates_cutoff_and_reaches_recommendations(self):
        pdf = make_scanned_pdf([[
            "TAMIL NADU HIGHER SECONDARY CERTIFICATE",
            "Mathematics: 85/100",
            "Physics: 90/100",
            "Chemistry: 80/100",
        ]])
        at = AppTest.from_file(APP_PATH, default_timeout=25).run()
        at.file_uploader[0].upload("scanned.pdf", pdf, "application/pdf").run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state["marksheet_result"]["extraction_method"], "OCR")
        self.assertTrue(at.session_state["marksheet_result"]["is_valid"])
        at.button(key="marksheet-confirm").click().run()
        self.assertEqual(at.session_state["chatbot_state"]["cutoff"], 170)

        # Verify confirmed cutoff flows directly into college recommendations
        at.chat_input[0].set_value("Suggest BC CSE colleges in Chennai").run()
        self.assertFalse(at.exception)
        recs = at.session_state["chatbot_state"].get("last_recommendations")
        self.assertTrue(recs)
        self.assertEqual(at.session_state["chatbot_state"]["cutoff"], 170)

    def test_manual_marks_entry_fallback_calculates_cutoff(self):
        at = AppTest.from_file(APP_PATH, default_timeout=20).run()
        at.button(key="marksheet-manual-entry").click().run()
        at.text_input(key="marksheet-edit-mathematics").set_value("85")
        at.text_input(key="marksheet-edit-physics").set_value("90")
        at.text_input(key="marksheet-edit-chemistry").set_value("80")
        at.button(key="FormSubmitter:marksheet_edit_form-Apply edited marks").click().run()
        self.assertTrue(at.session_state["marksheet_result"]["is_valid"])
        at.button(key="marksheet-confirm").click().run()
        self.assertEqual(at.session_state["chatbot_state"]["cutoff"], 170)

    def test_invalid_pdf_upload_displays_sidebar_error_and_manual_fallback(self):
        at = AppTest.from_file(APP_PATH, default_timeout=20).run()
        at.file_uploader[0].upload("bad.pdf", b"not-a-pdf", "application/pdf").run()
        self.assertFalse(at.exception)
        self.assertTrue(at.error)
        self.assertTrue(any(b.key == "marksheet-error-manual-entry" for b in at.button))


if __name__ == "__main__":
    unittest.main()
