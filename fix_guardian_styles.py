
from pathlib import Path

print("Starting SHE-Route Guardian UI repair...")

# Exact target file
p = Path(r"C:\Users\Suhayel\Desktop\she-route\she-route\components\styles.py")

if not p.exists():
    print("ERROR: styles.py was not found.")
    raise SystemExit(1)

print("Reading styles.py...")
content = p.read_text(encoding="utf-8")

# Repair corrupted Unicode strings
corrupted_map = {
    'ðŸ›¡ï¸': '🛡️',
    'â„¹ï¸': 'ℹ️',
    'ðŸš¨': '🚨',
    'ðŸ“': '📍',
    'ðŸ”’': '🔒',
    'âš\xa0ï¸': '⚠️',
    'âš ï¸': '⚠️',
    'âœ…': '✅',
    'ðŸ†˜': '🆘',
    'â ¸ï¸': '⏸️',
    'â–¶ï¸': '▶️',
    'ðŸ“¡': '📡',
    'ðŸ”—': '🔗',
    'ðŸ‘ ï¸': '👁️',
    'ðŸš«': '🚫',
    'âž•': '➕',
    'â ¹ï¸': '⏹️',
    'â€”': '—',
    'Â·': '·',
    'â”€': '─',
}

print("Repairing corrupted symbols...")

for old, new in corrupted_map.items():
    content = content.replace(old, new)

# Clarify historical escalation records
content = content.replace(
    "Logged Guardian Escalations",
    "Historical Logged Escalations"
)

old_text = """st.warning(
                        f"**{esc['escalation_type'].replace('_', ' ').title()}** (`{esc['created_at'][:19]} UTC`)"""

new_text = """st.info(
                        f"📋 [Historical Log] **{esc['escalation_type'].replace('_', ' ').title()}** (`{esc['created_at'][:19]} UTC`)"""

if old_text in content:
    content = content.replace(old_text, new_text)
    print("Historical escalation display updated.")
else:
    print("NOTE: Escalation display pattern differed; left unchanged.")

# Correct any remaining WARN references
content = content.replace("WARN", "CAUTION")

print("Saving styles.py...")
p.write_text(content, encoding="utf-8")

print("Checking Python syntax...")

import py_compile
py_compile.compile(str(p), doraise=True)

print("SUCCESS: Guardian UI repair saved and syntax check passed.")
