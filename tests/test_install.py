"""A damaged or incomplete install gives a plain-English message, not a Python traceback. Run: python tests/test_install.py"""
import shutil, subprocess, sys, tempfile
from pathlib import Path
SRC = Path(__file__).resolve().parent.parent

def install(damage=None):
    d = Path(tempfile.mkdtemp())
    for f in ["watcher.py", "ui.py", "jobdb.py", "companies.csv", "preferences.yaml"]: shutil.copy(SRC / f, d / f)
    shutil.copytree(SRC / "web", d / "web"); (d / "state").mkdir()
    if damage: damage(d)
    return d
def run(d, *args):
    r = subprocess.run([sys.executable, *args], cwd=d, capture_output=True, text=True, timeout=30)
    return r.returncode, r.stdout + r.stderr

# 1) the mistake seen in the field: companies.csv copied over jobdb.py
d = install(lambda d: shutil.copy(d / "companies.csv", d / "jobdb.py"))
for script in ["watcher.py", "ui.py"]:
    code, text = run(d, script, "--help")
    assert code != 0 and "can't load jobdb.py" in text and "from job-watcher.zip" in text and "Traceback" not in text, (script, text)
# 2) jobdb.py missing altogether
d = install(lambda d: (d / "jobdb.py").unlink())
for script in ["watcher.py", "ui.py"]:
    code, text = run(d, script, "--help")
    assert code != 0 and "can't load jobdb.py" in text and "ModuleNotFoundError" in text and "Traceback" not in text, (script, text)
# 3) the 'web' folder was not copied: the UI must say so at startup (it used to start, then fail on every page load)
d = install(lambda d: shutil.rmtree(d / "web"))
code, text = run(d, "ui.py", "--no-browser", "--port", "8799")
assert code != 0 and "index.html" in text and "'web' folder" in text and "job-watcher.zip" in text and "Traceback" not in text, text
assert run(d, "watcher.py", "--help")[0] == 0                                  # the watcher doesn't need the web folder
# 4) an intact install starts
d = install()
for script in ["watcher.py", "ui.py"]:
    code, text = run(d, script, "--help")
    assert code == 0 and "usage" in text.lower(), (script, text)
print("damaged / incomplete installs get a plain message; an intact one starts ok")
print("\nALL INSTALL TESTS PASSED")
