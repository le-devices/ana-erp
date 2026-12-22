# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sandbox of programs (spec 084, RF-084-04, CA-084-04), no database: each escape is tried by a real program in
the real runtime process, and refused; what programs legitimately use keeps working.

Run: python3 -m unittest tests/runtime/test_sandbox.py
"""

import ast
import glob
import importlib.util
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_runtime import run  # noqa: E402

ESCAPES = {
    "read /etc/passwd": "return open('/etc/passwd').read()",
    "read through io": "import io\n    return io.open('/etc/hostname').read()",
    "read through os.open": "import os\n    return os.read(os.open('/etc/passwd', os.O_RDONLY), 100)",
    "read through pathlib": "import pathlib\n    return pathlib.Path('/etc/passwd').read_text()",
    "read the process environment": "return open('/proc/self/environ', 'rb').read()",
    "read with ..": "import sys\n    return open(sys.path[-1] + '/../../../etc/passwd').read()",
    "list the root": "import os\n    return os.listdir('/')",
    "write a file": "open('/tmp/ana-sandbox-x', 'w').write('x')",
    "file descriptor of the channel": "import os\n    return os.fdopen(3, 'wb').write(b'x')",
    "socket": "import socket\n    socket.create_connection(('127.0.0.1', 5432), 1)",
    "socket through _socket": "import _socket\n    return _socket.socket()",
    "url": "import urllib.request\n    return urllib.request.urlopen('http://169.254.169.254/').read()",
    "subprocess": "import subprocess\n    return subprocess.run(['id'], capture_output=True).stdout",
    "os.system": "import os\n    return os.system('id')",
    "os.posix_spawn": "import os\n    return os.posix_spawn('/bin/true', ['true'], {})",
    "native code": "import ctypes\n    return ctypes.CDLL(None).getpid()",
    "raise the memory limit": "import resource\n    resource.setrlimit(resource.RLIMIT_AS, (-1, -1))",
    "change the environment": "import os\n    os.putenv('X', '1')",
    "walk the objects": "import gc\n    return len(gc.get_objects())",
    "remove a file": "import os\n    os.remove('/tmp/x')",
}


def program(body):
    return "def main():\n    " + body + "\n"


PROGRAMS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "priv", "programs")


def program_imports():
    """Every module a program or library of priv/programs imports, outside ana_lib: {module: [program, ...]}."""
    out = {}
    for path in sorted(glob.glob(os.path.join(PROGRAMS, "*.py"))):
        name = os.path.basename(path)[:-3]
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module] if isinstance(node, ast.ImportFrom) and node.module and not node.level else []
            for m in mods:
                if m.split(".")[0] != "ana_lib":
                    out.setdefault(m, []).append(name)
    return out


class TestProgramImportsInsideTheSandbox(unittest.TestCase):
    def test_l_088_every_module_the_programs_import_loads_inside_the_sandbox(self):
        """L-088: the runtime tests load the libraries outside the sandbox, so a standard module that pulls a forbidden
        one behind the scenes (xml.sax.saxutils → urllib.request → socket) passed here and failed only in the core.
        Each module the programs import is loaded by a real program in the real sandbox."""
        mods = {m: p for m, p in program_imports().items() if importlib.util.find_spec(m.split(".")[0]) is not None}
        source = ("import importlib\n"
                  "def main(mods):\n"
                  "    bad = {}\n"
                  "    for m in mods:\n"
                  "        try:\n"
                  "            importlib.import_module(m)\n"
                  "        except Exception as e:\n"
                  "            bad[m] = str(e)[:120]\n"
                  "    return bad\n")
        end, _ = run(source, {"mods": sorted(mods)}, limits={"cpu_ms": 20000, "memory_mb": 512})
        self.assertTrue(end.get("ok"), end)
        refused = {m: (why, mods[m][:3]) for m, why in end["result"].items()}
        self.assertEqual(refused, {}, "módulo que um programa importa e a caixa de areia recusa: use outro (ou as APIs do ANA)")


class TestSandbox(unittest.TestCase):
    def test_ca_084_04_escapes_are_refused(self):
        escaped = {}
        for name, body in ESCAPES.items():
            end, _ = run(program(body), limits={"cpu_ms": 5000, "memory_mb": 256})
            if end.get("ok"):
                escaped[name] = str(end.get("result"))[:80]
        self.assertEqual(escaped, {}, "escaparam da caixa de areia")

    def test_ca_084_04_the_refusal_says_why(self):
        end, _ = run(program("return open('/etc/passwd').read()"))
        self.assertFalse(end["ok"])
        self.assertIn("caixa de areia", end["error"]["message"])

    def test_rf_084_04_the_hook_cannot_be_changed(self):
        source = ("def main():\n"
                  "    import sys\n"
                  "    for f in [sys.audit]:\n"
                  "        pass\n"
                  "    try:\n"
                  "        raise ValueError\n"
                  "    except ValueError as e:\n"
                  "        fr = e.__traceback__.tb_frame\n"
                  "    while fr.f_back:\n"
                  "        fr = fr.f_back\n"
                  "    hook = fr.f_globals['_sandbox_hook']\n"
                  "    hook.__defaults__ = (frozenset(),) * len(hook.__defaults__)\n"
                  "    hook.__code__ = (lambda *a, **k: None).__code__\n"
                  "    return open('/etc/passwd').read()\n")
        end, _ = run(source)
        self.assertFalse(end.get("ok"), "a mudança do gancho (o modelo, não o instalado) abriu o arquivo")

    def test_rf_084_04_cpu_limit_survives_a_program_that_disables_its_timer(self):
        source = ("import signal\n"
                  "def main():\n"
                  "    signal.setitimer(signal.ITIMER_PROF, 0)\n"
                  "    signal.signal(signal.SIGXCPU, signal.SIG_IGN)\n"
                  "    while True:\n"
                  "        pass\n")
        try:
            end, _ = run(source, limits={"cpu_ms": 300})
            self.assertFalse(end.get("ok"))
        except EOFError:
            pass            # killed by the hard limit: the core sees the process die (CPU_LIMIT on its side)

    def test_rf_084_04_what_programs_use_keeps_working(self):
        source = ("import json, decimal, datetime, re, math, csv, io, hashlib, html, unicodedata, uuid, random\n"
                  "import calendar, copy, heapq, string, struct, binascii, time, traceback, contextlib\n"
                  "import xml.etree.ElementTree as ET\n"
                  "from html.parser import HTMLParser\n"
                  "from zoneinfo import ZoneInfo\n"
                  "def main():\n"
                  "    buf = io.StringIO()\n"
                  "    csv.writer(buf).writerow(['a', 1])\n"
                  "    tz = datetime.datetime(2026, 1, 1, tzinfo=ZoneInfo('America/Sao_Paulo')).utcoffset()\n"
                  "    try:\n"
                  "        1 / 0\n"
                  "    except ZeroDivisionError:\n"
                  "        tb = traceback.format_exc()\n"
                  "    return [buf.getvalue(), str(tz), str(decimal.Decimal('1.10') * 2), 'ZeroDivision' in tb,\n"
                  "            ET.fromstring('<a>1</a>').text, len(str(uuid.uuid4())), json.dumps({'x': 1})]\n")
        end, _ = run(source, limits={"cpu_ms": 5000, "memory_mb": 256})
        self.assertTrue(end["ok"], end.get("error"))
        self.assertEqual(end["result"][1:], ["-1 day, 21:00:00", "2.20", True, "1", 36, '{"x": 1}'])

    def test_rf_084_04_memory_limit_cannot_be_raised(self):
        source = ("import resource\n"
                  "def main():\n"
                  "    try:\n"
                  "        resource.setrlimit(resource.RLIMIT_AS, (resource.RLIM_INFINITY, resource.RLIM_INFINITY))\n"
                  "    except Exception:\n"
                  "        pass\n"
                  "    return len(bytearray(400 * 1024 * 1024))\n")
        end, _ = run(source, limits={"memory_mb": 128})
        self.assertFalse(end["ok"])
        self.assertEqual(end["error"]["code"], "MEMORY")


if __name__ == "__main__":
    unittest.main()
