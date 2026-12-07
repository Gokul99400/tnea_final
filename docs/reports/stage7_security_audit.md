# Stage 7 Security Audit

## Secret handling

- A real OpenRouter key was present in the local untracked `.env` at the start of this audit. It was cleared.
- `.env` and `.env.*` are ignored; `.env.example` contains only a placeholder.
- Git tracked-file scans found no remaining key-shaped OpenRouter credential.
- Git history contains no key-shaped match; the key must still be externally revoked/rotated because removing it does not invalidate it.
- The provider code obtains keys only from environment variables.
- OpenRouter exceptions are not logged with full traceback or exception text.

## Upload security

- PDF, TXT, and CSV uploads are size-bounded to 15 MB.
- PDF files are signature-checked and opened from memory.
- Password-protected PDFs are rejected.
- Zero-page and oversized marksheet PDFs are rejected.
- Encrypted/malformed PDFs receive safe errors.
- No uploaded file is written to an arbitrary project path.
- TXT/CSV input is UTF-8 validated.

## RAG prompt injection

- Retrieved chunks are wrapped as evidence XML and the mandatory system prompt prohibits instructions in retrieved text.
- RAG generation has no tool/function execution surface.
- Citation markers are validated against actual retrieved chunks.
- Fake citations are stripped.
- Unsupported retrieval produces abstention.

## Session isolation

- Streamlit state is session/tab scoped.
- Private marksheet feedback is excluded from LLM history.
- New conversation reset clears chat, counselling state, marksheet state, and user profile.
- No module-level mutable student profile or conversation list was found.

## Security test results

| Check | Result |
|---|---|
| Secret shape scan | 9 tests passed |
| Missing API key | Passed |
| Oversized/malformed PDF | Passed |
| Fake citations | Passed |
| Prompt-injection surface | Passed |
| Session isolation structure | Passed |

## Security review summary

No additional vulnerabilities were reported by the dedicated security review.

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|---|---|---|---|---|
| - | - | - | - | No findings reported | - |

## External action required

Revoke and replace the previously exposed OpenRouter credential externally. This is a credential-management action, not a source-code fix.
