# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The runtime's own business errors (ana.Error, ana.ParamError) for the libraries the tests load without the sandbox.

A library finds `ana` among its globals (the sandbox puts it there). `ana_for(module, ...)` gives the modules that raise
an `ana` with the runtime's real error classes, so the code and the field a test checks are the ones the screen and the
API receive. It goes only into the modules given, never into sys.modules, where it would leak into other tests (L-094).
"""

import importlib.util
import os
import types

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_spec = importlib.util.spec_from_file_location("ana_runtime_errors", os.path.join(ROOT, "priv", "python", "ana_runtime.py"))
rt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rt)
Error, ParamError = rt.Error, rt.ParamError


def ana_for(*modules):
    ana = types.ModuleType("ana")
    ana.Error, ana.ParamError = Error, ParamError
    for m in modules:
        m.ana = ana
    return ana
