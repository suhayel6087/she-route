"""
SHE-Route root launcher.
Allows running `streamlit run app.py` directly from either the workspace root or the inner she-route folder.
"""
import sys
from pathlib import Path

_root = Path(__file__).resolve().parent
_project_dir = _root / "she-route"
if _project_dir.exists() and str(_project_dir) not in sys.path:
    sys.path.insert(0, str(_project_dir))

for _p in [
    _root / ".venv" / "Lib" / "site-packages",
    _project_dir / ".venv" / "Lib" / "site-packages",
    _project_dir / ".venv-1" / "Lib" / "site-packages",
]:
    if _p.exists() and str(_p) not in sys.path:
        sys.path.append(str(_p))

if __name__ == "__main__":
    import runpy
    _target_app = _project_dir / "app.py"
    runpy.run_path(str(_target_app), run_name="__main__")

