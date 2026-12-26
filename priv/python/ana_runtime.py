# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ANA program runtime (specs 002 and 004).

Isolated process started by the Erlang core as a {packet, 4} port. It speaks
only the protocol described in specs/002-python-runtime/plan.md: JSON frames
with a 4-byte big-endian length prefix on stdin/stdout. It holds no database
credentials: every data access is requested from the core.

Each process serves a single execution (or inspection) and exits.
"""

import base64
import bdb
import builtins
import datetime
import decimal
import importlib.abc
import importlib.machinery
import io
import json
import linecache
import os
import re
import signal
import struct
import sys
import time
import traceback
import types

REPR_MAX = 200          # RF-004-02
MAX_VARIABLES = 100     # RF-004-02
FILE_PREFIX = "<ana:"


# ---------------------------------------------------------------------------
# Isolation (RNF-002-01)
# ---------------------------------------------------------------------------

def apply_limits(memory_mb, cpu_s):
    try:
        import resource
    except ImportError:  # pragma: no cover - platforms without resource
        return
    limits = [
        (getattr(resource, "RLIMIT_AS", None), memory_mb * 1024 * 1024),
        (getattr(resource, "RLIMIT_CPU", None), cpu_s),
        (getattr(resource, "RLIMIT_NOFILE", None), 64),
        (getattr(resource, "RLIMIT_FSIZE", None), 16 * 1024 * 1024),
        (getattr(resource, "RLIMIT_CORE", None), 0),
    ]
    for res, value in limits:
        if res is None or value < 0:
            continue
        try:
            _, hard = resource.getrlimit(res)
            if hard != resource.RLIM_INFINITY:
                value = min(value, hard)
            resource.setrlimit(res, (value, hard))
        except (ValueError, OSError):
            pass
    # Forbid fork/exec from programs (does not apply to root).
    nproc = getattr(resource, "RLIMIT_NPROC", None)
    if nproc is not None and os.getuid() != 0:
        try:
            resource.setrlimit(nproc, (0, resource.getrlimit(nproc)[1]))
        except (ValueError, OSError):
            pass


# Spec 084 (RF-084-04, CA-084-04): the sandbox of a program. The process already has no credentials, no core
# environment and no fork (RNF-002-01); from here on, before the program's first line, a permanent audit hook
# (PEP 578: it cannot be removed) refuses what only the ANA APIs may do — files outside the Python library,
# sockets, processes, native code, raising the limits back, changing the environment. The values it needs are
# bound as default arguments and constants (changing them is itself an audited event) and it reads no global name,
# so a program cannot swap what the hook relies on.
SANDBOX_DENY = frozenset({
    "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty", "pty.spawn",
    "os.kill", "os.killpg", "signal.pthread_kill", "resource.setrlimit", "resource.prlimit", "os.putenv",
    "os.unsetenv", "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.link", "os.symlink",
    "os.truncate", "os.utime", "os.chdir", "os.chroot", "os.chflags", "os.lchflags", "os.setxattr",
    "os.removexattr", "os.listxattr", "os.getxattr", "os.mkfifo", "os.mknod", "fcntl.ioctl", "fcntl.fcntl",
    "fcntl.flock", "fcntl.lockf", "sys._current_frames", "sys.unraisablehook", "webbrowser.open",
    "gc.get_objects", "gc.get_referrers", "gc.get_referents",
})
SANDBOX_DENY_PREFIX = ("socket.", "ctypes.", "shutil.", "winreg.", "msvcrt.", "_winapi.", "urllib.", "ftplib.",
                       "smtplib.", "poplib.", "imaplib.", "nntplib.", "telnetlib.", "http.client.")
SANDBOX_DENY_IMPORT = frozenset({"_posixsubprocess", "_ctypes", "ctypes", "_socket", "socket", "subprocess",
                                 "multiprocessing", "_multiprocessing", "mmap", "pty", "termios", "_xxsubinterpreters",
                                 "_xxinterpchannels", "_interpreters", "readline"})


def sandbox_roots():
    """Where a program may read: the Python library the core starts (stdlib, and the site packages when
    ANA_PY_SITE allows them) and the time zone database. Never the core, its data or the system."""
    roots = [p.rstrip("/") + "/" for p in sys.path if p.startswith("/") and not p.endswith(".zip")]
    roots += [p for p in sys.path if p.endswith(".zip")]
    roots.append("/usr/share/zoneinfo/")
    return tuple(roots)


def _sandbox_hook(event, args, _deny=SANDBOX_DENY, _prefix=SANDBOX_DENY_PREFIX, _imports=SANDBOX_DENY_IMPORT,
                  _roots=(), _str=str, _bytes=bytes, _type=type, _int=int, _len=len, _err=PermissionError,
                  _write=0o3 | 0o100 | 0o1000 | 0o2000, _hook=None):
    """Runs on every audited event of the program's process (installed by install_sandbox)."""
    if event in _deny or event.startswith(_prefix):
        raise _err("ANA: operação fora da caixa de areia (" + event + "): use as APIs do ANA")
    if event == "import":
        name = args[0]
        if _type(name) is _str and name.partition(".")[0] in _imports:
            raise _err("ANA: módulo fora da caixa de areia (" + name + "): use as APIs do ANA")
        return
    if event == "open" or event == "os.listdir" or event == "os.scandir":
        path = args[0] if _len(args) else None
        if _type(path) is _bytes:
            path = path.decode("utf-8", "replace")
        if event == "open":
            mode = args[1] if _len(args) > 1 else None
            flags = args[2] if _len(args) > 2 else 0
            if (_type(mode) is _str and ("w" in mode or "a" in mode or "x" in mode or "+" in mode)) or \
                    (_type(flags) is _int and flags & _write):
                raise _err("ANA: escrever no disco do servidor fica fora da caixa de areia: use ana.files")
        if _type(path) is not _str or not path.startswith("/") or "/../" in path or path.endswith("/..") \
                or "/./" in path or "//" in path or "\x00" in path:
            raise _err("ANA: arquivo fora da caixa de areia: use ana.files")
        probe = path if path.endswith("/") else path + "/"
        for root in _roots:
            if path.startswith(root) or probe == root or (root.endswith(".zip") and path == root):
                return
        raise _err("ANA: arquivo fora da caixa de areia: use ana.files")
    if event == "object.__setattr__" and args[0] is _hook:
        raise _err("ANA: a caixa de areia não pode ser alterada")
    if event == "mmap.__new__" and args[0] != -1:
        raise _err("ANA: mapear arquivo fica fora da caixa de areia")


def install_sandbox():
    """Permanent for the process (one process per execution): after this, the program's code runs."""
    hook = types.FunctionType(_sandbox_hook.__code__, {"__builtins__": {}}, "_sandbox_hook",
                              _sandbox_hook.__defaults__[:3] + (sandbox_roots(),) + _sandbox_hook.__defaults__[4:])
    # The hook refuses changes to itself; it needs to know itself for that, bound before it is active.
    hook.__defaults__ = hook.__defaults__[:-1] + (hook,)
    sys.addaudithook(hook)


class CpuLimitExceeded(BaseException):
    """Raised when the execution exhausts its CPU budget (RF-012-06).

    BaseException on purpose: user code catching `Exception` cannot swallow it.
    """


def _cpu_seconds():
    import resource
    u = resource.getrusage(resource.RUSAGE_SELF)
    return u.ru_utime + u.ru_stime


def _on_cpu_limit(signum, frame):
    raise CpuLimitExceeded()


def apply_execution_limits(limits):
    """Per-execution limits (spec 012, RNF-012-01), applied by the OS.

    CPU: precise budget with ITIMER_PROF (process CPU time) plus RLIMIT_CPU as
    a hard backstop. Memory: RLIMIT_AS. Returns the CPU baseline for usage.
    """
    baseline = _cpu_seconds()
    try:
        import resource
    except ImportError:  # pragma: no cover
        return baseline
    cpu_ms = limits.get("cpu_ms")
    if cpu_ms:
        signal.signal(signal.SIGPROF, _on_cpu_limit)
        signal.signal(signal.SIGXCPU, _on_cpu_limit)
        signal.setitimer(signal.ITIMER_PROF, cpu_ms / 1000.0)
        try:
            _, hard = resource.getrlimit(resource.RLIMIT_CPU)
            soft = int(baseline + cpu_ms / 1000.0) + 2
            if hard != resource.RLIM_INFINITY:
                soft = min(soft, hard)
            resource.setrlimit(resource.RLIMIT_CPU, (soft, hard))
        except (ValueError, OSError):
            pass
    memory_mb = limits.get("memory_mb")
    if memory_mb:
        try:
            _, hard = resource.getrlimit(resource.RLIMIT_AS)
            value = memory_mb * 1024 * 1024
            if hard != resource.RLIM_INFINITY:
                value = min(value, hard)
            resource.setrlimit(resource.RLIMIT_AS, (value, hard))
        except (ValueError, OSError):
            pass
    lock_limits(resource)
    return baseline


def lock_limits(resource):
    """Spec 084 (RF-084-04): the hard limit takes the value of the soft one, so the program cannot raise it back
    (a process without privileges only lowers a hard limit). CPU keeps one second over the soft limit: the soft one
    raises CPU_LIMIT, the hard one kills a program that ignored it."""
    for name, extra in (("RLIMIT_AS", 0), ("RLIMIT_CPU", 1), ("RLIMIT_NOFILE", 0), ("RLIMIT_FSIZE", 0),
                        ("RLIMIT_NPROC", 0), ("RLIMIT_CORE", 0)):
        res = getattr(resource, name, None)
        if res is None:
            continue
        try:
            soft, hard = resource.getrlimit(res)
            if soft == resource.RLIM_INFINITY:
                continue
            target = soft + extra
            if hard == resource.RLIM_INFINITY or target < hard:
                resource.setrlimit(res, (soft, target))
        except (ValueError, OSError):
            pass


def usage(baseline):
    try:
        import resource
        u = resource.getrusage(resource.RUSAGE_SELF)
        return {"cpu_ms": int((u.ru_utime + u.ru_stime - baseline) * 1000), "max_rss_kb": int(u.ru_maxrss)}
    except Exception:  # noqa: BLE001
        return {"cpu_ms": 0, "max_rss_kb": 0}


# ---------------------------------------------------------------------------
# Protocol
# ---------------------------------------------------------------------------

class ChannelClosed(Exception):
    pass


def _json_default(obj):
    if isinstance(obj, decimal.Decimal):
        # Always text: exact precision and a stable type for JSON consumers;
        # the core converts it back to numeric.
        return str(obj)
    if isinstance(obj, (datetime.datetime, datetime.date, datetime.time)):
        return obj.isoformat()
    if isinstance(obj, (set, frozenset, tuple)):
        return list(obj)
    if isinstance(obj, bytes):
        return obj.decode("utf-8", "replace")
    raise TypeError(f"type {type(obj).__name__} is not JSON serializable")


def to_json(obj):
    return json.dumps(obj, default=_json_default, ensure_ascii=False, separators=(",", ":"))


class Channel:
    def __init__(self, stream_in, stream_out):
        self._in = stream_in
        self._out = stream_out
        self._seq = 0
        self.usage_baseline = None
        self.sql_seconds = 0.0          # time waiting for SQL answers (profile, spec 019)

    def send(self, msg):
        if msg.get("type") == "end" and self.usage_baseline is not None:
            signal.setitimer(signal.ITIMER_PROF, 0)
            msg = dict(msg, usage=usage(self.usage_baseline))
        data = to_json(msg).encode("utf-8")
        self._out.write(struct.pack(">I", len(data)) + data)
        self._out.flush()

    def _read(self, n):
        parts = []
        while n:
            chunk = self._in.read(n)
            if not chunk:
                raise ChannelClosed()
            parts.append(chunk)
            n -= len(chunk)
        return b"".join(parts)

    def receive(self):
        (size,) = struct.unpack(">I", self._read(4))
        return json.loads(self._read(size).decode("utf-8"))

    # Spec 081 (D5): while a routine's check runs, only reading reaches the core.
    CHECK_OPS = frozenset({"sql", "savepoint", "can_run", "value", "library_source"})
    check_only = False

    def request(self, op, args):
        """Synchronous request to the core; returns the value or raises Error."""
        if self.check_only and op not in self.CHECK_OPS:
            raise Error("CHECK_READ_ONLY", f"a conferência da rotina só lê: {op} não é permitido")
        self._seq += 1
        my_id = self._seq
        t0 = time.perf_counter() if op in ("sql", "sql_batch") else None
        try:
            return self._request(my_id, op, args)
        finally:
            if t0 is not None:
                self.sql_seconds += time.perf_counter() - t0

    def _request(self, my_id, op, args):
        self.send({"type": "request", "id": my_id, "op": op, "args": args})
        while True:
            msg = self.receive()
            kind = msg.get("type")
            if kind == "response" and msg.get("id") == my_id:
                if msg.get("ok"):
                    return msg.get("value")
                raise error_from_map(msg.get("error") or {})
            if kind == "cancel":
                raise SystemExit(1)
            # Any other message at this point is discarded.


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class Error(Exception):
    """Business error: rolls back the execution transaction (RF-002-05)."""

    def __init__(self, code, message="", data=None):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = str(code)
        self.message = str(message)
        self.data = data

    def as_map(self):
        m = {"code": self.code, "message": self.message}
        if self.data is not None:
            m["data"] = self.data
        return m


# Business rules enforced by the database raise "CODE: message" (check_violation or
# raise_exception): the code reaches the caller like any business error.
_DB_RULE = re.compile(r"([A-Z][A-Z0-9_]{2,40}): (.+)", re.S)


class SqlError(Error):
    def __init__(self, message, sqlstate=None, detail=None):
        if sqlstate == "25006":
            # Spec 009 (RF-009-05): the license is in restricted mode, executions are read-only.
            super().__init__("LICENSE_RESTRICTED", "licença vencida ou inválida: o ERP está somente para consulta "
                             "(peça ao administrador para instalar a licença)", {"sqlstate": sqlstate})
            self.sqlstate = sqlstate
            return
        if sqlstate == "42501" and "row-level security" in (message or ""):
            # Spec 009 (D10): the document falls outside the user's data scope.
            super().__init__("DATA_SCOPE", "o registro fica fora dos dados que você pode ver (centro de custo, carteira ou projetos)",
                             {"sqlstate": sqlstate})
            self.sqlstate = sqlstate
            return
        # A business rule of the database ("CODE: message", raised by our functions and triggers) keeps its code
        # whatever SQLSTATE it was raised with (check_violation, insufficient_privilege, no_data_found…): the
        # messages PostgreSQL writes itself are lowercase and never take this form (lessons register, L-002).
        rule = _DB_RULE.fullmatch(message or "") if sqlstate else None
        if rule:
            super().__init__(rule.group(1), rule.group(2), {"sqlstate": sqlstate, "detail": detail})
        else:
            super().__init__("SQL", message, {"sqlstate": sqlstate, "detail": detail})
        self.sqlstate = sqlstate


class ParamError(Error):
    def __init__(self, message, field=None):
        super().__init__("INVALID_PARAMETER", message, {"field": field} if field else None)


def error_from_map(m):
    code = m.get("code", "ERROR")
    if code == "SQL":
        return SqlError(m.get("message", ""), m.get("sqlstate"), m.get("detail"))
    return Error(code, m.get("message", ""), m.get("data"))


# ---------------------------------------------------------------------------
# SQL result conversion
# ---------------------------------------------------------------------------

def _to_date(v):
    return datetime.date.fromisoformat(v)


def _to_timestamp(v):
    if v.endswith("Z"):
        v = v[:-1] + "+00:00"
    return datetime.datetime.fromisoformat(v)


def _to_time(v):
    return datetime.time.fromisoformat(v)


def _to_local_timestamp(v):
    """Issue #57: a timestamptz comes from the core in UTC; the program sees it in the installation's zone (the TZ of
    this process), so a message or a report says "17:41", the time people booked, and not "20:41". Same instant."""
    return _to_timestamp(v).astimezone()


CONVERTERS = {
    "numeric": decimal.Decimal,
    "date": _to_date,
    "timestamp": _to_timestamp,
    "timestamptz": _to_local_timestamp,
    "time": _to_time,
}


def build_rows(result):
    """Turn compact {columns, rows} into a list of typed dicts."""
    columns = result.get("columns") or []
    names = [c["name"] for c in columns]
    conv = [CONVERTERS.get(c.get("type")) for c in columns]
    out = []
    for row in result.get("rows") or []:
        rec = {}
        for name, f, v in zip(names, conv, row):
            rec[name] = f(v) if (f is not None and v is not None) else v
        out.append(rec)
    return out


# ---------------------------------------------------------------------------
# Output (RF-002-06, RNF-002-06)
# ---------------------------------------------------------------------------

class Output(io.TextIOBase):
    def __init__(self, channel, limit):
        self._channel = channel
        self._buf = []
        self._buf_size = 0
        self._remaining = limit
        self._truncated = False

    def writable(self):
        return True

    def write(self, text):
        if not isinstance(text, str):
            text = str(text)
        self._buf.append(text)
        self._buf_size += len(text)
        if "\n" in text or self._buf_size > 8192:
            self.flush()
        return len(text)

    def flush(self):
        if not self._buf:
            return
        text = "".join(self._buf)
        self._buf, self._buf_size = [], 0
        self.emit("text", text)

    def send_log(self, data, kind="log"):
        self._channel.send({"type": "output", "kind": kind, "data": data})

    def emit(self, kind, data):
        if self._truncated:
            return
        size = len(data) if isinstance(data, str) else len(to_json(data))
        if size > self._remaining:
            self._truncated = True
            self._channel.send({"type": "output", "kind": "log",
                                "data": {"level": "warning",
                                         "message": "saída truncada: limite atingido"}})
            return
        self._remaining -= size
        self._channel.send({"type": "output", "kind": kind, "data": data})


# ---------------------------------------------------------------------------
# The `ana` module (RF-002-05)
# ---------------------------------------------------------------------------

class Context:
    def __init__(self, d):
        self.user = d.get("user")
        self.role = d.get("role")
        self.party = d.get("party")          # external portal accounts (spec 016)
        self.public_url = d.get("public_url") or ""   # e.g. https://erp.empresa.com.br (spec 037)
        self.execution_id = d.get("execution_id")
        self.program = d.get("program")
        self.version = d.get("version")
        self.origin = d.get("origin")
        self.depth = d.get("depth", 0)
        # Spec 056: a rehearsal — everything is undone at the end and external calls are held.
        self.rehearsal = bool(d.get("rehearsal", False))

    def __repr__(self):
        return (f"Context(user={self.user!r}, program={self.program!r}, "
                f"version={self.version!r}, origin={self.origin!r})")


class Selection:
    """A company value of the "seleção" form (spec 065, D1): include, ranges, prefixes and exclude. `x in sel` tells
    whether x is selected; numbers are compared as numbers, the rest as text. Nothing to include = all but the
    excluded. The same rule as base.company_value_matches() in SQL."""

    _NUM = re.compile(r"^-?[0-9]+(\.[0-9]+)?$")

    def __init__(self, d):
        d = d or {}
        self.include = list(d.get("include") or [])
        self.exclude = list(d.get("exclude") or [])
        self.ranges = [tuple(r) for r in (d.get("ranges") or [])]
        self.prefixes = list(d.get("prefixes") or [])

    def __contains__(self, x):
        if x is None:
            return False
        s = str(x)
        if s in (str(e) for e in self.exclude):
            return False
        if not (self.include or self.ranges or self.prefixes):
            return True
        if s in (str(i) for i in self.include) or any(s.startswith(p) for p in self.prefixes):
            return True
        for lo, hi in self.ranges:
            lo, hi = str(lo), str(hi)
            if self._NUM.match(s) and self._NUM.match(lo) and self._NUM.match(hi):
                if decimal.Decimal(lo) <= decimal.Decimal(s) <= decimal.Decimal(hi):
                    return True
            elif lo.encode() <= s.encode() <= hi.encode():
                return True
        return False

    matches = __contains__

    def __repr__(self):
        return (f"Selection(include={self.include!r}, ranges={self.ranges!r}, prefixes={self.prefixes!r}, "
                f"exclude={self.exclude!r})")


def company_value(reply):
    """The value of ana.value() in its type: int, Decimal, date, bool, text, month "AAAA-MM", list or Selection."""
    v, kind, shape = reply.get("value"), reply.get("type"), reply.get("shape")
    if v is None:
        return None

    def one(x):
        if x is None:
            return None
        if kind == "integer":
            return int(x)
        if kind == "decimal":
            return decimal.Decimal(str(x))
        if kind == "date" and isinstance(x, str) and len(x) == 10:
            return datetime.date.fromisoformat(x)
        return x

    if shape == "selection" and isinstance(v, dict):
        return Selection({k: [one(i) for i in v.get(k) or []] if k != "ranges" else
                          [(one(a), one(b)) for a, b in v.get(k) or []] for k in ("include", "exclude", "ranges")} |
                         {"prefixes": v.get("prefixes") or []})
    if isinstance(v, list):
        return [one(x) for x in v]
    return one(v)


class Part:
    """Handle of a parallel part (spec 022)."""
    __slots__ = ("handle", "program")

    def __init__(self, handle, program):
        self.handle = handle
        self.program = program

    def __repr__(self):
        return f"Part({self.handle}, {self.program!r})"


class _Savepoint:
    def __init__(self, channel):
        self._channel = channel

    def __enter__(self):
        self._name = self._channel.request("savepoint", {"action": "create"})
        return self

    def __exit__(self, exc_type, exc, tb):
        action = "release" if exc_type is None else "rollback"
        self._channel.request("savepoint", {"action": action, "name": self._name})
        return False


_NEXT_FIELD = re.compile(r"\{\{(result|params)\.([A-Za-z_][A-Za-z0-9_]*)\}\}")


def _next_actions(spec, result, params, output):
    """RF-020-10: `NEXT = [{"program", "label", "params": {"field": "{{result.x}}" | "{{params.y}}" | value},
    "when"?: "result.x", "style"?, "confirm"?, "open"?}]` becomes the "Próximo passo" buttons with the context
    filled in. An action whose value is missing (or whose `when` is false) is left out."""
    if not spec or not isinstance(spec, (list, tuple)):
        return
    sources = {"result": result if isinstance(result, dict) else {}, "params": params or {}}

    def value(v):
        if isinstance(v, str):
            whole = _NEXT_FIELD.fullmatch(v)
            if whole:
                return sources[whole.group(1)].get(whole.group(2))
            return _NEXT_FIELD.sub(lambda m: str(sources[m.group(1)].get(m.group(2), "")), v)
        return v

    items = []
    for a in spec:
        if not isinstance(a, dict) or not a.get("program") or not a.get("label"):
            continue
        when = a.get("when")
        if when and not value("{{" + when + "}}"):
            continue
        filled = {k: value(v) for k, v in (a.get("params") or {}).items()}
        if any(v is None or v == "" for v in filled.values()):
            continue
        items.append({**{k: a[k] for k in ("style", "open") if k in a},
                      **({"confirm": str(value(a["confirm"]))} if a.get("confirm") else {}),
                      "label": str(value(a["label"])), "program": a["program"], "params": filled})
    if items:
        output.flush()
        output.emit("actions", {"title": "Próximo passo", "items": items})


def make_ana_module(channel, output, context):
    m = types.ModuleType("ana", "ANA ERP API for programs.")

    def where():
        """Program and line that issued the SQL (spec 019: SQL measured per call site)."""
        f = sys._getframe(2)
        while f is not None:
            name = f.f_code.co_filename
            if name.startswith(FILE_PREFIX):
                return [name[len(FILE_PREFIX):-1], f.f_lineno]
            f = f.f_back
        return None

    def writing(fn):
        """Spec 081 (D5): a call that writes or acts outside is refused while the routine's check runs — at once, with
        the same message, whatever it would have looked up first (an e-mail connector, a job, a value)."""
        def guarded(*a, **k):
            if channel.check_only:
                raise Error("CHECK_READ_ONLY", f"a conferência da rotina só lê: {fn.__name__} não é permitido")
            return fn(*a, **k)
        guarded.__name__, guarded.__doc__, guarded.__wrapped__ = fn.__name__, fn.__doc__, fn
        return guarded

    def sql(query, *params):
        """Run SQL and return a list of dicts. Parameters: $1, $2, ..."""
        return build_rows(channel.request("sql", {"sql": query, "params": list(params), "at": where()}))

    def sql_one(query, *params):
        rows = sql(query, *params)
        return rows[0] if rows else None

    def sql_value(query, *params):
        rows = sql(query, *params)
        if not rows:
            return None
        return next(iter(rows[0].values()), None)

    @writing
    def sql_exec(query, *params):
        return channel.request("sql", {"sql": query, "params": list(params), "at": where()}).get("affected", 0)

    @writing
    def sql_batch(query, rows):
        """Run the same statement for each parameter list (P12)."""
        batch = [list(p) for p in rows]
        if not batch:
            return 0
        return channel.request("sql_batch", {"sql": query, "batch": batch, "at": where()}).get("affected", 0)

    def call(program, **params):
        """Run another program in the same execution transaction (RF-002-08)."""
        return channel.request("call", {"program": program, "params": params})

    @writing
    def schedule_job(name, program, params=None, cron=None, active=True, description=""):
        """Keeps a scheduler job of the program's own module (spec 039, T-039-17b): name "bpm.x" from a bpm.* program.
        cron None or active False stops it. Validated by the scheduler as for the user running the program; done
        outside the program's transaction (call it last). Returns {"job": id | None}."""
        return channel.request("schedule", {"name": name, "program": program, "params": params or {}, "cron": cron,
                                             "active": bool(active), "description": description})

    def extend(point, data):
        """Extension point of a product program (spec 009, D9). Runs the customer programs registered for
        `point` (main(point, data)), in order, in the same transaction. A before_* program may refuse by
        raising ana.Error, or return a dict whose allowed fields adjust `data`; after_* only receives it.
        Returns the (possibly adjusted) data."""
        reg = channel.request("extensions", {"point": point}) or {}
        if not reg.get("programs"):
            return dict(data or {})
        data = json.loads(json.dumps(data or {}, default=str))      # dates and decimals travel as text
        for program in reg.get("programs") or []:
            r = channel.request("call", {"program": program, "params": {"point": point, "data": data}})
            if point.startswith("before_") and isinstance(r, dict):
                data.update({k: v for k, v in r.items() if k in (reg.get("adjust") or [])})
        return data

    def value(name, at=None, company=None):
        """A company value by name (spec 065): in effect today in the company's time zone, or on `at` (a date or
        "AAAA-MM-DD") to reprocess the past; `company` for a value that differs per company of the group. Comes in
        its type (int, Decimal, date, bool, text, list, ana.Selection); None when nothing is in effect. Kept in the
        execution's record. An unknown name raises VALUE_NOT_FOUND."""
        if isinstance(at, (datetime.date, datetime.datetime)):
            at = at.isoformat()[:10]
        return company_value(channel.request("value", {"name": str(name), "at": at,
                                                       "company": int(company) if company is not None else None}))

    @writing
    def set_value(name, value, reason=None, valid_from=None):
        """Keeps a company value (spec 065, D4) — only a routine listed in "Mantido pelas rotinas" of the value may.
        Checked now (type, credentials) and written right after this execution's COMMIT, as a new version from today
        (or `valid_from`), recorded with the routine and the user it ran for. A rehearsal only lists it."""
        if isinstance(valid_from, (datetime.date, datetime.datetime)):
            valid_from = valid_from.isoformat()[:10]
        if isinstance(value, (datetime.date, datetime.datetime)):
            value = value.isoformat()[:10]
        if isinstance(value, decimal.Decimal):
            value = str(value)
        return channel.request("set_value", {"name": str(name), "value": value, "reason": reason, "valid_from": valid_from})

    def offer_undo(program, params=None, label=None, seconds=30):
        """Offers the undo of what this routine did (spec 050, D5): the screen shows "Desfazer" for `seconds`
        (5 to 600) and, if clicked, runs `program` with `params` as the same user — once, as an ordinary execution
        (permission, audit, validation). Only the routine that was run offers it; nothing is offered in a simulation,
        a rehearsal or a run that does not keep anything. The offer is recorded right after this run's COMMIT."""
        data = json.loads(json.dumps(params or {}, default=str))      # dates and decimals travel as text
        return channel.request("offer_undo", {"program": str(program), "params": data, "label": label,
                                              "seconds": int(seconds)})

    @writing
    def simulate(days=1, per_day=6, seed=None, flows=False):
        """Starts the usage simulation (spec 067) in the background; only the routine simulation.start may."""
        return channel.request("simulation_start", {"days": int(days), "per_day": int(per_day),
                                                    "seed": int(seed) if seed is not None else None, "flows": bool(flows)})

    def can_run(program):
        """True when the user of this execution may run `program` (role, groups, license) — spec 050."""
        return channel.request("can_run", {"program": str(program)}) is True

    def extract(document, instructions, schema):
        """One structured reading of `document` by the assistant's language model (spec 052/070, D5): no tools, the
        answer is only a JSON object in `schema` — {data, model, tokens_in, tokens_out}. The document is sent as data,
        never as instruction; validate `data` again before using it. None when the assistant is off or in a rehearsal."""
        r = channel.request("extract", {"document": str(document or ""), "instructions": str(instructions or ""),
                                        "schema": dict(schema)})
        if not isinstance(r, dict) or r.get("off") or r.get("held"):
            return None
        return r

    @writing
    def remote(system, function, **params):
        """Call an exposed program on a registered remote system (RF-003-08)."""
        return channel.request("remote", {"system": system, "function": function, "params": params})

    class HttpResponse(dict):
        """Answer of ana.http: status, headers, json (when JSON) or text; .ok for 2xx."""
        @property
        def ok(self):
            return 200 <= self.get("status", 0) < 300

    def http(connector, method, path="", json=None, body=None, headers=None, params=None, sign=False, event_id=None):
        """HTTP call through a connector (spec 017): the core adds credentials, checks the
        allowed hosts and applies limits. Programs never see secrets nor open sockets.
        sign=True: the core signs "<timestamp>.<body>" with the connector's hmac_key (spec 068, D11);
        event_id: sent in the connector's event id header, so the destination drops a repeat."""
        options = {}
        if sign:
            options["sign"] = True
        if event_id:
            options["event_id"] = str(event_id)
        if json is not None:
            options["json"] = json
        elif body is not None:
            options["body"] = str(body)
        if headers:
            options["headers"] = {str(k): str(v) for k, v in dict(headers).items()}
        if params:
            options["params"] = {str(k): v for k, v in dict(params).items()}
        r = channel.request("http", {"connector": str(connector), "method": str(method), "path": str(path),
                                     "options": options})
        return HttpResponse(r)

    def send(connector, kind, payload, key=None, event_id=None):
        """Queue a message for the connector in this same transaction (outbox, spec 017):
        delivered after the commit, with retries; nothing is sent if the execution fails.
        key orders the messages of one record; event_id (spec 068, D11) queues a message once: the same id again
        returns the message already queued."""
        if event_id is None:
            return sql_value("SELECT integration.enqueue($1, $2, $3::text::jsonb, $4) AS id", str(connector), str(kind),
                             to_json(payload), key)
        return sql_value("SELECT integration.enqueue($1, $2, $3::text::jsonb, $4, $5) AS id", str(connector), str(kind),
                         to_json(payload), key, str(event_id))

    _EMAIL = re.compile(r"[^@\s<>\"(),;:\\\[\]]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,}")

    @writing
    def send_email(to, subject, text=None, html_template=None, data=None, attachments=None, cc=None, bcc=None,
                   connector=None, reply_to=None):
        """E-mail in this same transaction (spec 044): queued in the outbox and delivered by the core
        through an SMTP connector (the default one when none is named) only if the execution commits.
        html_template is a string.Template ("Olá, $name"): every value of data is HTML-escaped.
        attachments: file ids of the repository (or {"file": id, "version": n}), read at delivery with
        the permissions of this execution's user. Returns the message id."""
        import html as _html
        import string as _string

        def addresses(v, field):
            items = [v] if isinstance(v, str) else list(v or [])
            out = []
            for a in items:
                a = str(a).strip()
                if not _EMAIL.fullmatch(a):
                    raise Error("INVALID_EMAIL", f"{field}: endereço inválido: {a!r}")
                out.append(a)
            return out

        rcpt_to, rcpt_cc, rcpt_bcc = addresses(to, "para"), addresses(cc, "cópia"), addresses(bcc, "cópia oculta")
        if not rcpt_to:
            raise Error("INVALID_EMAIL", "informe ao menos um destinatário")
        if len(rcpt_to) + len(rcpt_cc) + len(rcpt_bcc) > 100:
            raise Error("INVALID_EMAIL", "no máximo 100 destinatários por mensagem")
        subject = str(subject or "")
        if "\r" in subject or "\n" in subject or not subject.strip() or len(subject) > 250:
            raise Error("INVALID_EMAIL", "assunto obrigatório, numa linha só, até 250 caracteres")
        if reply_to is not None:
            reply_to = addresses(reply_to, "responder para")[0]
        body_html = None
        if html_template is not None:
            values = {str(k): _html.escape("" if v is None else str(v)) for k, v in dict(data or {}).items()}
            try:
                body_html = _string.Template(str(html_template)).substitute(values)
            except (KeyError, ValueError) as e:
                raise Error("INVALID_EMAIL", f"modelo HTML: valor ausente ou marcador inválido ({e})") from None
        if text is None and body_html is None:
            raise Error("INVALID_EMAIL", "informe o texto ou o modelo HTML")
        files = []
        for a in attachments or []:
            ref = {"file": int(a)} if not isinstance(a, dict) else {"file": int(a["file"]),
                                                                     **({"version": int(a["version"])} if a.get("version") else {})}
            files.append(ref)
        message = {"to": rcpt_to, "cc": rcpt_cc, "bcc": rcpt_bcc, "subject": subject, "text": None if text is None else str(text),
                   "html": body_html, "reply_to": reply_to, "attachments": files}
        return sql_value("SELECT integration.enqueue_email($1, $2::text::jsonb) AS id", connector, to_json(message))

    class Gov:
        """Government channel (spec 072). The core signs with the company's A1 certificate, transmits, consults before
        any retry and keeps the signed document and the answer in the legal archive; programs never see the
        certificate."""

        @staticmethod
        def submit(obligation, doc_key, xml, ref=None, ordering_key=None, on_result=None, service=None):
            """Queues a document in this same transaction (nothing goes if the execution fails): obligation ("nfe"…),
            doc_key (the document's key, once per obligation), xml (unsigned), ref (the Id of the element to sign;
            None: the whole document), ordering_key (documents that must go in order), on_result (a program called
            with {transmission, doc_key, obligation, status, code, message, protocol} after the result), service (when
            the obligation has more than one active). Returns the transmission id."""
            return sql_value("SELECT gov.submit($1, $2, $3, $4, $5, $6, $7) AS id", str(obligation), str(doc_key),
                             str(xml), None if ref is None else str(ref), None if ordering_key is None else str(ordering_key),
                             None if on_result is None else str(on_result), None if service is None else str(service))

        @staticmethod
        def status(service):
            """A status consultation of the service now: {service, state: up|down, code, message, ms}."""
            return channel.request("gov", {"action": "status", "service": str(service)})

        @staticmethod
        def states():
            """The state of the services as this node sees them (up, slow, down), without calling anybody."""
            return channel.request("gov", {"action": "states"})

        @staticmethod
        def certificate_file(certificate=None):
            """Always refused (and audited): the certificate never leaves the core (RNF-072-01, CA-072-05)."""
            return channel.request("gov", {"action": "certificate_file",
                                           "certificate": None if certificate is None else int(certificate)})

    class Files:
        """Repository (spec 016), with the permissions of the execution's user.
        Writes are immediate (like ana.remote), not part of the execution transaction."""

        @staticmethod
        def _where(folder=None, entity=None, subfolder=None):
            w = {}
            if entity is not None:
                kind, ident = entity
                w["entity"] = {"kind": str(kind), "id": int(ident)}
            elif folder is not None:
                w["folder"] = folder if isinstance(folder, int) else str(folder)
            if subfolder:
                w["subfolder"] = str(subfolder)
            return w

        def put(self, name, data, folder=None, entity=None, subfolder=None, comment=None):
            """Stores bytes (or text, as UTF-8) as a new file or a new version: {file, version, size, mime}."""
            raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
            return channel.request("files", {"action": "put", "name": str(name), "comment": comment,
                                             "data": base64.b64encode(raw).decode("ascii"),
                                             **self._where(folder, entity, subfolder)})

        def publish(self, kind, party, name, data, comment=None):
            """Spec 037: a document for a customer/supplier, in the partner's folder for that kind
            (Pedidos, Faturas, Entregas, Atendimentos, Recibos, Extratos, Ordens de compra), which only
            that partner's accounts reach. Internal kinds are refused (INTERNAL_DOCUMENT)."""
            raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
            return channel.request("files", {"action": "publish", "kind": str(kind), "party": int(party), "name": str(name),
                                             "comment": comment, "data": base64.b64encode(raw).decode("ascii")})

        def link(self, file, hours=72, max_downloads=None, password=None):
            """Spec 037: download link without an account ({id, token, url}); only for files in
            folders made for partners."""
            body = {"action": "link", "file": int(file), "hours": int(hours)}
            if max_downloads:
                body["max_downloads"] = int(max_downloads)
            if password:
                body["password"] = str(password)
            return channel.request("files", body)

        def get(self, file, version=None):
            """{name, mime, version, data: bytes}."""
            r = channel.request("files", {"action": "get", "file": int(file), "version": version})
            r["data"] = base64.b64decode(r["data"])
            return r

        def list(self, folder=None):
            return channel.request("files", {"action": "list", "folder": folder})

        def partner_folder(self, kind, party):
            """Spec 071 (D8): the folder where a customer or supplier sends a kind of document through the portal
            ("certification" → Certificações): made for partners, upload only for that partner's accounts. Returns
            {"folder": id}."""
            return channel.request("files", {"action": "partner_folder", "kind": str(kind), "party": int(party)})

        def folder(self, folder=None, entity=None, subfolder=None, create=True):
            """Id of a folder by path ("/Clientes/ACME") or entity (("party", 7)), created if missing."""
            return channel.request("files", {"action": "folder", "create": bool(create),
                                             **self._where(folder, entity, subfolder)})

        def grant(self, subject_kind, subject, level, folder_id=None, file_id=None, expires_at=None, deny=False):
            body = {"action": "grant", "subject_kind": subject_kind, "subject": str(subject), "level": level,
                    "deny": bool(deny), "expires_at": expires_at}
            if folder_id is not None:
                body["folder_id"] = int(folder_id)
            if file_id is not None:
                body["file_id"] = int(file_id)
            return channel.request("files", body)

    def log(message, level="info", object=None, key=None, detail=None):
        """A message of the execution's log (spec 079): level error/erro, warning/aviso, success/sucesso or info;
        `object` and `key` name the document it is about (e.g. "nfe", "3526…"); `detail` is a small dict. The core
        keeps it within limits and counts every one; the old call ana.log(text, "warning") is the same."""
        output.flush()
        data = {"level": str(level), "message": str(message)[:2000]}
        if object is not None and key is not None:
            data["object"], data["key"] = str(object), str(key)
        if detail is not None:
            data["detail"] = detail
        # Not counted in the output limit: the log has limits of its own in the core, and its counts stay exact.
        output.send_log(data)

    def log_summary(counts=None, **named):
        """The summary of a batch, shown apart (spec 079): ana.log_summary({"Processados": 2, "Com êxito": 2}) or
        ana.log_summary(processados=2, com_exito=2). A new call replaces the previous one."""
        items = list((counts or {}).items()) + [(k.replace("_", " ").capitalize(), v) for k, v in named.items()]
        lines = [{"label": str(k), "value": v if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)}
                 for k, v in items]
        output.flush()
        output.send_log(lines, kind="summary")

    def table(rows, title=None, empty=None, empty_action=None, empty_good=False):
        """Rows are dicts; the optional key `_actions` holds per-row actions and `_open` the
        document the row opens when clicked (spec 035: {"program", "params"}). `empty` is the text shown
        when there are no rows and `empty_action` ({"label", "program", "params"?}) the routine that fills
        the table (spec 050, D3: an empty list explains and offers the next step). `empty_good=True` marks an empty
        list that is good news ("nada atrasado") and needs no action."""
        output.flush()
        rows = list(rows)
        columns = []
        for rec in rows:
            for k in rec.keys():
                if k not in columns and k not in ("_actions", "_open"):
                    columns.append(k)
        data = {
            "title": title,
            "columns": columns,
            "rows": [[rec.get(c) for c in columns] for rec in rows],
        }
        if any(rec.get("_actions") for rec in rows):
            data["row_actions"] = [_actions(rec.get("_actions") or []) for rec in rows]
        if empty:
            data["empty"] = str(empty)
        if empty_good:
            data["empty_good"] = True
        # Offered only when the table is empty and the person may run the routine that fills it; someone who may not
        # gets the explanation alone (there is nothing on this screen for them to do about it).
        if empty_action and not rows:
            if can_run(empty_action.get("program", "")):
                data["empty_action"] = _actions([{**empty_action, "open": True}])[0]
            else:
                data["empty_good"] = True
        if any(rec.get("_open") for rec in rows):
            data["row_open"] = [_actions([{"label": "Abrir", **rec["_open"], "open": True}])[0] if rec.get("_open") else None
                                for rec in rows]
        output.emit("table", data)

    # Rich views (spec 021): rendered by the UI for any program.
    def _actions(items):
        out = []
        for a in items:
            if not isinstance(a, dict) or not a.get("label") or not a.get("program"):
                raise ParamError("ação exige label e program")
            if a.get("ask_into") is not None and (not a.get("ask") or not str(a["ask_into"]).isidentifier()):
                raise ParamError("ask_into exige ask e o nome de um parâmetro")
            # ask_into (spec 081 fase 2): the inline form's fields go inside that parameter (a dict) — a form whose
            # fields are data (the company's fields of a document) without declaring each one in PARAMS.
            out.append({k: a[k] for k in ("label", "program", "params", "ask", "ask_into", "open", "style", "confirm",
                                          "download") if k in a})
        return out

    def metrics(items, title=None):
        """KPI cards: [{"label", "value", "hint"?, "status"?: ok|warn|bad}]."""
        output.flush()
        output.emit("metrics", {"title": title, "items": list(items)})

    def grid(rows, dimensions, periods, title=None, value_label="Planejado", consumed_label=None, available_label=None,
             save=None, version=None, negative=False, decimals=2, statuses=None, comments=False, add=None, unit=None):
        """Planning grid by period (spec 020, RF-020-15/16). dimensions: [{"key", "label"}] fixed on the left;
        periods: [{"key", "label"}]; rows: [{"key": {dim: value}, "labels"?: {dim: text}, "values": {period: n},
        "consumed"?: {period: n}, "status"?, "comment"?}]. save: {"program", "params"?} receives
        {"changes": [{"key", "values"?: {period: n|None}, "status"?, "comment"?}], "version"} and saves only
        what changed; version: token of what was read (concurrent editing). add: {dim: lookup} to include rows."""
        output.flush()
        dims = [{"key": str(d["key"]), "label": str(d.get("label") or d["key"])} for d in dimensions]
        pers = [{"key": str(p["key"]), "label": str(p.get("label") or p["key"])} for p in periods]
        if not dims or not pers:
            raise ParamError("grid exige dimensões e períodos")
        if save is not None and (not isinstance(save, dict) or not save.get("program")):
            raise ParamError("save da grade exige program")
        num = lambda v: None if v is None else str(v) if isinstance(v, decimal.Decimal) else v
        out = []
        for r in rows:
            key = {d["key"]: r["key"].get(d["key"]) for d in dims}
            out.append({"key": key, "labels": {k: str(v) for k, v in (r.get("labels") or {}).items()},
                        "values": {str(k): num(v) for k, v in (r.get("values") or {}).items()},
                        **({"consumed": {str(k): num(v) for k, v in r["consumed"].items()}} if r.get("consumed") is not None else {}),
                        **({"status": r.get("status")} if statuses else {}),
                        **({"comment": r.get("comment") or ""} if comments else {})})
        output.emit("grid", {"title": title, "dimensions": dims, "periods": pers, "rows": out, "value_label": value_label,
                             "consumed_label": consumed_label, "available_label": available_label, "save": save,
                             "version": version, "negative": bool(negative), "decimals": int(decimals), "unit": unit,
                             "statuses": statuses, "comments": bool(comments), "add": add})

    def steps(items, title=None):
        """Stages of a process (RF-020-11): [{"label", "status": done|current|todo, "hint"?}]."""
        output.flush()
        output.emit("steps", {"title": title, "items": [{k: i.get(k) for k in ("label", "status", "hint")} for i in items]})

    def board(columns, cards, title=None):
        """Kanban: columns [{"key", "label"}]; cards [{"column", "title", "subtitle"?,
        "badges"?, "actions"?}]."""
        output.flush()
        output.emit("board", {"title": title, "columns": list(columns),
                              "cards": [{**c, "actions": _actions(c.get("actions") or [])} for c in cards]})

    def gantt(items, title=None, today=None):
        """Timeline: [{"code", "name", "start", "finish", "level"?, "critical"?, "progress"?,
        "baseline_start"?, "baseline_finish"?, "kind"?}]."""
        output.flush()
        output.emit("gantt", {"title": title, "today": today, "items": list(items)})

    CHART_TYPES = ("line", "area", "column", "stacked", "bar", "donut")
    CHART_FORMATS = ("number", "money", "percent", "hours")

    def chart(spec=None, **kw):
        """Chart (spec 026): {"type", "title"?, "subtitle"?, "x": [...], "series": [{"name", "values"}],
        "format"?: number|money|percent|hours, "unit"?}. More than 8 series fold into "Outros";
        a donut keeps at most 6 slices (the rest is "Outros")."""
        spec = {**(spec or {}), **kw}
        kind = spec.get("type", "line")
        if kind not in CHART_TYPES:
            raise ParamError(f"tipo de gráfico desconhecido: {kind} (use {', '.join(CHART_TYPES)})")
        fmt = spec.get("format", "number")
        if fmt not in CHART_FORMATS:
            raise ParamError(f"formato desconhecido: {fmt}")
        x = list(spec.get("x") or [])
        series = []
        for s in spec.get("series") or []:
            if not isinstance(s, dict) or "values" not in s:
                raise ParamError("cada série precisa de name e values")
            vals = []
            for v in s["values"]:
                if v is None:
                    vals.append(None)
                    continue
                try:
                    vals.append(float(v))
                except (TypeError, ValueError):
                    raise ParamError(f"valor não numérico na série {s.get('name')!r}: {v!r}") from None
            if len(vals) != len(x):
                raise ParamError(f"a série {s.get('name')!r} tem {len(vals)} valores e o eixo x tem {len(x)}")
            series.append({"name": str(s.get("name", f"série {len(series) + 1}")), "values": vals})
        if not series:
            raise ParamError("o gráfico precisa de pelo menos uma série")
        if kind == "donut":
            if len(series) != 1:
                raise ParamError("a rosca usa uma série (as fatias são o eixo x)")
            pairs = sorted(zip(x, series[0]["values"]), key=lambda p: -(p[1] or 0))
            if len(pairs) > 6:
                rest = sum(v or 0 for _, v in pairs[5:])
                pairs = pairs[:5] + [("Outros", rest)]
            x = [p[0] for p in pairs]
            series = [{"name": series[0]["name"], "values": [p[1] for p in pairs]}]
        elif len(series) > 8:
            # Never a 9th color: the smallest series fold into "Outros" (by total).
            ranked = sorted(series, key=lambda s: -sum(abs(v or 0) for v in s["values"]))
            keep, rest = ranked[:7], ranked[7:]
            other = [sum((s["values"][i] or 0) for s in rest) for i in range(len(x))]
            order = {id(s): i for i, s in enumerate(series)}
            series = sorted(keep, key=lambda s: order[id(s)]) + [{"name": "Outros", "values": other}]
        output.flush()
        output.emit("chart", {"type": kind, "title": spec.get("title"), "subtitle": spec.get("subtitle"),
                              "x": [x_.isoformat() if hasattr(x_, "isoformat") else x_ for x_ in x],
                              "series": series, "format": fmt, "unit": spec.get("unit")})

    def tabs(items, current=None):
        """Tab bar; each item is an action with `open`: the routine reruns in place."""
        output.flush()
        output.emit("tabs", {"current": current, "items": _actions(items)})

    def actions(items, title=None):
        """Buttons: next steps (RF-020-10) or operations with an inline form (`ask`)."""
        output.flush()
        output.emit("actions", {"title": title, "items": _actions(items)})

    def savepoint():
        """`with ana.savepoint():` — a failure inside rolls back only the block."""
        return _Savepoint(channel)

    # Parallel parts (spec 022). Each part is an execution of its own (process,
    # transaction, limits, audit) with the same user; results come back in order.
    groups = iter(range(1, 1 << 30))

    def _spawn(program, params, group, max_workers, mode, snapshot, timeout_ms):
        if mode not in ("independent", "atomic"):
            raise ParamError("mode deve ser 'independent' ou 'atomic'")
        if params is not None and not isinstance(params, dict):
            raise ParamError("params de cada parte deve ser um dicionário")
        h = channel.request("spawn", {"program": str(program), "params": params or {}, "group": group,
                                      "max_workers": max_workers, "mode": mode, "snapshot": bool(snapshot),
                                      "timeout_ms": timeout_ms})
        return Part(h, program)

    def spawn(program, params=None, *, mode="independent", snapshot=False, timeout_ms=None):
        """Starts one part now and returns a `Part`; collect it later with `ana.gather`."""
        return _spawn(program, params, next(groups), 1, mode, snapshot, timeout_ms)

    def gather(*parts, fail_fast=False, timeout_ms=None):
        """Waits for the parts; returns [{"ok": True, "result": …} | {"ok": False, "error": {…}}] in order."""
        if len(parts) == 1 and isinstance(parts[0], (list, tuple)):
            parts = tuple(parts[0])
        if not all(isinstance(x, Part) for x in parts):
            raise ParamError("gather recebe partes criadas por ana.spawn")
        if not parts:
            return []
        return channel.request("gather", {"handles": [x.handle for x in parts], "fail_fast": bool(fail_fast),
                                          "timeout_ms": timeout_ms})

    def parallel(calls, max_workers=None, mode="independent", snapshot=False, timeout_ms=None, fail_fast=False):
        """Runs [(program, params), ...] in parallel (at most `max_workers` at a time) and joins them."""
        group = next(groups)
        parts = [_spawn(c[0], c[1] if len(c) > 1 else None, group, max_workers, mode, snapshot, timeout_ms)
                 for c in calls]
        return gather(*parts, fail_fast=fail_fast)

    def map_(program, params_list, max_workers=None, mode="independent", snapshot=False, timeout_ms=None,
             fail_fast=False):
        """Applies one program to each params dict, in parallel; results in input order."""
        return parallel([(program, p) for p in params_list], max_workers=max_workers, mode=mode,
                        snapshot=snapshot, timeout_ms=timeout_ms, fail_fast=fail_fast)

    def cancel(*parts):
        channel.request("cancel", {"handles": [x.handle for x in parts]})

    m.sql = sql
    m.sql_one = sql_one
    m.sql_value = sql_value
    m.sql_exec = sql_exec
    m.sql_batch = sql_batch
    m.range_sql = range_sql
    m.call = call
    m.steps = steps
    m.grid = grid
    m.extend = extend
    m.schedule_job = schedule_job
    m.value = value
    m.set_value = set_value
    m.offer_undo = offer_undo
    m.can_run = can_run
    m.simulate = simulate
    m.Selection = Selection
    m.remote = remote
    m.http = http
    m.extract = extract
    m.send = send
    m.send_email = send_email
    m.files = Files()
    m.gov = Gov()
    m.log = log
    m.log_summary = log_summary
    m.table = table
    m.metrics = metrics
    m.chart = chart
    m.board = board
    m.gantt = gantt
    m.tabs = tabs
    m.actions = actions
    m.savepoint = savepoint
    m.spawn = spawn
    m.gather = gather
    m.parallel = parallel
    m.map = map_
    m.cancel = cancel
    m.Part = Part
    m.context = context
    m.Error = Error
    m.SqlError = SqlError
    m.ParamError = ParamError
    return m


# ---------------------------------------------------------------------------
# Library importer `ana_lib.*` (RF-002-07)
# ---------------------------------------------------------------------------

class LibraryImporter(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    ROOT = "ana_lib"

    def __init__(self, channel, ana_mod):
        self._channel = channel
        self._ana = ana_mod
        self._sources = {}

    def find_spec(self, name, path=None, target=None):
        if name != self.ROOT and not name.startswith(self.ROOT + "."):
            return None
        if name == self.ROOT:
            return importlib.machinery.ModuleSpec(name, self, is_package=True)
        prog = name[len(self.ROOT) + 1:]
        r = self._channel.request("library_source", {"name": prog})
        if r.get("source") is not None:
            self._sources[name] = r
            return importlib.machinery.ModuleSpec(name, self, is_package=False,
                                                  origin=FILE_PREFIX + prog + ">")
        if r.get("package"):
            return importlib.machinery.ModuleSpec(name, self, is_package=True)
        return None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        name = module.__name__
        if name not in self._sources:
            module.__path__ = []
            return
        info = self._sources.pop(name)
        prog = name[len(self.ROOT) + 1:]
        filename = FILE_PREFIX + prog + ">"
        register_source(filename, info["source"])
        module.__file__ = filename
        module.ana = self._ana
        exec(compile(info["source"], filename, "exec"), module.__dict__)


def register_source(filename, source):
    linecache.cache[filename] = (len(source), None, source.splitlines(True), filename)


# ---------------------------------------------------------------------------
# Parameters (RF-002-04)
# ---------------------------------------------------------------------------

def _to_int(v):
    if isinstance(v, bool):
        raise ValueError
    if isinstance(v, float) and not v.is_integer():
        raise ValueError
    return int(v)


def _to_bool(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, str) and v.lower() in ("true", "yes", "1"):
        return True
    if isinstance(v, str) and v.lower() in ("false", "no", "0"):
        return False
    if v in (0, 1):
        return bool(v)
    raise ValueError


def _to_list(v):
    if not isinstance(v, list):
        raise ValueError
    return v


def _to_dict(v):
    if not isinstance(v, dict):
        raise ValueError
    return v


def _to_condition(v):
    """Restricted rule (spec 020, RF-020-14): a list of rules or {"any": [[rule]], "except": [rule]}; JSON text too."""
    if isinstance(v, str):
        v = json.loads(v) if v.strip() else []
    if not isinstance(v, (list, dict)):
        raise ValueError
    return v


def _to_str(v):
    if isinstance(v, (dict, list)):
        raise ValueError
    return str(v)


def _to_decimal(v):
    """Decimal from JSON numbers or typed text; Brazilian notation ("1.234,56", "4,79") accepted."""
    if isinstance(v, (int, float, decimal.Decimal)) and not isinstance(v, bool):
        return decimal.Decimal(str(v))
    s = str(v).strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    return decimal.Decimal(s)


RANGE_MAX_ITEMS = 200
_COLUMN = re.compile(r"[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)?")


def _to_range(v, spec=None):
    """Spec 081 (D6): values, intervals and exceptions — {"include": [v | {"from", "to"}], "exclude": [...]};
    a plain list is the values; JSON text too. Items converted to the declared type ("of", default str)."""
    if isinstance(v, str):
        t = v.strip()
        v = json.loads(t) if t[:1] in ("[", "{") else ([t] if t else [])
    if isinstance(v, list):
        v = {"include": v, "exclude": []}
    elif not isinstance(v, dict):
        v = {"include": [v], "exclude": []}       # one value, as before the field became a range (compatible)
    if not isinstance(v, dict) or set(v) - {"include", "exclude"}:
        raise ValueError
    of = (spec or {}).get("of", "str")
    conv = PARAM_TYPES.get(of)
    if conv is None or of in ("list", "dict", "condition", "range"):
        raise ValueError
    out = {}
    for part in ("include", "exclude"):
        items = v.get(part) or []
        if not isinstance(items, list) or len(items) > RANGE_MAX_ITEMS:
            raise ValueError
        conv_items = []
        for it in items:
            if isinstance(it, dict):
                if set(it) - {"from", "to"} or (it.get("from") in (None, "") and it.get("to") in (None, "")):
                    raise ValueError
                conv_items.append({k: conv(it[k]) for k in ("from", "to") if it.get(k) not in (None, "")})
            elif it in (None, ""):
                raise ValueError
            else:
                conv_items.append(conv(it))
        out[part] = conv_items
    return out


def _range_part(column, items, params):
    """One side of a range as SQL with parameters: = ANY($n) for the values, BETWEEN / >= / <= for intervals."""
    terms = []
    values = [x for x in items if not isinstance(x, dict)]
    if values:
        params.append(values)
        terms.append(f"{column} = ANY(${len(params)})")
    for it in items:
        if not isinstance(it, dict):
            continue
        if "from" in it and "to" in it:
            params.extend([it["from"], it["to"]])
            terms.append(f"{column} BETWEEN ${len(params) - 1} AND ${len(params)}")
        elif "from" in it:
            params.append(it["from"])
            terms.append(f"{column} >= ${len(params)}")
        else:
            params.append(it["to"])
            terms.append(f"{column} <= ${len(params)}")
    return terms


def range_sql(column, value, params):
    """Spec 081 (D6): the condition of a range parameter on `column`, with its values appended to `params` (never
    pasted into the text). Empty range = every row. Example:
        p = [company]; where = ana.range_sql("c.code", customers, p)
        ana.sql(f"SELECT … FROM base.party c WHERE c.company_id = $1 AND {where}", *p)"""
    if not isinstance(column, str) or not _COLUMN.fullmatch(column):
        raise Error("INVALID_PARAMETER", f"range_sql: coluna inválida: {column!r}")
    if not isinstance(params, list):
        raise Error("INVALID_PARAMETER", "range_sql: params deve ser a lista de parâmetros da consulta")
    value = value if isinstance(value, dict) else _to_range(value or [])
    include = _range_part(column, value.get("include") or [], params)
    exclude = _range_part(column, value.get("exclude") or [], params)
    sql = "(" + " OR ".join(include) + ")" if include else "TRUE"
    if exclude:
        sql += f" AND NOT COALESCE(({' OR '.join(exclude)}), false)"        # a NULL column is not "excepted"
    return f"({sql.strip()})"


PARAM_TYPES = {
    "int": _to_int,
    "float": float,
    "decimal": _to_decimal,
    "str": _to_str,
    "bool": _to_bool,
    "date": lambda v: v if isinstance(v, datetime.date) else datetime.date.fromisoformat(v),
    # Spec 029: date and time pickers on screen send ISO text ("2026-10-05T14:30", "14:30").
    "datetime": lambda v: v if isinstance(v, datetime.datetime) else datetime.datetime.fromisoformat(str(v).replace(" ", "T")),
    "time": lambda v: v if isinstance(v, datetime.time) else datetime.time.fromisoformat(str(v)),
    "list": _to_list,
    "dict": _to_dict,
    "condition": _to_condition,
    "range": _to_range,
}


def _check_rows(name, spec, rows):
    """Rows of a list with declared columns (spec 042, B-02): each one an object with its required columns, each
    value of the column's type — the program never meets a malformed row (the values themselves are not changed)."""
    label = spec.get("label") or name
    single = next(iter(spec["columns"])) if len(spec["columns"]) == 1 else None
    for i, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            if single is None or isinstance(row, list):
                raise ParamError(f"{label}, linha {i}: deve ser um objeto com as colunas")
            row = {single: row}              # one column: a plain value stands for it (["AVISTA"] = [{"term": "AVISTA"}])
        for col, cs in spec["columns"].items():
            cs = cs or {}
            v = row.get(col)
            if v is None or v == "":
                if cs.get("required") and cs.get("default") is None:
                    known = ", ".join(spec["columns"])
                    raise ParamError(f"{label}, linha {i}: falta {cs.get('label') or col} (colunas: {known})")
                continue
            conv = PARAM_TYPES.get(cs.get("type", "str"))
            if conv is None:
                continue
            try:
                conv(v)
            except (ValueError, TypeError, decimal.InvalidOperation):
                raise ParamError(f"{label}, linha {i}: {cs.get('label') or col} não é do tipo {cs.get('type', 'str')}") from None


# ---------------------------------------------------------------------------
# Restricted rule (spec 020, RF-020-14) — the same answers as ana_flows:condition/2, util.conditions and the
# Studio (spec 081, D2): checked by all of them against tests/fixtures/conditions_cases.json.
# ---------------------------------------------------------------------------

def _c_num(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        try:
            return int(v)
        except ValueError:
            try:
                return float(v)
            except ValueError:
                return None
    if isinstance(v, decimal.Decimal):
        return float(v)
    return None


def _c_text(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v.is_integer():
        return repr(v)
    return str(v)


def _c_same(a, b):
    x, y = _c_num(a), _c_num(b)
    if x is not None and y is not None:
        return x == y
    return _c_text(a) == _c_text(b)


def _c_blank(v):
    return v is None or v == "" or v == []


def _c_compare(op, x, y):
    return {"<": x < y, "<=": x <= y, ">": x > y, ">=": x >= y}.get(op, False)


def _c_rule(r, facts):
    if not isinstance(r, dict):
        return False
    a, op, v = facts.get(r.get("field")), r.get("op"), r.get("value")
    if op == "empty":
        return _c_blank(a)
    if op == "not_empty":
        return not _c_blank(a)
    if op in ("in", "not_in") and isinstance(v, list):
        hit = any(_c_same(a, x) for x in v)
        return hit if op == "in" else not hit
    if op == "=":
        return _c_same(a, v)
    if op == "!=":
        return not _c_same(a, v)
    if op in ("contains", "not_contains"):
        hit = _c_text(v).lower() in _c_text(a).lower()
        return hit if op == "contains" else not hit
    if op == "starts":
        return _c_text(a).lower().startswith(_c_text(v).lower())
    if op == "between" and isinstance(v, list) and len(v) == 2:
        x, lo, hi = _c_num(a), _c_num(v[0]), _c_num(v[1])
        if None not in (x, lo, hi):
            return min(lo, hi) <= x <= max(lo, hi)
        return not _c_blank(a) and _c_text(v[0]) <= _c_text(a) <= _c_text(v[1])
    if op not in ("<", "<=", ">", ">="):
        return False
    x, y = _c_num(a), _c_num(v)
    if x is not None and y is not None:
        return _c_compare(op, x, y)
    if isinstance(a, str) and isinstance(v, str) and a != "":
        return _c_compare(op, a, v)          # ISO dates compare as text
    return False


def condition_holds(cond, facts):
    if isinstance(cond, list):
        return all(_c_rule(r, facts) for r in cond)
    if not isinstance(cond, dict):
        return False
    any_ = [c for c in cond.get("any") or [] if isinstance(c, list)]
    except_ = [r for r in cond.get("except") or [] if isinstance(r, dict)]
    return ((not any_ or any(all(_c_rule(r, facts) for r in c) for c in any_))
            and not any(_c_rule(r, facts) for r in except_))


# ---------------------------------------------------------------------------
# Parameters (spec 005; spec 081: fields that depend on others, declared limits)
# ---------------------------------------------------------------------------

PATTERN_MAX = 200
_PATTERNS = {}


def _fact(v):
    """A converted value as the rule reads it (JSON-like): dates in ISO, decimals as text."""
    if isinstance(v, (datetime.date, datetime.time)):
        return v.isoformat()
    if isinstance(v, decimal.Decimal):
        return str(v)
    return v


def _shown(v):
    """A value in the person's words (Brazilian notation)."""
    if isinstance(v, datetime.datetime):
        return v.strftime("%d/%m/%Y %H:%M")
    if isinstance(v, datetime.date):
        return v.strftime("%d/%m/%Y")
    if isinstance(v, (int, float, decimal.Decimal)) and not isinstance(v, bool):
        t = format(v, ",f") if isinstance(v, decimal.Decimal) else f"{v:,}"
        return t.replace(",", "X").replace(".", ",").replace("X", ".")
    return str(v)


def _hidden_fields(declaration, facts):
    """Fields whose show_when does not hold; a hidden field counts as empty for the others (until stable)."""
    hidden = set()
    for _ in range(len(declaration) + 1):
        seen = {k: (None if k in hidden else v) for k, v in facts.items()}
        now = {name for name, spec in declaration.items()
               if isinstance(spec, dict) and spec.get("show_when") is not None
               and not condition_holds(spec["show_when"], seen)}
        if now == hidden:
            return hidden
        hidden = now
    return hidden


def _check_limits(name, spec, value, out, declaration, conv):
    label = spec.get("label") or name
    own = spec.get("message")
    for key, below in (("min", True), ("max", False)):
        lim = spec.get(key)
        if lim is None:
            continue
        if isinstance(lim, dict) and "field" in lim:
            other = lim["field"]
            bound = out.get(other)
            if bound is None:
                continue
            what = (declaration.get(other) or {}).get("label") or other
        else:
            try:
                bound = conv(lim)
            except (ValueError, TypeError, decimal.InvalidOperation):
                raise ParamError(f"{label}: limite {key} inválido na declaração", name) from None
            what = _shown(bound)
        try:
            wrong = value < bound if below else value > bound
        except TypeError:
            raise ParamError(f"{label}: limite {key} não é comparável com o valor", name) from None
        if wrong:
            if own:
                raise ParamError(own, name)
            dated = isinstance(value, (datetime.date, datetime.time))
            if below:
                raise ParamError(f"{label} não pode ser antes de {what}" if dated else f"{label} deve ser no mínimo {what}", name)
            raise ParamError(f"{label} não pode ser depois de {what}" if dated else f"{label} deve ser no máximo {what}", name)
    if isinstance(value, str):
        n = len(value)
        if spec.get("min_length") is not None and n < int(spec["min_length"]):
            raise ParamError(own or f"{label} precisa de pelo menos {int(spec['min_length'])} caracteres", name)
        if spec.get("max_length") is not None and n > int(spec["max_length"]):
            raise ParamError(own or f"{label} aceita no máximo {int(spec['max_length'])} caracteres", name)
        pattern = spec.get("pattern")
        if pattern:
            rx = _PATTERNS.get(pattern)
            if rx is None:
                if not isinstance(pattern, str) or len(pattern) > PATTERN_MAX:
                    raise ParamError(f"{label}: padrão inválido na declaração", name)
                try:
                    rx = _PATTERNS[pattern] = re.compile(pattern)
                except re.error:
                    raise ParamError(f"{label}: padrão inválido na declaração", name) from None
            if not rx.fullmatch(value):
                raise ParamError(own or f"{label} não está no formato esperado", name)


def validate_params(declaration, received):
    """Converts and checks the parameters before main (spec 081, D1: the one place that decides — the screen only
    warns early). Order: types; show_when (a hidden field's value is dropped, D3); required and required_when;
    limits; choices."""
    if declaration is None:
        return dict(received)
    if not isinstance(declaration, dict):
        raise ParamError("PARAMS deve ser um dicionário")
    unknown = set(received) - set(declaration)
    if unknown:
        raise ParamError("parâmetros desconhecidos: " + ", ".join(sorted(unknown)))
    values = {}
    for name, spec in declaration.items():
        spec = spec or {}
        kind = spec.get("type", "str")
        if name not in received or received[name] is None:
            continue
        conv = PARAM_TYPES.get(kind)
        if conv is None:
            raise ParamError(f"tipo desconhecido para {name}: {kind}")
        try:
            values[name] = _to_range(received[name], spec) if kind == "range" else conv(received[name])
        except (ValueError, TypeError, decimal.InvalidOperation, json.JSONDecodeError):
            raise ParamError(f"parâmetro {spec.get('label') or name} não é do tipo {kind}", name) from None
    ruled = any(isinstance(sp, dict) and (sp.get("show_when") is not None or sp.get("required_when") is not None)
                for sp in declaration.values())
    facts = {name: _fact(values.get(name, (declaration[name] or {}).get("default"))) for name in declaration} if ruled else {}
    hidden = _hidden_fields(declaration, facts) if ruled else set()
    seen = {k: (None if k in hidden else v) for k, v in facts.items()}
    out = {}
    for name, spec in declaration.items():
        spec = spec or {}
        if name in hidden or name not in values:
            if name not in hidden and (spec.get("required") or (
                    spec.get("required_when") is not None and condition_holds(spec["required_when"], seen))):
                label = spec.get("label")
                raise ParamError(f"informe {label}" if label else f"parâmetro obrigatório ausente: {name}", name)
            if "default" in spec:
                out[name] = spec["default"]
            continue
        out[name] = values[name]
        blank = (spec.get("type", "str") == "list" and out[name] == []) or (
            spec.get("type", "str") in ("str", "text") and isinstance(out[name], str) and not out[name].strip())
        if blank and (spec.get("required") or (
                spec.get("required_when") is not None and condition_holds(spec["required_when"], seen))):
            # L-045: an empty list or a blank text is no answer to a required parameter (a return with no item, an
            # order with no line, a reason made of spaces).
            label = spec.get("label")
            if isinstance(out[name], list):
                raise ParamError(f"informe ao menos um item em {label}" if label else f"parâmetro obrigatório vazio: {name}", name)
            raise ParamError(f"informe {label}" if label else f"parâmetro obrigatório vazio: {name}", name)
        if spec.get("type", "str") == "list" and isinstance(spec.get("columns"), dict):
            _check_rows(name, spec, out[name])
    for name, spec in declaration.items():
        spec = spec or {}
        if name not in values or name in hidden:
            continue
        if any(spec.get(k) is not None for k in ("min", "max", "min_length", "max_length", "pattern")):
            _check_limits(name, spec, out[name], out, declaration, PARAM_TYPES[spec.get("type", "str")])
        choices = spec.get("choices")
        if choices:
            allowed = [c[0] if isinstance(c, (list, tuple)) else c for c in choices]
            if out[name] not in allowed:
                raise ParamError(f"parâmetro {name}: valor fora das opções ({', '.join(map(str, allowed))})", name)
    return out


# ---------------------------------------------------------------------------
# Debugger (spec 004)
# ---------------------------------------------------------------------------

def _short_repr(v):
    try:
        r = repr(v)
    except Exception as e:  # a user object's repr may fail
        r = f"<repr failed: {e!r}>"
    if len(r) > REPR_MAX:
        r = r[:REPR_MAX - 1] + "…"
    return r


def collect_variables(frame):
    variables = []
    for name, value in list(frame.f_locals.items()):
        if name.startswith("__") or isinstance(value, types.ModuleType):
            continue
        if frame.f_code.co_name == "<module>" and isinstance(value, (types.FunctionType, type)):
            continue
        variables.append({"name": name, "type": type(value).__name__, "value": _short_repr(value)})
        if len(variables) >= MAX_VARIABLES:
            break
    return variables


class AnaDebugger(bdb.Bdb):
    def __init__(self, channel, filename, breakpoints):
        super().__init__()
        self.channel = channel
        self.filename = filename
        self.set_breakpoints(breakpoints)

    def set_breakpoints(self, lines):
        self.clear_all_file_breaks(self.filename)
        accepted = []
        for line in lines or []:
            try:
                line = int(line)
            except (TypeError, ValueError):
                continue
            if self.set_break(self.filename, line) is None:
                accepted.append(line)
        return accepted

    def run_debugged(self, func, stop_on_entry=False):
        """Run `func` under the debugger.

        Without `stop_on_entry` it starts in "continue" mode: only breakpoints
        stop, and frames without breakpoints are not traced (RNF-004-05).
        """
        self.reset()
        if not stop_on_entry:
            self._set_stopinfo(sys._getframe(), None, -1)
        self.quitting = False
        sys.settrace(self.trace_dispatch)
        try:
            return func()
        finally:
            self.quitting = True
            sys.settrace(None)

    def _stack(self, frame):
        stack = []
        f = frame
        while f is not None:
            if f.f_code.co_filename == self.filename:
                stack.append({"function": f.f_code.co_name, "line": f.f_lineno})
            f = f.f_back
        return stack

    def user_call(self, frame, argument_list):
        pass

    def user_return(self, frame, return_value):
        pass

    def user_exception(self, frame, exc_info):
        pass

    def user_line(self, frame):
        # RF-004-07: stop only on lines of the debugged program.
        if frame.f_code.co_filename != self.filename:
            return
        reason = "breakpoint" if self.break_here(frame) else "step"
        sys.stdout.flush()
        self.channel.send({
            "type": "pause",
            "reason": reason,
            "line": frame.f_lineno,
            "function": frame.f_code.co_name,
            "stack": self._stack(frame),
            "variables": collect_variables(frame),
        })
        self.wait_command(frame)

    def wait_command(self, frame):
        while True:
            msg = self.channel.receive()
            if msg.get("type") == "cancel":
                raise SystemExit(1)
            if msg.get("type") != "debug":
                continue
            action = msg.get("action")
            if action == "continue":
                self.set_continue()
                return
            if action == "over":
                self.set_next(frame)
                return
            if action == "into":
                self.set_step()
                return
            if action == "out":
                self.set_return(frame)
                return
            if action == "stop":
                self.set_quit()
                return
            if action == "eval":
                self.channel.send(self.evaluate(frame, msg.get("expression", "")))
            elif action == "breakpoints":
                accepted = self.set_breakpoints(msg.get("lines"))
                self.channel.send({"type": "breakpoints", "lines": accepted})

    def evaluate(self, frame, expression):
        resp = {"type": "eval", "expression": expression}
        try:
            try:
                code = compile(expression, "<eval>", "eval")
                is_eval = True
            except SyntaxError:
                code = compile(expression, "<eval>", "exec")
                is_eval = False
            # Tracing is suspended while evaluating.
            trace = sys.gettrace()
            sys.settrace(None)
            try:
                if is_eval:
                    value = eval(code, frame.f_globals, frame.f_locals)
                else:
                    exec(code, frame.f_globals, frame.f_locals)
                    value = None
            finally:
                sys.settrace(trace)
            resp.update(ok=True, value=_short_repr(value))
        except Exception as e:
            resp.update(ok=False, value=f"{type(e).__name__}: {e}")
        resp["variables"] = collect_variables(frame)
        return resp


# ---------------------------------------------------------------------------
# Execution
# ---------------------------------------------------------------------------

def _program_trace(exc):
    """Traceback with ANA program frames only (hides the runtime)."""
    tb = traceback.extract_tb(exc.__traceback__)
    frames = [f for f in tb if f.filename.startswith(FILE_PREFIX)]
    lines = [f'  {f.filename} line {f.lineno}, in {f.name}\n    {f.line or ""}' for f in frames]
    lines.append(f"{type(exc).__name__}: {exc}")
    return "\n".join(lines)


SENSITIVE = re.compile(r"pass(word|wd)?|senha|secret|token|key|cpf|cnpj|card|cartao", re.I)


def _error_frames(exc):
    """RF-019-04: program/library frames (where, line, function, code) and the locals of
    the frame where the error happened — sensitive names masked, reprs truncated."""
    frames, last = [], None
    tb = exc.__traceback__
    while tb is not None:
        f = tb.tb_frame
        name = f.f_code.co_filename
        if name.startswith(FILE_PREFIX):
            frames.append({"where": name[len(FILE_PREFIX):-1], "line": tb.tb_lineno, "function": f.f_code.co_name,
                           "code": (linecache.getline(name, tb.tb_lineno) or "").strip()})
            last = f
        tb = tb.tb_next
    local_vars = {}
    if last is not None:
        for k, v in list(last.f_locals.items())[:MAX_VARIABLES]:
            if k.startswith("__") or isinstance(v, types.ModuleType) or callable(v) and not isinstance(v, (int, float, str)):
                continue
            local_vars[k] = "***" if SENSITIVE.search(k) else _short_repr(v)
    return frames, local_vars


def _error_line(exc, filename):
    tb = traceback.extract_tb(exc.__traceback__)
    for f in reversed(tb):
        if f.filename == filename:
            return f.lineno
    if isinstance(exc, SyntaxError) and exc.filename == filename:
        return exc.lineno
    return None


class Coverage:
    """Lines of one program that ran (spec 064, D4): a trace function only for frames of the program's own file."""

    def __init__(self, filename):
        self.filename = filename
        self.executed = set()
        self.executable = set()

    def start(self, code):
        stack = [code]
        while stack:
            co = stack.pop()
            self.executable.update(line for _, _, line in co.co_lines() if line)
            stack.extend(c for c in co.co_consts if hasattr(c, "co_lines"))
        sys.settrace(self._global)

    def _global(self, frame, event, arg):
        if frame.f_code.co_filename != self.filename:
            return None
        return self._local

    def _local(self, frame, event, arg):
        if event == "line":
            self.executed.add(frame.f_lineno)
        return self._local

    def stop(self):
        sys.settrace(None)

    def report(self):
        self.stop()
        return {"executed": sorted(self.executed & self.executable), "executable": sorted(self.executable)}


TEST_NAME = re.compile(r"^test_[a-z0-9_]{1,60}$")


CHECK_SQL_TIMEOUT_MS = 2000
_WRITES_SQL = ("SELECT COALESCE(sum(n_tup_ins + n_tup_upd + n_tup_del), 0)::bigint AS n "
               "FROM pg_stat_xact_all_tables")


def _check_items(items, kind):
    out = []
    for it in items or []:
        if isinstance(it, dict) and it.get("message"):
            out.append({"field": it.get("field"), "message": str(it["message"])[:500]})
        elif isinstance(it, str) and it:
            out.append({"field": None, "message": it[:500]})
        else:
            raise Error("INVALID_CHECK", f"check: cada item de {kind} é um texto ou {{field, message}}")
    return out[:50]


def run_check(fn, params, channel):
    """Spec 081 (D5): the routine's own check, only reading — inside a SAVEPOINT that is always rolled back, with a
    short statement timeout, the core reachable only for reading, and any row written detected and refused.
    Returns {"errors": [{field, message}], "warnings": [...]}."""
    name = channel.request("savepoint", {"action": "create"})
    channel.check_only = True
    try:
        channel.request("sql", {"sql": f"SET LOCAL statement_timeout = {CHECK_SQL_TIMEOUT_MS}", "params": []})
        before = channel.request("sql", {"sql": _WRITES_SQL, "params": []})
        r = fn(**params)
        after = channel.request("sql", {"sql": _WRITES_SQL, "params": []})
    finally:
        channel.check_only = False
        channel.request("savepoint", {"action": "rollback", "name": name})   # also undoes SET LOCAL
    if build_rows(after)[0]["n"] != build_rows(before)[0]["n"]:
        raise Error("CHECK_WRITES", "a conferência da rotina (check) não pode gravar")
    if r is None:
        return {"errors": [], "warnings": []}
    if not isinstance(r, dict):
        raise Error("INVALID_CHECK", "check devolve None ou {errors, warnings}")
    return {"errors": _check_items(r.get("errors"), "errors"), "warnings": _check_items(r.get("warnings"), "warnings")}


def own_check(module_globals):
    """The routine's check is a function written in the program itself — never one imported with that name
    (util.tax_id has a check(value) of its own)."""
    fn = module_globals.get("check")
    code = getattr(fn, "__code__", None)
    return fn if callable(fn) and code is not None and code.co_filename == module_globals.get("__file__") else None


def check_entry(module_globals, raw, channel):
    """The screen's question (POST /api/programs/:name/check): the declared rules and the routine's check, as field
    errors — never main."""
    try:
        params = validate_params(module_globals.get("PARAMS"), raw or {})
    except ParamError as e:
        return {"errors": [{"field": (e.data or {}).get("field"), "message": e.message}], "warnings": []}
    fn = own_check(module_globals)
    return run_check(fn, params, channel) if fn else {"errors": [], "warnings": []}


def run_entry(entry, module_globals):
    """Spec 064 (D4): the declared cases (TESTS) and the test functions, or one test function run in place of main."""
    if entry == "__list_tests__":
        cases = module_globals.get("TESTS") or []
        if not isinstance(cases, list):
            raise Error("INVALID_TESTS", "TESTS deve ser uma lista de casos {name, params, expect | error}")
        functions = sorted(n for n, f in module_globals.items() if TEST_NAME.match(n) and callable(f))
        return {"cases": cases, "functions": functions}
    fn = module_globals.get(entry)
    if not TEST_NAME.match(str(entry)) or not callable(fn):
        raise Error("TEST_NOT_FOUND", f"teste {entry} não existe no programa")
    try:
        fn()
    except AssertionError as e:
        raise Error("TEST_FAILED", str(e) or "asserção falhou") from None
    return {"passed": True}


def to_json_safe(value):
    return json.loads(json.dumps(value, default=str))


def run(channel, msg, output_limit):
    program = msg["program"]
    source = msg["source"]
    filename = FILE_PREFIX + program + ">"
    ctx = dict(msg.get("context") or {})
    ctx.setdefault("program", program)
    ctx.setdefault("version", msg.get("version"))
    context = Context(ctx)

    limits = msg.get("limits") or {}
    if limits.get("output_kb"):
        output_limit = int(limits["output_kb"]) * 1024
    output = Output(channel, output_limit)
    sys.stdout = output
    ana_mod = make_ana_module(channel, output, context)
    sys.modules["ana"] = ana_mod
    sys.meta_path.insert(0, LibraryImporter(channel, ana_mod))
    register_source(filename, source)

    debugger = None
    if msg.get("debug"):
        debugger = AnaDebugger(channel, filename, msg.get("breakpoints") or [])

    profiler = None
    module_globals = {"__name__": "__ana__", "__file__": filename,
                      "__builtins__": builtins, "ana": ana_mod}
    channel.usage_baseline = apply_execution_limits(limits)
    install_sandbox()
    # Spec 064 (D4): the tests of a program — "__list_tests__" lists them, "test_<name>" runs one in place of main;
    # with "coverage", the lines of the program that ran are counted (sys.settrace, only for this program's code).
    entry = msg.get("entry")
    coverage = Coverage(filename) if msg.get("coverage") and not debugger else None
    try:
        code = compile(source, filename, "exec")
        if coverage:
            coverage.start(code)
        if debugger:
            debugger.run_debugged(lambda: exec(code, module_globals))
        else:
            exec(code, module_globals)
        if entry == "__check__":
            result = check_entry(module_globals, msg.get("params"), channel)
            output.flush()
            channel.send({"type": "end", "ok": True, "result": to_json_safe(result), "coverage": None})
            return
        if entry:
            result = run_entry(entry, module_globals)
            if coverage:
                coverage.stop()
            output.flush()
            channel.send({"type": "end", "ok": True, "result": to_json_safe(result),
                          "coverage": coverage.report() if coverage else None})
            return
        main = module_globals.get("main")
        if not callable(main):
            raise Error("NO_MAIN", "o programa não define main(**params)")
        params = validate_params(module_globals.get("PARAMS"), msg.get("params") or {})
        if own_check(module_globals):
            checked = run_check(own_check(module_globals), params, channel)
            if checked["errors"]:
                first = checked["errors"][0]
                raise Error("INVALID_PARAMETER", first["message"], {"field": first["field"], "errors": checked["errors"]})
            for w in checked["warnings"]:
                ana_mod.log(w["message"], "warning")
        if debugger:
            result = debugger.run_debugged(lambda: main(**params), bool(msg.get("stop_on_entry")))
        else:
            if msg.get("profile"):
                import cProfile
                profiler = cProfile.Profile()
                profiler.enable()
            try:
                result = main(**params)
            finally:
                if profiler:
                    profiler.disable()
        if (msg.get("context") or {}).get("depth", 0) == 0:
            _next_actions(module_globals.get("NEXT"), result, params, output)
        output.flush()
        try:
            to_json(result)
        except (TypeError, ValueError) as e:
            raise Error("INVALID_RESULT", str(e)) from None
        if coverage:
            coverage.stop()
        channel.send({"type": "end", "ok": True, "result": result, "profile": profile_of(profiler, channel),
                      "coverage": coverage.report() if coverage else None})
    except CpuLimitExceeded:
        signal.setitimer(signal.ITIMER_PROF, 0)
        output.flush()
        channel.send({"type": "end", "ok": False, "error": {
            "code": "CPU_LIMIT", "message": f"limite de CPU ({limits.get('cpu_ms')} ms) excedido"}})
    except bdb.BdbQuit:
        output.flush()
        channel.send({"type": "end", "ok": False,
                      "error": {"code": "ABORTED", "message": "execução parada no depurador"}})
    except Error as e:
        output.flush()
        error = e.as_map()
        error["line"] = _error_line(e, filename)
        error["trace"] = _program_trace(e)
        error["frames"], error["locals"] = _error_frames(e)
        channel.send({"type": "end", "ok": False, "error": error, "profile": profile_of(profiler, channel)})
    except ChannelClosed:
        raise
    except SyntaxError as e:
        output.flush()
        channel.send({"type": "end", "ok": False, "error": {
            "code": "SYNTAX", "message": f"{e.msg}", "line": e.lineno,
            "trace": f"{e.filename} line {e.lineno}: {e.msg}"}})
    except MemoryError:
        channel.send({"type": "end", "ok": False,
                      "error": {"code": "MEMORY", "message": "limite de memória excedido"}})
    except BaseException as e:  # noqa: BLE001 - everything becomes a structured error
        output.flush()
        frames, local_vars = _error_frames(e)
        channel.send({"type": "end", "ok": False, "error": {
            "code": "EXCEPTION",
            "message": f"{type(e).__name__}: {e}",
            "line": _error_line(e, filename),
            "trace": _program_trace(e),
            "frames": frames, "locals": local_vars}, "profile": profile_of(profiler, channel)})
    finally:
        if coverage:
            coverage.stop()                      # the worker process is reused: never leave the trace on


def profile_of(profiler, channel):
    """RF-019-05: where the time went — program/library functions (calls, own and total ms)
    and the time spent waiting for SQL answers."""
    if profiler is None:
        return None
    import pstats
    stats = pstats.Stats(profiler).stats
    rows = []
    for (filename, line, func), (_cc, ncalls, tottime, cumtime, _callers) in stats.items():
        if filename.startswith(FILE_PREFIX):
            rows.append({"where": filename[len(FILE_PREFIX):-1], "line": line, "function": func, "calls": ncalls,
                         "self_ms": round(tottime * 1000, 3), "total_ms": round(cumtime * 1000, 3)})
    rows.sort(key=lambda r: -r["total_ms"])
    return {"functions": rows[:30], "sql_wait_ms": round(channel.sql_seconds * 1000, 3)}


def with_order(params):
    """The declared order survives storage (JSON objects have no order): "order" per parameter."""
    if not isinstance(params, dict):
        return params
    out = {}
    for i, (k, v) in enumerate(params.items()):
        if isinstance(v, dict):
            v = {**v, "order": i}
            if isinstance(v.get("columns"), dict):
                v["columns"] = with_order(v["columns"])  # grid columns keep their order too
        out[k] = v
    return out


def inspect(channel, msg):
    """Check syntax and extract PARAMS/docs without running (RF-005-08)."""
    import ast
    source = msg.get("source", "")
    resp = {"type": "inspection", "ok": True, "params": None,
            "docs": None, "error": None, "has_main": False, "has_check": False}
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        resp.update(ok=False, error={"line": e.lineno, "message": e.msg})
        channel.send(resp)
        return
    resp["docs"] = ast.get_docstring(tree)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "check":
            resp["has_check"] = True          # spec 081 (D5): written in the program, never imported
        if isinstance(node, ast.FunctionDef) and node.name == "main":
            resp["has_main"] = True
            if not resp["docs"]:
                resp["docs"] = ast.get_docstring(node)
        if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "PARAMS" for t in node.targets):
            try:
                resp["params"] = with_order(ast.literal_eval(node.value))
            except ValueError:
                resp["error"] = {"line": node.lineno, "message": "PARAMS deve ser um literal"}
    resp["lint"] = lint_program(tree, source)
    resp["writing"], resp["uses"] = program_effects(tree)
    channel.send(resp)


# Spec 056 (RF-056-03): does the program write, and through what? Per top-level function: the ones that write by
# themselves (SQL that changes data, e-mail, files, remote calls, HTTP other than reading) or call a local one that
# does; and the edges "function>library:function" (or ">program" for ana.call) to what it uses. The catalog joins
# the edges of all programs, so a report that only reads through a library is not taken for one that writes.
WRITE_SQL_RE = re.compile(r"\b(INSERT\s+INTO|UPDATE\s+[\w.\"]+\s+SET|DELETE\s+FROM|MERGE\s+INTO|TRUNCATE)\b", re.I)
WRITE_CALLS = {"sql_exec", "sql_batch", "send_email", "schedule_job", "remote", "set_value", "simulate"}
READ_FILE_CALLS = {"get", "list", "folder", "partner_folder"}   # folders made on first use are not business writes
DB_CALL_RE = re.compile(r"\b([a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*)\s*\(", re.I)


def program_effects(tree):
    """(writing functions — "*" for module-level code —, edges "src>target")."""
    import ast

    def is_ana(node, name=None):
        if name is None:
            return isinstance(node, ast.Name) and node.id == "ana"
        return isinstance(node, ast.Attribute) and node.attr == name and is_ana(node.value)

    modules, functions = {}, {}                       # alias → "lib.mod"; alias → ["lib.mod:func", …]
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("ana_lib."):
            rest = node.module[len("ana_lib."):]
            for a in node.names:
                alias = a.asname or a.name
                modules[alias] = f"{rest}.{a.name}"                       # from ana_lib.x import mod
                functions[alias] = [f"{rest}:{a.name}", f"{rest}.{a.name}:{a.name}"]   # from ana_lib.x.mod import f
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith("ana_lib.") and a.asname:
                    modules[a.asname] = a.name[len("ana_lib."):]

    def writes_here(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return bool(WRITE_SQL_RE.search(node.value))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            f = node.func
            if is_ana(f.value) and f.attr in WRITE_CALLS:
                return True
            if is_ana(f.value) and f.attr == "http":
                method = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "method"), None)
                return not (isinstance(method, ast.Constant) and str(method.value).upper() in ("GET", "HEAD"))
            if is_ana(f.value, "files") and f.attr not in READ_FILE_CALLS:
                return True
        return False

    tops = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            tops[node.name] = node
    writing, calls, edges = set(), {}, set()
    module_level = [n for n in tree.body if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
    for src, body in list(tops.items()) + [("*", module_level)]:
        nodes = (x for n in body for x in ast.walk(n)) if isinstance(body, list) else ast.walk(body)
        local = calls.setdefault(src, set())
        for x in nodes:
            if writes_here(x):
                writing.add(src)
            if isinstance(x, ast.Constant) and isinstance(x.value, str):
                # Database functions the SQL calls ("SELECT flow.skip(…)"): the catalog reads whether they write.
                edges.update(f"{src}>db:{m.lower()}" for m in DB_CALL_RE.findall(x.value))
            if isinstance(x, ast.Name) and isinstance(x.ctx, ast.Load):
                if x.id in tops and x.id != src:
                    local.add(x.id)
                for t in functions.get(x.id, []):
                    edges.add(f"{src}>{t}")
            elif isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and x.value.id in modules:
                edges.add(f"{src}>{modules[x.value.id]}:{x.attr}")
            elif (isinstance(x, ast.Call) and isinstance(x.func, ast.Attribute) and is_ana(x.func.value)
                  and x.func.attr in ("call", "spawn") and x.args and isinstance(x.args[0], ast.Constant)):
                edges.add(f"{src}>{x.args[0].value}")
    changed = True
    while changed:                                    # a function that calls a local writing one writes too
        changed = False
        for src, called in calls.items():
            if src not in writing and called & writing:
                writing.add(src)
                changed = True
    return sorted(writing), sorted(edges)


# ---------------------------------------------------------------------------
# Static analysis of the program's SQL (spec 019, RF-019-07b)
# ---------------------------------------------------------------------------

SQL_CALLS = {"sql", "sql_one", "sql_value", "sql_exec", "sql_batch"}
TABLE_RE = re.compile(r"\b(?:FROM|JOIN|UPDATE|INTO)\s+([a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*)", re.I)
SQL_RULES = [
    ("select_star", "info", re.compile(r"\bSELECT\s+(DISTINCT\s+)?([A-Z_][A-Z0-9_]*\.)?\*", re.I),
     "SELECT * traz colunas que o programa não usa e quebra quando a tabela muda.",
     "Liste só as colunas usadas."),
    ("leading_wildcard", "warning", re.compile(r"\bI?LIKE\s+'%", re.I),
     "LIKE '%…' (curinga no início) não usa índice: lê a tabela inteira.",
     "Use índice trigram (CREATE EXTENSION pg_trgm; CREATE INDEX … USING gin (coluna gin_trgm_ops)) ou busca textual."),
    ("not_in_subquery", "warning", re.compile(r"\bNOT\s+IN\s*\(\s*SELECT\b", re.I),
     "NOT IN (SELECT …) costuma ser lento e não encontra nada se a subconsulta tiver NULL.",
     "Use NOT EXISTS (SELECT 1 FROM … WHERE …)."),
    ("order_random", "warning", re.compile(r"\bORDER\s+BY\s+RANDOM\s*\(\s*\)", re.I),
     "ORDER BY random() ordena a tabela inteira a cada chamada.",
     "Para amostras use TABLESAMPLE SYSTEM (n) ou sorteie pela chave."),
    ("offset_pagination", "info", re.compile(r"\bOFFSET\b", re.I),
     "Paginação por OFFSET lê e descarta todas as linhas anteriores: cada página fica mais lenta que a outra.",
     "Pagine pela chave: WHERE id > $1 ORDER BY id LIMIT n."),
]
WHERE_FUNC_RE = re.compile(r"\b(LOWER|UPPER|DATE_TRUNC|DATE|TO_CHAR|COALESCE|TRIM|SUBSTRING|EXTRACT|CAST)\s*\(\s*[A-Z_][A-Z0-9_.]*", re.I)
CLAUSE_END_RE = re.compile(r"\b(GROUP\s+BY|ORDER\s+BY|LIMIT|RETURNING|HAVING|UNION)\b", re.I)


def _where_clauses(sql):
    """Each WHERE clause up to the end of its own parenthesis level; FILTER (WHERE …) of
    aggregates is not a row filter and is skipped."""
    out = []
    for m in re.finditer(r"\bWHERE\b", sql, re.I):
        if re.search(r"\bFILTER\s*\(\s*$", sql[:m.start()], re.I):
            continue
        depth, i, rest = 0, m.end(), sql[m.end():]
        end = len(rest)
        for i, ch in enumerate(rest):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth < 0:
                    end = i
                    break
            elif depth == 0 and CLAUSE_END_RE.match(rest, i) and (i == 0 or not rest[i - 1].isalnum()):
                end = i
                break
        out.append(rest[:end])
    return out


BATCH_TARGET_RE = re.compile(
    r"^\s*(?:UPDATE\s+(?:ONLY\s+)?(?P<ut>[a-z_][a-z0-9_.]*)(?:\s+(?:AS\s+)?(?P<ua>(?!SET\b)[a-z_][a-z0-9_]*))?\s+SET\b"
    r"|DELETE\s+FROM\s+(?:ONLY\s+)?(?P<dt>[a-z_][a-z0-9_.]*)(?:\s+(?:AS\s+)?(?P<da>(?!USING\b)[a-z_][a-z0-9_]*))?"
    r"\s+USING\b)", re.I)


def _top_words(sql, words):
    """(start, end, WORD) of `words` outside parentheses and quoted text."""
    rx = re.compile(r"(" + "|".join(words) + r")\b", re.I)
    out, depth, i, n = [], 0, 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            j = i + 1
            while j < n and not (sql[j] == "'" and sql[j + 1:j + 2] != "'"):
                j += 2 if sql[j] == "'" else 1
            i = j + 1
            continue
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0 and (i == 0 or not (sql[i - 1].isalnum() or sql[i - 1] == "_")):
            m = rx.match(sql, i)
            if m:
                out.append((m.start(), m.end(), m.group(1).upper()))
                i = m.end()
                continue
        i += 1
    return out


def batch_unbounded(sql):
    """L-110: an UPDATE or DELETE joined to unnest(…) by the key (`… FROM unnest($1, …) AS x(id, …) WHERE t.id = x.id`)
    reads the table whole when the batch is large next to it in the plan made for the values, and by the key in the
    generic plan the connection adopts after 5 runs: what it reads depends on the connection's history. The key also
    as `t.id = ANY($1)` (the same array) makes the table be read by its index in both plans. Only a join by a column of
    the table (a top-level equality with a column of the batch) is this class: a match inside OR, or by a computed
    value, is not read by the key in either plan."""
    m = BATCH_TARGET_RE.match(sql or "")
    if not m:
        return False
    table = m.group("ut") or m.group("dt")
    alias = m.group("ua") or m.group("da") or table.split(".")[-1]
    words = _top_words(sql, ("FROM", "USING", "WHERE", "RETURNING"))
    if m.group("dt"):
        start = m.end()
    else:
        start = next((e for s, e, w in words if w == "FROM" and s >= m.end()), None)
    where = next(((s, e) for s, e, w in words if w == "WHERE" and start is not None and s >= start), None)
    if start is None or where is None or not re.search(r"\bunnest\s*\(", sql[start:where[0]], re.I):
        return False
    end = next((s for s, e, w in words if w == "RETURNING" and s > where[1]), len(sql))
    cond = sql[where[1]:end]
    cuts = [0] + [x for s, e, w in _top_words(cond, ("AND",)) for x in (s, e)] + [len(cond)]
    conjuncts = [cond[cuts[k]:cuts[k + 1]].strip() for k in range(0, len(cuts), 2)]
    own = r"(?:" + re.escape(alias) + r"\.)?[a-z_][a-z0-9_]*"
    other = r"(?!" + re.escape(alias) + r"\.)[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*"
    by_key = re.compile(rf"^(?:{own}\s*=\s*{other}|{other}\s*=\s*{own})$", re.I)
    any_key = re.compile(rf"^{own}\s*=\s*ANY\s*\(", re.I)
    # Joined to the batch by a column of the table (a top-level equality), and no column of the table in = ANY(…).
    return any(by_key.match(c) for c in conjuncts) and not any(any_key.match(c) for c in conjuncts)


def _check_sql(text):
    out = []
    for rule, severity, rx, message, suggestion in SQL_RULES:
        if rx.search(text):
            out.append((rule, severity, message, suggestion))
    if batch_unbounded(text):
        out.append(("batch_join_unbounded", "warning",
                    "Atualização em lote juntada a unnest só pela chave: conforme o tamanho do lote e o plano que a "
                    "conexão guardou, o banco lê a tabela inteira.",
                    "Repita a chave com o mesmo vetor: … WHERE t.id = x.id AND t.id = ANY($1). A tabela passa a ser "
                    "lida pelo índice nos dois planos."))
    head = text.lstrip().split(None, 1)[0].upper() if text.strip() else ""
    wheres = _where_clauses(text)
    if head in ("UPDATE", "DELETE") and not wheres:
        out.append(("no_where", "critical", f"{head} sem WHERE altera a tabela inteira.",
                    "Confirme que é isso mesmo; senão, filtre com WHERE."))
    if any(WHERE_FUNC_RE.search(w) for w in wheres):
        out.append(("function_on_column", "info",
                    "Função sobre coluna no filtro impede o índice comum dessa coluna.",
                    "Crie um índice de expressão (ex.: CREATE INDEX … ON t (lower(col))) ou compare com o valor já transformado."))
    # Only a real table read whole counts (not unnest(…), generate_series(…) or no table at all).
    if head == "SELECT" and not wheres and re.search(r"\bFROM\s+[a-z_][a-z0-9_]*\.[a-z_]", text, re.I) \
            and not re.search(r"\bLIMIT\b", text, re.I):
        out.append(("unbounded_select", "info",
                    "Consulta sem filtro nem LIMIT: o tempo cresce junto com a tabela.",
                    "Filtre (WHERE), pagine (LIMIT) ou leia de uma visão resumida."))
    return out


def is_write(sql):
    return ((sql or "").split(None, 1) or [""])[0].upper() in ("INSERT", "UPDATE", "DELETE")


LINT_OK_RE = re.compile(r"#\s*ana:lint-ok\s+([a-z_,\s]+?)\s*(?:[—-]|$)")


def acceptances(source):
    """{line: {rule, ...}} of the `# ana:lint-ok rule[, rule] — reason` markers."""
    accepted = {}
    for n, text in enumerate(source.splitlines(), start=1):
        m = LINT_OK_RE.search(text)
        if m:
            accepted[n] = {r.strip() for r in m.group(1).split(",") if r.strip()}
    return accepted


def accept(accepted, used, span, rules):
    """True when a marker in `span` accepts one of `rules`; the (line, rule) that did is noted in `used` (L-071: a
    marker that accepts nothing is itself a finding)."""
    hit = [(n, r) for n in span for r in rules if r in accepted.get(n, ())]
    used.update(hit)
    return bool(hit)


def lint_sql(tree, source="", used=None):
    """Findings: [{line, rule, severity, message, suggestion, sql, tables}].

    `# ana:lint-ok rule[, rule] — reason` on the call's lines (or the line above) accepts a
    finding on purpose (e.g. LIKE '%x%' backed by a trigram index). The markers that accepted something go to
    `used` as (line, rule)."""
    import ast
    findings = []
    used = set() if used is None else used
    accepted = acceptances(source)
    loops = (ast.For, ast.AsyncFor, ast.While)
    comps = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)

    def add(node, rule, severity, message, suggestion, text=""):
        span = range(node.lineno - 1, (getattr(node, "end_lineno", None) or node.lineno) + 1)
        # A write in a loop is reported as write_in_loop (lint_program): either name accepts it (L-071).
        rules = (rule, "write_in_loop") if rule == "sql_in_loop" and is_write(text) else (rule,)
        if accept(accepted, used, span, rules):
            return
        findings.append({"line": node.lineno, "rule": rule, "severity": severity, "message": message,
                         "suggestion": suggestion, "sql": " ".join(text.split())[:200],
                         "tables": sorted({t.lower() for t in TABLE_RE.findall(text)})})

    # Spec 081 (D6): text made by ana.range_sql holds only $n placeholders and a checked column — safe to join.
    def is_range_sql(n):
        return isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "range_sql" \
            and isinstance(n.func.value, ast.Name) and n.func.value.id == "ana"
    safe_names = {t.id for n in ast.walk(tree) if isinstance(n, ast.Assign) and is_range_sql(n.value)
                  for t in n.targets if isinstance(t, ast.Name)}
    unsafe_names = {t.id for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign))
                    and not (isinstance(n, ast.Assign) and is_range_sql(n.value))
                    for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}
    safe_names -= unsafe_names                       # a name also assigned from something else is not safe

    def dynamic_parts(arg):
        if isinstance(arg, ast.JoinedStr):
            return [v.value for v in arg.values if isinstance(v, ast.FormattedValue)]
        if isinstance(arg, ast.BinOp):
            return dynamic_parts(arg.left) + dynamic_parts(arg.right)
        if isinstance(arg, ast.Constant):
            return []
        return [arg]

    def only_range_sql(arg):
        parts = dynamic_parts(arg)
        return bool(parts) and all(is_range_sql(x) or isinstance(x, ast.Name) and x.id in safe_names for x in parts)

    def visit(node, in_loop, params=frozenset()):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            a = node.args
            params = frozenset(x.arg for x in a.posonlyargs + a.args + a.kwonlyargs) \
                | ({a.vararg.arg} if a.vararg else set()) | ({a.kwarg.arg} if a.kwarg else set())
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in SQL_CALLS \
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "ana" and node.args:
            arg = node.args[0]
            text = ""
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                text = arg.value
            elif isinstance(arg, ast.JoinedStr) and any(isinstance(v, ast.FormattedValue) for v in arg.values) \
                    or isinstance(arg, ast.BinOp) and isinstance(arg.op, (ast.Add, ast.Mod)) and not _all_literal(arg) \
                    or isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute) and arg.func.attr == "format":
                text = _literal_parts(arg)
                used = {n.id for n in ast.walk(arg) if isinstance(n, ast.Name)}
                if (isinstance(arg, (ast.JoinedStr, ast.BinOp))) and only_range_sql(arg):
                    pass
                elif used & params:
                    add(node, "dynamic_sql", "serious",
                        "Valor recebido pela função entra no texto do SQL: risco de injeção de SQL e o plano não é reaproveitado.",
                        "Passe os valores como parâmetros ($1, $2…); para nomes de colunas, escolha de uma lista fixa.", text)
                else:
                    add(node, "dynamic_sql", "warning",
                        "SQL montado a partir de valores do próprio código (ex.: lista de colunas): seguro só se nada vier do usuário.",
                        "Confirme a origem dos valores; quando der, prefira texto fixo com parâmetros ($1, $2…).", text)
            elif isinstance(arg, ast.BinOp):
                text = _literal_parts(arg)
            if in_loop and node.func.attr != "sql_batch":
                add(node, "sql_in_loop", "warning",
                    "Consulta dentro de laço: uma ida ao banco por item (N+1) — fica lenta com volume.",
                    "Use ana.sql_batch para gravar em lote, ou leia tudo de uma vez com WHERE id = ANY($1) / JOIN.", text)
            for rule, severity, message, suggestion in _check_sql(text) if text else []:
                add(node, rule, severity, message, suggestion, text)
        if isinstance(node, loops):
            for field, value in ast.iter_fields(node):
                inner = in_loop or field in ("body", "orelse", "test") and not (isinstance(node, (ast.For, ast.AsyncFor)) and field == "orelse")
                for child in (value if isinstance(value, list) else [value]):
                    if isinstance(child, ast.AST):
                        visit(child, inner, params)
            return
        if isinstance(node, comps):
            # The first iterable is evaluated once, outside the loop: {r["id"]: r for r in ana.sql(...)}.
            first = node.generators[0]
            visit(first.iter, in_loop, params)
            for child in ast.iter_child_nodes(node):
                if child is first:
                    visit(first.target, True, params)
                    for cond in first.ifs:
                        visit(cond, True, params)
                elif isinstance(child, ast.AST):
                    visit(child, True, params)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, in_loop, params)

    visit(tree, False)
    return sorted(findings, key=lambda f: (f["line"], f["rule"]))


# ---------------------------------------------------------------------------
# Quality gate inspection (spec 064, RF-064-01): security, performance, robustness, product standards and
# disk, on top of the SQL analysis. Every finding has a category and a fingerprint (rule + the text of its
# line), stable when lines move: the baseline and the exemptions refer to it.
# ---------------------------------------------------------------------------

CATEGORY = {"dynamic_sql": "security", "hardcoded_secret": "security", "eval_exec": "security",
            "dynamic_import": "security", "forbidden_import": "security", "file_access": "security",
            "sensitive_output": "security",
            "no_where": "robustness", "swallowed_exception": "robustness", "generic_error": "robustness",
            "endless_loop": "robustness",
            "error_code": "standards", "param_label": "standards", "foreign_terms": "standards",
            "write_in_loop": "disk", "param_rule": "robustness", "check_writes": "robustness",
            "check_signature": "robustness", "orphan_acceptance": "standards"}
SEVERITY_ORDER = {"info": 0, "warning": 1, "serious": 2, "critical": 3}
SECRET_NAME_RE = re.compile(r"(passw|passwd|senha|secret|segredo|token|api_?key|private_?key|credential)", re.I)
FORBIDDEN_MODULES = {"os", "subprocess", "socket", "shutil", "urllib", "http", "requests", "ctypes", "multiprocessing",
                     "pickle", "marshal", "ftplib", "smtplib", "telnetlib", "paramiko", "pathlib", "tempfile", "signal",
                     "threading", "asyncio", "importlib", "sys", "builtins"}
EXTERNAL_CALLS = {"http", "remote", "send_email"}
ERROR_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
# P2: the product never uses another vendor's nomenclature (identifiers, texts, comments).
FOREIGN_TERMS_RE = re.compile(r"\b(ABAP|BAPI|IDoc|mandante|LUW|transaction code|business partner)\b", re.I)


def fingerprint(rule, line_text):
    import hashlib
    return hashlib.sha1((rule + "|" + " ".join(line_text.split())).encode()).hexdigest()[:16]


def _cond_fields(cond):
    """The fields a restricted rule reads."""
    if isinstance(cond, list):
        return [r.get("field") for r in cond if isinstance(r, dict)]
    if isinstance(cond, dict):
        return [r.get("field") for c in cond.get("any") or [] if isinstance(c, list) for r in c if isinstance(r, dict)] + \
               [r.get("field") for r in cond.get("except") or [] if isinstance(r, dict)]
    return [None]


def params_rule_problems(dict_node):
    """Spec 081 (D8): [(key node, message)] for the declared rules of PARAMS that cannot work."""
    import ast
    try:
        decl = ast.literal_eval(dict_node)
    except (ValueError, SyntaxError):
        return []
    if not isinstance(decl, dict):
        return []
    keys = {k.value: k for k in dict_node.keys if isinstance(k, ast.Constant)}
    out = []
    deps = {}
    for name, spec in decl.items():
        if not isinstance(spec, dict):
            continue
        node = keys.get(name)
        for rule in ("show_when", "required_when"):
            if spec.get(rule) is None:
                continue
            fields = _cond_fields(spec[rule])
            for f in fields:
                if f not in decl:
                    out.append((node, f"{name}: {rule} cita o campo {f!r}, que não existe em PARAMS"))
                elif f == name:
                    out.append((node, f"{name}: {rule} depende do próprio campo"))
            if rule == "show_when":
                deps[name] = {f for f in fields if f in decl and f != name}
        if spec.get("required") and spec.get("required_when") is not None:
            out.append((node, f"{name}: required_when num campo que já é obrigatório"))
        pattern = spec.get("pattern")
        if pattern is not None:
            if not isinstance(pattern, str) or len(pattern) > PATTERN_MAX:
                out.append((node, f"{name}: pattern deve ser um texto de até {PATTERN_MAX} caracteres"))
            else:
                try:
                    re.compile(pattern)
                except re.error as e:
                    out.append((node, f"{name}: pattern inválido ({e})"))
        for k in ("min", "max"):
            lim = spec.get(k)
            if isinstance(lim, dict) and lim.get("field") not in decl:
                out.append((node, f"{name}: {k} cita o campo {lim.get('field')!r}, que não existe em PARAMS"))
        lo, hi = spec.get("min"), spec.get("max")
        if lo is not None and hi is not None and not isinstance(lo, dict) and not isinstance(hi, dict):
            try:
                if PARAM_TYPES.get(spec.get("type", "str"), str)(lo) > PARAM_TYPES.get(spec.get("type", "str"), str)(hi):
                    out.append((node, f"{name}: min maior que max"))
            except (ValueError, TypeError, decimal.InvalidOperation):
                out.append((node, f"{name}: min ou max não é do tipo {spec.get('type', 'str')}"))
    # A cycle of show_when (A shows by B, B by A) never settles.
    state = {}

    def visit(n, path):
        if state.get(n) == 1:
            return path[path.index(n):] + [n]
        if state.get(n) == 2:
            return None
        state[n] = 1
        for d in deps.get(n, ()):
            cyc = visit(d, path + [n])
            if cyc:
                return cyc
        state[n] = 2
        return None
    for n in deps:
        cyc = visit(n, [])
        if cyc:
            out.append((keys.get(cyc[0]), "show_when circular: " + " → ".join(cyc)))
            break
    return out


def lint_program(tree, source=""):
    """All findings of a program: [{line, rule, category, severity, message, suggestion, fingerprint, ...}]."""
    import ast
    lines = source.splitlines()
    used = set()
    findings = lint_sql(tree, source, used)
    for f in findings:
        if f["rule"] == "sql_in_loop" and is_write(f.get("sql", "")):
            f.update(rule="write_in_loop", message="Gravação dentro de laço: uma escrita por item gasta disco e tempo (P15).",
                     suggestion="Grave em lote com ana.sql_batch, ou num só comando com unnest($1::…[]) e a chave também em = ANY($1).")
    accepted = acceptances(source)
    extra = []

    def add(node, rule, severity, message, suggestion):
        line = getattr(node, "lineno", 1)
        span = range(line - 1, (getattr(node, "end_lineno", None) or line) + 1)
        if accept(accepted, used, span, (rule,)):
            return
        extra.append({"line": line, "rule": rule, "severity": severity, "message": message, "suggestion": suggestion,
                      "sql": "", "tables": []})

    def is_ana(node, names):
        return isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in names \
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "ana"

    def in_loops(tree):
        """Calls inside for/while bodies (comprehension sources excluded, like the SQL rule)."""
        out = set()
        for loop in ast.walk(tree):
            if isinstance(loop, (ast.For, ast.AsyncFor, ast.While)):
                for part in loop.body:
                    for n in ast.walk(part):
                        out.add(id(n))
        return out
    looped = in_loops(tree)

    for node in ast.walk(tree):
        # ---------------- security
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str) \
                and len(node.value.value) >= 8:
            for t in node.targets:
                name = t.id if isinstance(t, ast.Name) else (t.attr if isinstance(t, ast.Attribute) else "")
                if SECRET_NAME_RE.search(name) and not node.value.value.isupper():
                    add(node, "hardcoded_secret", "critical", "Segredo ou senha escrito no código: vaza em versões, pacotes e cópias.",
                        "Guarde no cofre (conector com segredo, spec 017) e leia em tempo de execução.")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in ("eval", "exec", "compile", "__import__"):
                add(node, "eval_exec", "critical", f"{node.func.id}() executa texto como código: porta para injeção e impossível de revisar.",
                    "Use estruturas de dados e funções conhecidas; para expressões de negócio, a linguagem fechada do ANA.")
            elif node.func.id == "open":
                add(node, "file_access", "serious", "Arquivo aberto direto no disco do servidor: fora do controle de acesso e da auditoria.",
                    "Use ana.files (repositório de arquivos, spec 016).")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "import_module" \
                and node.args and not isinstance(node.args[0], ast.Constant):
            add(node, "dynamic_import", "serious", "Importação com nome calculado: o código que roda depende de um texto.",
                "Importe pelo nome fixo; se precisar escolher, use uma lista fechada de módulos.")
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            bad = sorted({m.split(".")[0] for m in mods if m.split(".")[0] in FORBIDDEN_MODULES})
            if bad:
                add(node, "forbidden_import", "serious",
                    f"Acesso a rede, arquivos ou processos fora das APIs do ANA ({', '.join(bad)}).",
                    "Use as APIs do ANA: ana.http/ana.remote (conectores), ana.files, ana.spawn.")
        if (is_ana(node, {"log"}) or isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print") \
                and any(isinstance(n, ast.Name) and SECRET_NAME_RE.search(n.id) for a in node.args for n in ast.walk(a)):
            add(node, "sensitive_output", "serious", "Senha, token ou segredo vai para o log ou para a saída.",
                "Não registre o valor; registre só que existe (ex.: 'token definido').")
        # ---------------- performance: external calls in loops
        if is_ana(node, EXTERNAL_CALLS) and id(node) in looped:
            add(node, "external_in_loop", "warning", "Chamada externa dentro de laço: uma ida e volta por item.",
                "Junte os itens numa chamada só, ou enfileire (ana.call com fila) e processe em lote.")
        # ---------------- robustness
        if isinstance(node, ast.ExceptHandler) and all(isinstance(b, (ast.Pass, ast.Continue)) or
                                                       isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant)
                                                       for b in node.body):
            broad = node.type is None or isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException")
            add(node, "swallowed_exception", "serious" if broad else "warning",
                "Exceção engolida: o erro some e o resultado fica errado sem ninguém saber.",
                "Trate o caso esperado, registre com ana.log ou deixe o erro subir com ana.Error(código, mensagem).")
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and isinstance(node.exc.func, ast.Name) \
                and node.exc.func.id in ("Exception", "ValueError", "RuntimeError", "KeyError", "TypeError", "AssertionError"):
            add(node, "generic_error", "warning", "Erro sem código de negócio: a tela e a API não sabem o que aconteceu nem como resolver.",
                "Use ana.Error(\"CODIGO\", \"mensagem que diz como resolver\").")
        if isinstance(node, ast.While) and isinstance(node.test, ast.Constant) and node.test.value is True:
            exits = [n for part in node.body for n in ast.walk(part) if isinstance(n, (ast.Break, ast.Return, ast.Raise))]
            if not exits:
                add(node, "endless_loop", "serious", "Laço sem condição de parada: a execução só termina pelo limite de tempo.",
                    "Dê uma condição ao while ou um break/return alcançável.")
        # ---------------- product standards (P2, P2a)
        if is_ana(node, {"Error"}) and node.args and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str) and not ERROR_CODE_RE.match(node.args[0].value):
            add(node, "error_code", "warning", "Código de erro fora do padrão: códigos são em inglês, maiúsculas e sublinhado.",
                "Ex.: ana.Error(\"ORDER_NOT_FOUND\", \"pedido 12 não encontrado\").")
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PARAMS" for t in node.targets) \
                and isinstance(node.value, ast.Dict):
            for k, v in zip(node.value.keys, node.value.values):
                if isinstance(v, ast.Dict) and not any(isinstance(x, ast.Constant) and x.value == "label" for x in v.keys):
                    add(k or node, "param_label", "info", "Parâmetro sem rótulo: a tela mostra o nome técnico.",
                        "Inclua \"label\": \"texto para a pessoa\".")
        # ---------------- declared screen rules (spec 081, D8)
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PARAMS" for t in node.targets) \
                and isinstance(node.value, ast.Dict):
            for problem in params_rule_problems(node.value):
                add(problem[0] or node, "param_rule", "serious", problem[1],
                    "Corrija a regra: ela vale na tela, na API, no agendador e no assistente.")
        if isinstance(node, ast.FunctionDef) and node.name == "check" and node in tree.body:
            writing = program_effects(tree)[0]
            if "check" in writing:
                add(node, "check_writes", "critical", "A conferência da rotina (check) grava: ela roda a cada pausa na digitação e antes de main.",
                    "check só lê e devolve {errors, warnings}; grave em main.")
            # L-066: a top-level check is the routine's own check, called with the routine's parameters before main —
            # a helper of the program with that name breaks every run.
            declared = next(({k.value for k in n.value.keys if isinstance(k, ast.Constant)} for n in tree.body
                             if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PARAMS" for t in n.targets)
                             and isinstance(n.value, ast.Dict)), None)
            a = node.args
            needed = [x.arg for x in (a.posonlyargs + a.args)[:len(a.posonlyargs + a.args) - len(a.defaults)]]
            needed += [x.arg for x, d in zip(a.kwonlyargs, a.kw_defaults) if d is None]
            if declared is not None and [x for x in needed if x not in declared]:
                add(node, "check_signature", "critical",
                    "check no nível do programa é a conferência da rotina: roda com os parâmetros antes de main, e "
                    f"{', '.join(x for x in needed if x not in declared)} não é parâmetro — toda execução falha.",
                    "Dê outro nome à função auxiliar, ou receba só parâmetros declarados em PARAMS.")
    for n, text in enumerate(lines, start=1):
        if FOREIGN_TERMS_RE.search(text) and not accept(accepted, used, (n - 1, n), ("foreign_terms",)):
            extra.append({"line": n, "rule": "foreign_terms", "severity": "warning",
                          "message": "Nomenclatura de outro fornecedor: o ANA usa os próprios termos (P2).",
                          "suggestion": "Troque pelo termo do ANA (ex.: empresa, pessoa, rotina).", "sql": "", "tables": []})
    # L-071: a marker that accepted nothing — away from its line (it is valid only on the call's lines or the line
    # above), naming a rule that never fires there, or left behind after the code changed.
    for n in sorted(accepted):
        for rule in sorted(accepted[n] - {r for (m, r) in used if m == n}):
            extra.append({"line": n, "rule": "orphan_acceptance", "severity": "warning",
                          "message": f"Aceitação de {rule} que não aceita nada: ela vale só na linha da chamada ou na "
                                     "linha de cima, e ali não há esse achado.",
                          "suggestion": "Ponha a aceitação logo acima da chamada, corrija o nome da regra, ou apague-a "
                                        "se o código mudou.", "sql": "", "tables": []})
    out = findings + extra
    for f in out:
        f["category"] = CATEGORY.get(f["rule"], "performance")
        text = lines[f["line"] - 1] if 0 < f["line"] <= len(lines) else ""
        f["fingerprint"] = fingerprint(f["rule"], text)
    return sorted(out, key=lambda f: (f["line"], f["rule"]))


def _all_literal(node):
    """Text built only from fixed pieces ("a" + "b", "x" if flag else "") is still fixed text."""
    import ast
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _all_literal(node.left) and _all_literal(node.right)
    if isinstance(node, ast.IfExp):
        return _all_literal(node.body) and _all_literal(node.orelse)
    return False


def _literal_parts(node):
    """The literal text of a SQL built from pieces (enough to apply the text rules)."""
    import ast
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else " ? " for v in node.values)
    if isinstance(node, ast.BinOp):
        return _literal_parts(node.left) + " " + _literal_parts(node.right)
    if isinstance(node, ast.IfExp):
        return _literal_parts(node.body)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return _literal_parts(node.func.value)
    return " ? "


def entry_point():
    memory = int(os.environ.get("ANA_PY_MEMORY_MB", "512"))
    cpu = int(os.environ.get("ANA_PY_CPU_S", "3600"))
    output_limit = int(os.environ.get("ANA_OUTPUT_MAX_KB", "512")) * 1024

    # The protocol uses copies of fds 0/1; the originals are neutralized so that
    # accidental writes to fd 1 (e.g. C extensions) cannot corrupt frames.
    stream_in = os.fdopen(os.dup(0), "rb", buffering=0)
    stream_out = os.fdopen(os.dup(1), "wb", buffering=0)
    null = os.open(os.devnull, os.O_RDWR)
    os.dup2(null, 0)
    os.dup2(2, 1)
    sys.stdin = open(os.devnull, "r")

    apply_limits(memory, cpu)
    channel = Channel(stream_in, stream_out)
    try:
        channel.send({"type": "ready", "pid": os.getpid()})
        msg = channel.receive()
        kind = msg.get("type")
        if kind == "run":
            run(channel, msg, output_limit)
        elif kind == "inspect":
            inspect(channel, msg)
    except ChannelClosed:
        pass
    finally:
        sys.stdout = sys.__stdout__
        os._exit(0)


if __name__ == "__main__":
    entry_point()
