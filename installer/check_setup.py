"""Stops the build if the setup file would carry anything that is not the program or its own source code.

A file left in the project folder must never travel with the program. This reads the list of files Inno Setup
itself says it packed ("Compressing: <path>"), so it checks what is really inside, not what the script meant to put there.
    python installer\\check_setup.py <the ISCC output> <the setup file>
If a file does not belong, it is named, the setup file is deleted and the exit code is 1."""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
# the source code that goes along (AGPL-3.0); anything else in the project folder is private until it is added here
SOURCE = [r"LICENSE", r"README\.md", r"\.gitignore", r"main\.py", r"pytest\.ini", r"requirements(-dev)?\.txt", r"(ui|pdfcore|tests|tools)/\w+\.py",
          r"installer/(README_FIRST\.txt|build\.cmd|release\.cmd|pahinapdf\.(iss|spec)|check_setup\.py)", r"resources/(app\.ico|tick\.png)"]
PROGRAM = "dist/PahinaPDF/"
DOCUMENT = re.compile(r"\.(pdf|docx?|xls[xmb]?|pptx?|csv|jpe?g|png|tiff?|bmp|heic|zip|msg|eml|ini|env|pfx|key)$", re.I)
# documents and pictures that come with the libraries the program is built from
LIBRARY = [r"_internal/docx/templates/.*", r"_internal/base_library\.zip", r"_internal/resources/tick\.png"]


def packed(log: str) -> list[str]:
    """The files Inno Setup packed, as full paths."""
    return [os.path.normpath(p.strip()) for p in re.findall(r"^\s*Compressing: (.+)$", log, re.M)]


def private(paths: list[str], root: str = ROOT) -> list[str]:
    """The packed files that must not be in a setup file."""
    bad = []
    for path in paths:
        name = os.path.relpath(path, root).replace("\\", "/")
        if name.startswith(PROGRAM):
            inside = name[len(PROGRAM):]
            ok = not DOCUMENT.search(inside) or any(re.fullmatch(p, inside) for p in LIBRARY)
        else:
            ok = any(re.fullmatch(p, name) for p in SOURCE)
        if not ok:
            bad.append(name)
    return bad


def main(argv) -> int:
    with open(argv[1], encoding="utf-8", errors="replace") as f:
        files = packed(f.read())
    bad = private(files)
    if files and not bad:
        print(f"Setup contents checked: {len(files)} files, nothing private.")
        return 0
    print("STOP: these files do not belong in the setup file:" if bad else "STOP: no list of packed files was found, so the setup file could not be checked.")
    for name in bad:
        print("  " + name)
    if os.path.exists(argv[2]):
        os.remove(argv[2])
        print(f"Deleted {argv[2]}")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
