import io
import unittest
from unittest.mock import MagicMock, patch

import pymupdf
from PIL import Image, ImageDraw
from streamlit.testing.v1 import AppTest

import chatbot
from pdf_marksheet_service import PDFMarksheetsError, PDFMarksheetsService


APP_PATH = str(__import__("pathlib").Path(__file__).resolve().parent / "app.py")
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


def make_scanned_pdf():
    image = Image.new("RGB", (850, 1100), "white")
    ImageDraw.Draw(image).text((40, 40), "Scanned marksheet", fill="black")
    image_bytes = io.BytesIO()
    image.save(image_bytes, format="PNG")

    document = pymupdf.open()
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
        with patch("pdf_marksheet_service.shutil.which", return_value=None):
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


if __name__ == "__main__":
    unittest.main()
