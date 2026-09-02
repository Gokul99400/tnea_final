"""Probe: find lines with double-escaped backslashes (potential broken regex)."""
import io

lines = io.open("chatbot.py", encoding="utf-8", errors="ignore").read().splitlines()
hits = []
for i, ln in enumerate(lines, 1):
    if r"\\" in ln:
        hits.append(i)
print("lines containing literal double backslash:", hits)

# Print the exact chars around each hit line (line: [repreview])
for i, ln in enumerate(lines, 1):
    if r"\\" in ln:
        idx = ln.find(r"\\")
        print(i, "|", repr(ln[max(0, idx - 40): idx + 40]))