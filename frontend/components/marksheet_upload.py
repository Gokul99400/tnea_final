"""Sidebar marksheet upload, OCR/native review, manual entry, and confirmation UI."""

from __future__ import annotations

import hashlib
import uuid
from typing import Callable, Dict, Optional

import streamlit as st

from core.cutoff_calculator import calculate_tnea_cutoff, calculate_vocational_cutoff
from services.pdf_marksheet_service import PDFMarksheetsError, PDFMarksheetsService


marksheet_service = PDFMarksheetsService()


def clear_marksheet_session() -> None:
    """Clear extracted document data and upload deduplication state."""
    st.session_state.processed_upload_sig = None
    st.session_state.marksheet_result = None
    st.session_state.marksheet_error = None
    st.session_state.marksheet_edit_mode = False
    for key in (
        "marksheet_board_choice",
        "marksheet_stream_choice",
        "marksheet-edit-mathematics",
        "marksheet-edit-physics",
        "marksheet-edit-chemistry",
    ):
        st.session_state.pop(key, None)
    st.session_state.marksheet_upload_version += 1


def start_manual_marksheet_entry() -> None:
    """Open editable PCM marksheet fields without requiring a PDF upload."""
    clear_marksheet_session()
    st.session_state.marksheet_result = {
        "board": "Tamil Nadu State Board",
        "stream": "Academic",
        "academic_year": "unavailable",
        "student_name": None,
        "registration_number": None,
        "subjects": {
            key: {
                "obtained_marks": None,
                "maximum_marks": 100,
                "page": None,
                "confidence": None,
                "conflicting_values": [],
                "invalid_values": [],
            }
            for key in ("mathematics", "physics", "chemistry")
        },
        "extraction_method": "manual",
        "ocr_confidence": None,
        "warnings": [],
        "needs_manual_confirmation": True,
        "validation_errors": ["Enter your Mathematics, Physics, and Chemistry marks below."],
        "is_valid": False,
        "confidence": None,
    }
    st.session_state.marksheet_edit_mode = True


def format_marksheet_review(
    result: Dict,
    board_override: Optional[str] = None,
    stream_override: Optional[str] = None,
) -> str:
    """Format extracted marksheet details for student confirmation."""
    board = board_override or result.get("board", "Unknown")
    stream = stream_override or result.get("stream", "Academic")
    labels = {
        "mathematics": "Mathematics",
        "physics": "Physics",
        "chemistry": "Chemistry",
    }
    lines = [
        "### Marksheet Successfully Processed",
        f"Board: **{board}**",
        f"Stream: **{stream}**",
    ]
    if result.get("student_name"):
        lines.append(f"Student: **{result['student_name']}**")
    if result.get("registration_number"):
        lines.append(f"Register no.: **{result['registration_number']}**")
    lines.extend([
        "",
        "| Subject | Extracted marks |",
        "|---|---:|",
    ])
    for key, label in labels.items():
        record = result["subjects"][key]
        value = record.get("obtained_marks")
        if value is None:
            invalid_vals = record.get("invalid_values") or []
            conflicts = record.get("conflicting_values") or []
            if invalid_vals:
                display = f"Invalid ({', '.join(f'{v:g}' for v in invalid_vals)})"
            elif conflicts:
                display = f"Needs confirmation ({', '.join(str(v) for v in conflicts)})"
            else:
                display = "Not found"
        else:
            display = f"{value:g}/{record.get('maximum_marks', 100):g}"
        lines.append(f"| {label} | {display} |")

    if result.get("extraction_method") == "OCR":
        ocr_conf = result.get("ocr_confidence")
        method = f"OCR (confidence: {ocr_conf:.0%})" if isinstance(ocr_conf, (int, float)) else "OCR"
    elif result.get("extraction_method") == "manual":
        method = "Manual entry"
    elif result.get("source_format") == "text":
        method = "TXT/CSV text extraction"
    else:
        method = "Native PDF text extraction"
    lines.extend(["", f"Extraction method: **{method}**"])

    standard_pcm_maxima = all(
        result["subjects"][key].get("maximum_marks") == 100
        for key in ("mathematics", "physics", "chemistry")
    )
    if stream == "Vocational":
        vocational_marks = result.get("vocational_marks")
        if vocational_marks:
            lines.extend([
                "",
                "Vocational cutoff calculation (not saved until you confirm):",
                f"{vocational_marks['related_subject']:g} + {vocational_marks['vocational_score']:g} = "
                f"**{result['vocational_cutoff_preview']:g}/200**",
            ])
        else:
            lines.extend([
                "",
                "Vocational candidates use a separate TNEA calculation. Enter the related engineering subject and vocational theory/practical marks below.",
            ])
    elif result.get("is_valid") and board == "Tamil Nadu State Board" and standard_pcm_maxima:
        maths, physics, chemistry = (
            result["subjects"][key]["obtained_marks"]
            for key in ("mathematics", "physics", "chemistry")
        )
        cutoff = calculate_tnea_cutoff(maths, physics, chemistry)
        lines.extend([
            "",
            "Cutoff calculation (not saved until you confirm):",
            f"{maths:g} + ({physics:g}/2) + ({chemistry:g}/2) = **{cutoff:g}/200**",
        ])
    elif result.get("is_valid"):
        lines.extend([
            "",
            "For this board, enter your official normalized TNEA cutoff; raw marks are not treated as a final cutoff.",
        ])
    elif result.get("validation_errors"):
        lines.extend(["", "Please review the missing, invalid, or conflicting marks before confirming."])
    lines.extend(["", "**Are these marks correct?** Use the confirmation controls below."])
    return "\n".join(lines)


def handle_marksheet_upload(uploaded_file) -> Optional[str]:
    """Extract uploaded marks locally and defer cutoff changes until confirmation."""
    if uploaded_file is None:
        return None

    if uploaded_file.size > marksheet_service.max_pdf_bytes:
        signature = hashlib.sha256(
            f"{uploaded_file.name.lower()}:{uploaded_file.size}".encode("utf-8")
        ).hexdigest()
        if signature == st.session_state.processed_upload_sig:
            return None
        st.session_state.processed_upload_sig = signature
        st.session_state.marksheet_result = None
        st.session_state.marksheet_error = "The uploaded file exceeds the 15 MB upload limit."
        st.session_state.pop("marksheet_board_choice", None)
        st.session_state.pop("marksheet_stream_choice", None)
        return f"Could not process the uploaded marksheet: {st.session_state.marksheet_error}"

    raw_bytes = uploaded_file.getvalue()
    signature = hashlib.sha256(uploaded_file.name.lower().encode("utf-8") + raw_bytes).hexdigest()
    if signature == st.session_state.processed_upload_sig:
        return None

    st.session_state.processed_upload_sig = signature
    st.session_state.marksheet_result = None
    st.session_state.marksheet_error = None
    st.session_state.marksheet_edit_mode = False
    for key in (
        "marksheet_board_choice",
        "marksheet_stream_choice",
        "marksheet-edit-mathematics",
        "marksheet-edit-physics",
        "marksheet-edit-chemistry",
    ):
        st.session_state.pop(key, None)
    filename = uploaded_file.name.lower()

    try:
        with st.spinner("Processing uploaded marksheet..."):
            if filename.endswith(".pdf"):
                result = marksheet_service.extract_marksheet(raw_bytes)
            elif filename.endswith((".txt", ".csv")):
                if len(raw_bytes) > marksheet_service.max_pdf_bytes:
                    raise PDFMarksheetsError("The uploaded file exceeds the 15 MB upload limit.")
                result = marksheet_service.extract_from_text(raw_bytes.decode("utf-8-sig"))
                result["source_format"] = "text"
            else:
                raise PDFMarksheetsError("Unsupported file type. Upload a PDF, TXT, or CSV marksheet.")
    except UnicodeDecodeError:
        st.session_state.marksheet_error = "The TXT or CSV file is not valid UTF-8 text."
        return f"Could not read the marksheet: {st.session_state.marksheet_error} Please enter your marks manually."
    except PDFMarksheetsError as exc:
        st.session_state.marksheet_error = str(exc)
        return f"Could not process the uploaded marksheet: {exc} You can upload another file or enter your marks manually."

    st.session_state.marksheet_result = result
    if not result.get("is_valid") or result.get("extraction_method") == "OCR":
        st.session_state.marksheet_edit_mode = True
    return format_marksheet_review(result)


def confirm_marksheet(flow_service, sync_profile_fn: Callable[[], None]) -> str:
    """Save confirmed marks and only calculate a cutoff when the rules are known."""
    result = st.session_state.marksheet_result
    if not result:
        return "Upload and process a marksheet before confirming marks."

    board = st.session_state.get("marksheet_board_choice", result.get("board", "Unknown"))
    stream = st.session_state.get("marksheet_stream_choice", result.get("stream", "Academic"))
    if board in {"", "Select board", "Unknown"}:
        return "Please select your examination board before confirming the marks."
    if stream != "Vocational" and not result.get("is_valid"):
        return "The marksheet has missing, invalid, or conflicting marks. Edit the values or enter your cutoff manually before confirming."

    subjects = result["subjects"]
    marks = {
        "maths": subjects["mathematics"]["obtained_marks"],
        "physics": subjects["physics"]["obtained_marks"],
        "chemistry": subjects["chemistry"]["obtained_marks"],
    }
    if any(value is None for value in marks.values()) and stream != "Vocational":
        return "The marksheet has missing PCM marks. Edit the values or enter your cutoff manually before confirming."
    marks = {key: float(value) if value is not None else None for key, value in marks.items()}
    board_codes = {
        "Tamil Nadu State Board": "TN_STATE",
        "CBSE": "CBSE",
        "ICSE": "ICSE",
        "Other recognized board": "OTHER",
    }
    board_code = board_codes.get(board)
    if board_code is None:
        return "Please select a recognized examination board before confirming the marks."
    vocational_marks = result.get("vocational_marks")
    if stream == "Vocational":
        if not vocational_marks:
            return "Enter the related engineering subject and vocational theory/practical marks before confirming."
        related = float(vocational_marks["related_subject"])
        vocational_score = float(vocational_marks["vocational_score"])
        if not (0 <= related <= 100 and 0 <= vocational_score <= 100):
            return "Both vocational marks must be between 0 and 100."

    standard_pcm_maxima = all(
        subjects[key].get("maximum_marks") == 100
        for key in ("mathematics", "physics", "chemistry")
    )
    c_state = st.session_state.counselling_state
    b_state = st.session_state.chatbot_state
    if st.session_state.counselling_active:
        c_state["board"] = board_code
        c_state["stream"] = stream
        c_state["marks"] = dict(marks)
        c_state["original_marks"] = dict(marks)
        c_state["cutoff"] = None
        c_state["official_normalized_cutoff"] = None
        c_state["preliminary_unnormalized_score"] = None
        c_state["cutoff_source"] = "confirmed_marksheet"
    b_state.update({
        "board": board_code,
        "stream": stream,
        "maths": marks["maths"],
        "physics": marks["physics"],
        "chemistry": marks["chemistry"],
        "original_marks": dict(marks),
        "cutoff": None,
        "official_normalized_cutoff": None,
        "preliminary_unnormalized_score": None,
        "_cutoff_from_marksheet": True,
        "_provisional_cutoff": stream == "Academic" and board_code != "TN_STATE",
    })

    if stream == "Vocational":
        cutoff = calculate_vocational_cutoff(related, vocational_score)
        if st.session_state.counselling_active:
            c_state["vocational_marks"] = dict(vocational_marks)
            c_state["cutoff"] = cutoff
            c_state["cutoff_status"] = "official_cutoff_provided"
            c_state["cutoff_source"] = "confirmed_vocational_marksheet"
            if c_state.get("awaiting") in {"cutoff", "board", "maths", "physics", "chemistry"}:
                c_state["awaiting"] = "cutoff"
                follow_up = flow_service.handle(f"{cutoff:g}", c_state)
                c_state["cutoff_source"] = "confirmed_vocational_marksheet"
                response = (
                    f"Vocational marks confirmed. **TNEA cutoff: "
                    f"{related:g} + {vocational_score:g} = {cutoff:g}/200.**\n\n{follow_up}"
                )
            else:
                response = (
                    f"Vocational marks confirmed. **TNEA cutoff: "
                    f"{related:g} + {vocational_score:g} = {cutoff:g}/200.** "
                    "Counselling will continue with your current preference question."
                )
        else:
            response = (
                f"Vocational marks confirmed. **TNEA cutoff: "
                f"{related:g} + {vocational_score:g} = {cutoff:g}/200.**"
            )
        b_state["vocational_marks"] = dict(vocational_marks)
        b_state["cutoff"] = cutoff
        b_state["cutoff_status"] = "official_cutoff_provided"
    elif board_code == "TN_STATE" and standard_pcm_maxima:
        cutoff = calculate_tnea_cutoff(marks["maths"], marks["physics"], marks["chemistry"])
        if st.session_state.counselling_active:
            c_state["cutoff"] = cutoff
            c_state["cutoff_status"] = "official_cutoff_provided"
            c_state["cutoff_source"] = "confirmed_marksheet"
            if c_state.get("awaiting") in {"cutoff", "board", "maths", "physics", "chemistry"}:
                c_state["awaiting"] = "cutoff"
                follow_up = flow_service.handle(f"{cutoff:g}", c_state)
                c_state["cutoff_source"] = "confirmed_marksheet"
                response = f"Marks confirmed. **TNEA cutoff: {cutoff:g}/200.**\n\n{follow_up}"
            else:
                response = f"Marks confirmed. **TNEA cutoff: {cutoff:g}/200.** Counselling will continue with your current preference question."
        else:
            response = f"Marks confirmed. **TNEA cutoff: {cutoff:g}/200.**"
        b_state["cutoff"] = cutoff
        b_state["cutoff_status"] = "official_cutoff_provided"
    else:
        status = "awaiting_official_cutoff"
        b_state["cutoff_status"] = status
        if st.session_state.counselling_active:
            c_state["cutoff_status"] = status
            c_state["awaiting"] = "official_cutoff"
            c_state["current_question"] = "official_cutoff"
        if board_code == "TN_STATE":
            response = (
                "Marks confirmed, but the subject maximums are not all 100. I cannot apply the "
                "standard Tamil Nadu cutoff formula safely. Please enter the official TNEA cutoff out of 200."
            )
        else:
            response = (
                "Marks confirmed. This board's raw marks cannot be treated as an official normalized "
                "TNEA cutoff. Please enter your official TNEA cutoff out of 200 to continue."
            )

    st.session_state.marksheet_result["confirmed"] = True
    st.session_state.marksheet_edit_mode = False
    sync_profile_fn()
    return response


def render_marksheet_sidebar_section(flow_service, sync_profile_fn: Callable[[], None]) -> None:
    """Render marksheet upload, review, editing, and confirmation controls in the sidebar."""
    st.markdown("#### Upload marksheet")
    uploaded = st.file_uploader(
        "Upload Class 12 marksheet",
        type=["pdf", "txt", "csv"],
        key=f"marksheet_uploader_{st.session_state.marksheet_upload_version}",
    )
    upload_feedback = handle_marksheet_upload(uploaded)
    if upload_feedback:
        req_id = str(uuid.uuid4())
        st.session_state.messages.append({
            "id": f"{req_id}:assistant",
            "role": "assistant",
            "content": upload_feedback,
            "local_private": True,
        })

    if st.session_state.marksheet_error:
        st.error(st.session_state.marksheet_error)
        if st.button(
            "Enter marks manually",
            key="marksheet-error-manual-entry",
            icon=":material/edit_note:",
            width="stretch",
        ):
            start_manual_marksheet_entry()
            st.rerun()

    result = st.session_state.marksheet_result
    if not result and not st.session_state.marksheet_error:
        if st.button(
            "Enter marks manually",
            key="marksheet-manual-entry",
            icon=":material/edit_note:",
            width="stretch",
        ):
            start_manual_marksheet_entry()
            st.rerun()

    if not result:
        return

    board_options = [
        "Select board",
        "Tamil Nadu State Board",
        "CBSE",
        "ICSE",
        "Other recognized board",
    ]
    detected_board = result.get("board", "Unknown")
    default_board = detected_board if detected_board in board_options else "Select board"
    selected_board = st.selectbox(
        "Confirm examination board",
        board_options,
        index=board_options.index(default_board),
        key="marksheet_board_choice",
    )
    stream_options = ["Academic", "Vocational"]
    detected_stream = result.get("stream", "Academic")
    selected_stream = st.selectbox(
        "Examination stream",
        stream_options,
        index=stream_options.index(detected_stream),
        key="marksheet_stream_choice",
    )
    if result.get("confirmed"):
        confirmed_cutoff = (
            st.session_state.counselling_state.get("cutoff")
            if st.session_state.counselling_active
            else st.session_state.chatbot_state.get("cutoff")
        )
        if confirmed_cutoff is not None:
            st.success(f"Confirmed TNEA cutoff: {confirmed_cutoff:g}/200")
        else:
            st.success("Marks confirmed. Enter your official normalized TNEA cutoff to continue.")
    else:
        for warn_msg in result.get("warnings") or []:
            st.warning(warn_msg)
        if not result.get("is_valid") and result.get("validation_errors"):
            st.warning(" ".join(result["validation_errors"]))
        elif result.get("extraction_method") == "OCR":
            st.info("Scanned PDF processed via OCR. Verify or edit the extracted marks, then confirm.")
        elif result.get("is_valid"):
            st.success("Marks extracted from PDF. Verify and confirm below.")

    st.markdown(format_marksheet_review(result, selected_board, selected_stream))
    if selected_stream == "Vocational" and not result.get("confirmed"):
        with st.form("marksheet_vocational_form"):
            related_subject = st.text_input(
                "Related engineering subject mark (/100)",
                value=str((result.get("vocational_marks") or {}).get("related_subject", "")),
                key="marksheet-related-subject",
            )
            vocational_score = st.text_input(
                "Vocational theory and practical mark (/100)",
                value=str((result.get("vocational_marks") or {}).get("vocational_score", "")),
                key="marksheet-vocational-score",
            )
            calculate_vocational = st.form_submit_button("Calculate vocational cutoff")
        if calculate_vocational:
            try:
                related_value = float(related_subject)
                vocational_value = float(vocational_score)
                preview = calculate_vocational_cutoff(related_value, vocational_value)
            except ValueError as exc:
                st.error(f"Enter valid vocational marks from 0 to 100: {exc}")
            else:
                result["vocational_marks"] = {
                    "related_subject": related_value,
                    "vocational_score": vocational_value,
                }
                result["vocational_cutoff_preview"] = preview
                st.rerun()

    if st.session_state.marksheet_edit_mode and not result.get("confirmed"):
        with st.form("marksheet_edit_form"):
            edit_values = {}
            for key, label in (
                ("mathematics", "Mathematics"),
                ("physics", "Physics"),
                ("chemistry", "Chemistry"),
            ):
                record = result["subjects"][key]
                default_value = "" if record.get("obtained_marks") is None else str(record["obtained_marks"])
                edit_values[key] = st.text_input(
                    f"{label} marks",
                    value=default_value,
                    placeholder=f"0 to {record.get('maximum_marks', 100)}",
                    key=f"marksheet-edit-{key}",
                )
            apply_marks = st.form_submit_button("Apply edited marks")
        if apply_marks:
            try:
                edited = {}
                for key, value in edit_values.items():
                    parsed_value = float(value)
                    maximum = float(result["subjects"][key].get("maximum_marks", 100))
                    if not 0 <= parsed_value <= maximum:
                        raise ValueError(f"{key.title()} must be between 0 and {maximum:g}.")
                    edited[key] = parsed_value
            except ValueError as exc:
                st.error(f"Please enter valid marks for all three subjects: {exc}")
            else:
                for key, value in edited.items():
                    result["subjects"][key].update({
                        "obtained_marks": value,
                        "page": None,
                        "confidence": 1.0,
                        "conflicting_values": [],
                        "invalid_values": [],
                    })
                result["is_valid"] = True
                result["validation_errors"] = []
                result["warnings"] = []
                result["needs_manual_confirmation"] = True
                result["confirmed"] = False
                result["student_edited"] = True
                st.session_state.marksheet_edit_mode = False
                st.rerun()

    if not result.get("confirmed"):
        action_columns = st.columns(2)
        valid_marks = (
            bool(result.get("vocational_marks"))
            if selected_stream == "Vocational"
            else bool(result.get("is_valid"))
        )
        valid_to_confirm = valid_marks and selected_board != "Select board"
        if action_columns[0].button("Confirm Marks", key="marksheet-confirm", disabled=not valid_to_confirm):
            response = confirm_marksheet(flow_service, sync_profile_fn)
            req_id = str(uuid.uuid4())
            st.session_state.messages.append({
                "id": f"{req_id}:assistant",
                "role": "assistant",
                "content": response,
                "local_private": True,
            })
            st.rerun()
        if action_columns[1].button("Edit Marks", key="marksheet-edit"):
            st.session_state.marksheet_edit_mode = True
            st.rerun()
        action_columns = st.columns(2)
        if action_columns[0].button("Upload Another Marksheet", key="marksheet-another"):
            clear_marksheet_session()
            st.rerun()
        if action_columns[1].button("Enter Cutoff Manually", key="marksheet-manual-cutoff"):
            st.session_state.pending_prompt = (
                "enter official cutoff"
                if st.session_state.counselling_active
                else "I already know my cutoff"
            )
            st.rerun()
    else:
        if not st.session_state.counselling_active and st.button(
            "Find matching colleges",
            key="marksheet-find-colleges",
            icon=":material/search:",
            type="primary",
            width="stretch",
        ):
            st.session_state.pending_prompt = "Start counselling"
            st.rerun()
        action_columns = st.columns(2)
        if action_columns[0].button("Upload Another Marksheet", key="marksheet-another"):
            clear_marksheet_session()
            st.rerun()
        if st.session_state.get("marksheet_board_choice") != "Tamil Nadu State Board" and action_columns[1].button(
            "Enter Cutoff Manually",
            key="marksheet-confirmed-manual-cutoff",
        ):
            st.session_state.pending_prompt = (
                "enter official cutoff"
                if st.session_state.counselling_active
                else "I already know my cutoff"
            )
            st.rerun()
