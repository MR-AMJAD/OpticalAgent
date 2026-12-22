"""Install the OpticalAgent packages from the source repositories, without a package index for them.

Put the four repositories side by side in one folder:

    folder/
      OpticalAgent/            (contains packages/opticalagent-core)
      ThreePhotonSim/
      WavefrontLab/
      OptoMechanicalDesigner/

then run, with the Python environment you want to install into:

    python OpticalAgent/tools/install_local.py                     everything
    python OpticalAgent/tools/install_local.py --only wavefrontlab  one library and the core
    python OpticalAgent/tools/install_local.py --editable          development install
    python OpticalAgent/tools/install_local.py --cad               with CadQuery for STEP export
    python OpticalAgent/tools/install_local.py --wheelhouse DIR    offline: numpy, setuptools (and more) from DIR only
    python OpticalAgent/tools/install_local.py --print             show the pip command without running it

The script only checks the folders and runs one `pip install` command; docs/INSTALL.md shows that command for manual use.
Standard library only.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

# distribution: (folder relative to the common root, distributions it needs from this family)
PACKAGES = {
    "opticalagent-core": ("OpticalAgent/packages/opticalagent-core", ()),
    "threephotonsim": ("ThreePhotonSim", ("opticalagent-core",)),
    "wavefrontlab": ("WavefrontLab", ("opticalagent-core",)),
    "optomechanicaldesigner": ("OptoMechanicalDesigner", ("opticalagent-core",)),
    "opticalagent": ("OpticalAgent", ("opticalagent-core", "threephotonsim", "wavefrontlab", "optomechanicaldesigner")),
}


def needed(names):
    """The chosen distributions with everything they need, in installation order."""
    want = set()
    for n in names:
        want |= {n, *PACKAGES[n][1]}
    return [n for n in PACKAGES if n in want]


def project_name(folder: Path) -> str:
    text = (folder / "pyproject.toml").read_text(encoding="utf-8")
    m = re.search(r'^name\s*=\s*"([^"]+)"', text, re.M)
    return m.group(1) if m else ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Install the OpticalAgent packages from the source repositories.")
    ap.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2],
                    help="folder that holds the four repositories (default: the folder above this repository)")
    ap.add_argument("--only", nargs="+", choices=list(PACKAGES), default=["opticalagent"],
                    help="distributions to install; what they need is added (default: opticalagent, i.e. all five)")
    ap.add_argument("--editable", action="store_true", help="development install: changes to the sources take effect directly")
    ap.add_argument("--cad", action="store_true", help="also install CadQuery for STEP export (optomechanicaldesigner[cad])")
    ap.add_argument("--wheelhouse", type=Path, help="offline: take numpy, setuptools and other dependencies from this folder only")
    ap.add_argument("--print", dest="show", action="store_true", help="print the pip command and stop")
    a = ap.parse_args(argv)

    names = needed(a.only)
    problems, targets = [], []
    for n in names:
        folder = (a.root / PACKAGES[n][0]).resolve()
        if not (folder / "pyproject.toml").is_file():
            problems.append(f"{n}: no pyproject.toml in {folder}")
        elif project_name(folder) != n:
            problems.append(f"{n}: {folder} contains '{project_name(folder)}'")
        else:
            extra = "[cad]" if a.cad and n == "optomechanicaldesigner" else ""
            targets += (["-e"] if a.editable else []) + [str(folder) + extra]
    if a.wheelhouse and not a.wheelhouse.is_dir():
        problems.append(f"wheelhouse {a.wheelhouse} is not a folder")
    if problems:
        print("Cannot install:\n  " + "\n  ".join(problems), file=sys.stderr)
        print(f"Expected the repositories side by side in {a.root.resolve()}; see docs/INSTALL.md.", file=sys.stderr)
        return 2

    cmd = [sys.executable, "-m", "pip", "install", "--disable-pip-version-check"]
    if a.wheelhouse:
        cmd += ["--no-index", "--find-links", str(a.wheelhouse.resolve())]
    cmd += targets
    print(" ".join(f'"{c}"' if " " in c else c for c in cmd), flush=True)
    if a.show:
        return 0
    code = subprocess.call(cmd)
    if code == 0:
        print("Installed: " + ", ".join(names))
    return code


if __name__ == "__main__":
    sys.exit(main())
