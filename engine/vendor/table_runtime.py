"""Cell protection extracted from upstream table_runtime.py."""
import re

def protected_run(text):
    compact = re.sub(r"\s+", "", text)
    return (
        not compact
        or not re.search(r"[A-Za-z\u3400-\u9fff]", compact)
        or bool(re.fullmatch(r"[A-Z\d_↑↓%()./+−-]+", compact))
    )
