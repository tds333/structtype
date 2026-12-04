import inspect
import subprocess
import sys
import textwrap
import threading
import types
import uuid
from contextlib import contextmanager

import pytest

emscripten_stack_limited = pytest.mark.skipif(
    sys.platform == "emscripten",
    reason="Pyodide can overflow the JS/Wasm stack before raising RecursionError",
)

requires_subprocess = pytest.mark.skipif(
    not getattr(subprocess, "_can_fork_exec", True),
    reason="subprocess support required",
)

requires_threads = pytest.mark.skipif(
    sys.platform == "emscripten",
    reason="threads are unavailable in Pyodide/WASM builds",
)

py315_or_later_only = pytest.mark.skipif(
    sys.version_info < (3, 15), reason="frozendict was added in 3.15"
)


def run_threads(workers, *, timeout=None):
    """Run zero-arg callables concurrently and surface worker failures here.

    Python does not propagate exceptions from ``threading.Thread`` to the
    caller, so an assertion inside a worker would otherwise be invisible to
    pytest. Capture every worker exception under a lock and re-raise the
    first one after all threads have been joined.
    """
    errors = []
    errors_lock = threading.Lock()

    def wrap(fn):
        try:
            fn()
        except BaseException as exc:  # noqa: BLE001
            with errors_lock:
                errors.append(exc)

    threads = [
        threading.Thread(target=wrap, args=(fn,), daemon=True) for fn in workers
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout)
    if errors:
        raise errors[0]
    if any(thread.is_alive() for thread in threads):
        raise TimeoutError("a worker thread did not finish in time")


def unmaterialized_str(text):
    """Return an equal string whose UTF-8 cache has not been populated.

    ``bytes(...).decode()`` creates a new compact non-ASCII string; nothing has
    called ``PyUnicode_AsUTF8`` on it yet.
    """
    return bytes(text, "utf-8").decode("utf-8")


@contextmanager
def temp_module(code):
    """Mutually recursive struct types defined inside functions don't work (and
    probably never will). To avoid populating a bunch of test structs in the
    top level of this module, we instead create a temporary module per test to
    exec whatever is needed for that test"""
    code = textwrap.dedent(code)
    name = f"temp_{uuid.uuid4().hex}"
    mod = types.ModuleType(name)
    sys.modules[name] = mod
    try:
        exec(code, mod.__dict__)
        yield mod
    finally:
        sys.modules.pop(name, None)


@contextmanager
def max_call_depth(n):
    cur_depth = len(inspect.stack(0))
    orig = sys.getrecursionlimit()
    try:
        # Our measure of the current stack depth can be off by a bit. Trying to
        # set a recursionlimit < the current depth will raise a RecursionError.
        # We just try again with a slightly higher limit, bailing after an
        # unreasonable amount of adjustments.
        for i in range(64):
            try:
                sys.setrecursionlimit(cur_depth + i + n)
                break
            except RecursionError:
                pass
        else:
            raise ValueError(
                "Failed to set low recursion limit, something is wrong here"
            )
        yield
    finally:
        sys.setrecursionlimit(orig)


@contextmanager
def package_not_installed(name):
    try:
        orig = sys.modules.get(name)
        sys.modules[name] = None
        yield
    finally:
        if orig is not None:
            sys.modules[name] = orig
        else:
            del sys.modules[name]
