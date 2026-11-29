"""
One-shot fix script for components/styles.py:
  1. Replace all mojibake emoji/symbol sequences with correct Unicode.
  2. Add a prominent PAUSED banner in render_guardian_panel().
  3. Collapse repetitive Overpass warnings into one notice + expandable detail.
  4. Confirm no WARN references remain (should already be CAUTION).

Run from she-route/ directory:
  python fix_styles_encoding.py
"""
import pathlib, sys

TARGET = pathlib.Path(__file__).parent / "components" / "styles.py"

# ------------------------------------------------------------------
# 1. Load file as UTF-8 text
# ------------------------------------------------------------------
text = TARGET.read_text(encoding="utf-8")

# ------------------------------------------------------------------
# 2. Mojibake → correct Unicode replacements
#    These are UTF-8 byte sequences that were mis-decoded as Latin-1
#    and then re-encoded as UTF-8, producing the garbled characters.
# ------------------------------------------------------------------
REPLACEMENTS = [
    # middle dot / interpunct
    ("\u00c2\u00b7", "\u00b7"),           # Â· → ·
    # em dash
    ("\u00e2\u0080\u0093", "\u2013"),     # â€" → – (en dash)
    ("\u00e2\u0080\u0094", "\u2014"),     # â€" → — (em dash, alternate)
    # ellipsis
    ("\u00e2\u0080\u00a6", "\u2026"),     # â€¦ → …
    # 🛡️  U+1F6E1 U+FE0F  (shield)
    ("\u00f0\u009f\u009b\u00a1\u00ef\u00b8\u008f", "\U0001f6e1\ufe0f"),
    # ℹ️   U+2139 U+FE0F  (info)
    ("\u00e2\u0084\u00b9\u00ef\u00b8\u008f", "\u2139\ufe0f"),
    # 🚨  U+1F6A8  (rotating light)
    ("\u00f0\u009f\u009a\u00a8", "\U0001f6a8"),
    # 📍  U+1F4CD  (round pushpin)
    ("\u00f0\u009f\u0093\u008d", "\U0001f4cd"),
    # 🔒  U+1F512  (lock)
    ("\u00f0\u009f\u0094\u0092", "\U0001f512"),
    # ⚠️   U+26A0 U+FE0F  (warning)
    ("\u00e2\u009a\u00a0\u00ef\u00b8\u008f", "\u26a0\ufe0f"),
    # ✅  U+2705  (white check mark)
    ("\u00e2\u009c\u0085", "\u2705"),
    # 🆘  U+1F198  (SOS)
    ("\u00f0\u009f\u0086\u0098", "\U0001f198"),
    # ⏸️   U+23F8 U+FE0F  (pause)
    ("\u00e2\u00b8\u008f", "\u23f8\ufe0f"),          # shorter form seen in source
    ("\u00e2\u00b8\u008e\u00ef\u00b8\u008f", "\u23f8\ufe0f"),
    # ▶️   U+25B6 U+FE0F  (play)
    ("\u00e2\u0096\u00b6\u00ef\u00b8\u008f", "\u25b6\ufe0f"),
    # 🏁  U+1F3C1  (chequered flag)
    ("\u00f0\u009f\u008f\u0081", "\U0001f3c1"),
    # 📡  U+1F4E1  (satellite antenna)
    ("\u00f0\u009f\u0093\u00a1", "\U0001f4e1"),
    # 🔗  U+1F517  (link)
    ("\u00f0\u009f\u0094\u0097", "\U0001f517"),
    # 👁️   U+1F441 U+FE0F  (eye)
    ("\u00f0\u009f\u0091\u0081\u00ef\u00b8\u008f", "\U0001f441\ufe0f"),
    # 🚫  U+1F6AB  (no entry sign)
    ("\u00f0\u009f\u009a\u00ab", "\U0001f6ab"),
    # ➕  U+2795  (heavy plus)
    ("\u00e2\u009e\u0095", "\u2795"),
    # ⏹️   U+23F9 U+FE0F  (stop)
    ("\u00e2\u00b9\u00ef\u00b8\u008f", "\u23f9\ufe0f"),          # shorter form
    ("\u00e2\u00b9\u008f\u00ef\u00b8\u008f", "\u23f9\ufe0f"),
]

original = text
for bad, good in REPLACEMENTS:
    text = text.replace(bad, good)

changes_encoding = text != original
print(f"Encoding fixes applied: {changes_encoding}")

# ------------------------------------------------------------------
# 3. Confirm no WARN colour references remain
# ------------------------------------------------------------------
# Replace all undefined WARN colour references
warn_count = text.count("else WARN")
text = text.replace("else WARN", "else CAUTION")
print(f"WARN references corrected: {warn_count}")
# ------------------------------------------------------------------
# 4. Add prominent PAUSED banner after st_color assignment in
#    render_guardian_panel()
# ------------------------------------------------------------------
PAUSED_BANNER_TARGET = (
    "    st_color = SAFE if st_val == \"active\" else CAUTION\n"
    "\n"
    "    with st.container(border=True):"
)
PAUSED_BANNER_REPLACEMENT = (
    "    st_color = SAFE if st_val == \"active\" else CAUTION\n"
    "\n"
    "    if st_val == \"paused\":\n"
    "        st.warning(\n"
    "            \"\u23f8\ufe0f **Guardian session is PAUSED** \u2014 timed check-ins are suspended \"\n"
    "            \"and monitoring is not active. Use the \u25b6\ufe0f\u00a0Resume button below to restart monitoring.\"\n"
    "        )\n"
    "\n"
    "    with st.container(border=True):"
)

if PAUSED_BANNER_TARGET in text:
    text = text.replace(PAUSED_BANNER_TARGET, PAUSED_BANNER_REPLACEMENT)
    print("PAUSED banner inserted")
else:
    print("WARNING: PAUSED banner target not found — check manually")

# ------------------------------------------------------------------
# 5. Collapse repetitive Overpass warnings in render_safe_arrival_panel
#    Replace the flat warning loop with a deduplicated notice + expander
# ------------------------------------------------------------------
OLD_WARNINGS = (
    "        for w in arrival_data.get(\"warnings\") or []:\n"
    "            st.warning(f\"\u26a0\ufe0f {w}\")\n"
)
NEW_WARNINGS = (
    "        _raw_warnings = arrival_data.get(\"warnings\") or []\n"
    "        _overpass_msgs = [w for w in _raw_warnings if \"overpass\" in w.lower() or \"502\" in w or \"upstream\" in w.lower() or \"external\" in w.lower()]\n"
    "        _other_warnings = [w for w in _raw_warnings if w not in _overpass_msgs]\n"
    "        if _overpass_msgs:\n"
    "            st.warning(\n"
    "                \"\u26a0\ufe0f External facility data (Overpass API) is temporarily unavailable. \"\n"
    "                \"Nearby facility counts shown above may be incomplete. Retrieval will retry on the next page load.\"\n"
    "            )\n"
    "            with st.expander(\"\u2139\ufe0f Facility data diagnostics\", expanded=False):\n"
    "                for w in _overpass_msgs:\n"
    "                    st.caption(w)\n"
    "        for w in _other_warnings:\n"
    "            st.warning(f\"\u26a0\ufe0f {w}\")\n"
)

if OLD_WARNINGS in text:
    text = text.replace(OLD_WARNINGS, NEW_WARNINGS)
    print("Overpass warning deduplication applied")
else:
    print("WARNING: Overpass warning target not found — check manually")

# ------------------------------------------------------------------
# 6. Write back as clean UTF-8
# ------------------------------------------------------------------
TARGET.write_text(text, encoding="utf-8")
print(f"\nDone. Wrote {TARGET}")
