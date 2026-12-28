#!/usr/bin/env python3
import subprocess, sys
cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--onefile", "--windowed",
       "--name", "puppy-archive", "--collect-all", "archivecore", "puppy_archive.py"]
print("Running:", " ".join(cmd)); raise SystemExit(subprocess.call(cmd))
