"""Free-threaded (no-GIL) tests.

Scope: structtype's *internals* are thread-safe - lazily-built ``*Info``
objects, caches, and the hash cache. Concurrent use of separate objects, and
concurrent read-only use of shared objects, must work. Mutating a container
from one thread while another thread is dumping/encoding/validating it is
*not* supported; user containers are the caller's responsibility.
"""

import sys
import threading

import pytest

pytestmark = pytest.mark.skipif(
    not (hasattr(sys, "_is_gil_enabled") and not sys._is_gil_enabled()),
    reason="Requires a free-threaded Python build",
)

from dataclasses import dataclass
from typing import NamedTuple, Optional, TypedDict

from structtype import Struct
from structtype._core import _json_decode, _json_encode

from .utils import run_threads


class Point(Struct):
    x: int
    y: int


class Tree(TypedDict):
    value: int
    left: Optional["Tree"]
    right: Optional["Tree"]


@dataclass
class DNode:
    value: int
    next: Optional["DNode"] = None


class NNode(NamedTuple):
    value: int
    next: Optional["NNode"] = None


def test_import_works():
    p = Point(1, 2)
    assert p.x == 1


def test_dump_json():
    data = Point(1, 2).struct_dump_json()
    assert data == b'{"x":1,"y":2}'


def test_validate_json():
    p = Point.struct_validate_json(b'{"x":3,"y":4}')
    assert p == Point(3, 4)


def test_concurrent_dump_json():
    def worker(num):
        for _ in range(10):
            result = Point(num, num).struct_dump_json()
            assert result == f'{{"x":{num},"y":{num}}}'.encode()

    run_threads([lambda num=num: worker(num) for num in range(8)])


def test_concurrent_validate_json():
    data = b'{"x":1,"y":2}'

    def worker():
        for _ in range(100):
            result = Point.struct_validate_json(data)
            assert result == Point(1, 2)

    run_threads([worker for _ in range(8)])


def test_concurrent_struct_info_fastpath():
    """Concurrent decode/validate/check_types on the same class.

    Threads start before the first decode, so the StructInfo is created
    under contention (critical section) and then served via the lock-free
    fast path. Nested structs exercise the same at depth."""
    class Inner(Struct):
        v: int

    class Outer(Struct):
        inner: Inner

    data = b'{"inner":{"v":1}}'
    obj_dict = {"inner": {"v": 1}}
    nthreads = 8
    barrier = threading.Barrier(nthreads)
    errors = []

    def worker():
        try:
            barrier.wait()
            for _ in range(200):
                outer = Outer.struct_validate_json(data)
                assert outer == Outer(Inner(1))
                assert Outer.struct_validate(obj_dict) == Outer(Inner(1))
                assert outer.struct_check_types() is None
        except BaseException as e:
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(nthreads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []


def test_concurrent_dict_decode():
    """Stress concurrent untyped dict decoding from multiple threads.

    Repeated keys exercise shared-string reuse while distinct keys force fresh
    allocations; this guards against cross-thread corruption in the decoder's
    shared module state."""
    from structtype import StructAdapter

    adapter = StructAdapter(dict)
    repeated = [b'{"shared_key": 1}', b'{"shared_key": 2}']
    distinct = [(f'{{"key{i:03d}": {i}}}').encode() for i in range(2000)]

    def worker(seed):
        for i in range(2000):
            if i % 3 == 0:
                result = adapter.struct_validate_json(repeated[0])
                assert result == {"shared_key": 1}
            elif i % 3 == 1:
                result = adapter.struct_validate_json(repeated[1])
                assert result == {"shared_key": 2}
            else:
                index = (i + seed) % len(distinct)
                result = adapter.struct_validate_json(distinct[index])
                assert result == {f"key{index:03d}": index}

    run_threads([lambda seed=seed: worker(seed) for seed in range(8)])


def test_concurrent_self_referential_info_build():
    """Stress concurrent conversion of self-referential TypedDict/Dataclass/
    NamedTuple types. The info objects are cached before fields are built, so
    concurrent readers must wait for full initialization (no torn reads)."""
    from structtype import StructAdapter

    tree_adapter = StructAdapter(Tree)
    dnode_adapter = StructAdapter(DNode)
    nnode_adapter = StructAdapter(NNode)

    def worker():
        for _ in range(5000):
            tree = tree_adapter.struct_validate_json(
                b'{"value":1,"left":{"value":2,"left":null,"right":null},'
                b'"right":{"value":3,"left":null,"right":null}}'
            )
            assert tree == {
                "value": 1,
                "left": {"value": 2, "left": None, "right": None},
                "right": {"value": 3, "left": None, "right": None},
            }
            dnode = dnode_adapter.struct_validate_json(
                b'{"value":1,"next":{"value":2,"next":null}}'
            )
            assert dnode == DNode(1, DNode(2))
            nnode = nnode_adapter.struct_validate_json(b"[1,[2,[3]]]")
            assert nnode == NNode(1, NNode(2, NNode(3)))

    run_threads([worker for _ in range(8)])


class Color(int):
    pass


class Status(int):
    pass


class Order(Struct):
    color: Color
    status: Status


class Preference(Struct):
    color: Color
    status: Status


def test_concurrent_enum_cache_construction():
    """Stress concurrent TypeNode construction across multiple struct types
    that share the same IntEnum field type. Exercises the __structtype_cache__
    race on enum classes — without the critical section fix, two threads can
    both create and store an IntLookup, leaking one."""
    from structtype import StructAdapter

    order_adapter = StructAdapter(Order)
    pref_adapter = StructAdapter(Preference)

    order_json = b'{"color":1,"status":2}'
    pref_json = b'{"color":3,"status":4}'

    def worker(seed):
        for i in range(2000):
            if (i + seed) % 2 == 0:
                order = order_adapter.struct_validate_json(order_json)
                assert (order.color, order.status) == (1, 2)
            else:
                pref = pref_adapter.struct_validate_json(pref_json)
                assert (pref.color, pref.status) == (3, 4)

    run_threads([lambda seed=seed: worker(seed) for seed in range(8)])


def test_concurrent_class_creation_with_config():
    """Stress concurrent Struct class creation with class-body struct_config.

    Exercises the metaclass __new__ path (structmeta_apply_spec, namespace
    handling, resolved-config dict building) under free-threading. Each thread
    defines structs with distinct configs and validates the resolved config."""
    from structtype import StructConfig

    def worker(seed):
        for i in range(200):
            if (i + seed) % 3 == 0:
                ns = {"struct_config": StructConfig(frozen=True, order=True)}
                cls = type(f"Freeze{seed}_{i}", (Struct,), ns)
                assert cls.__struct_config__["frozen"] is True
                assert cls.__struct_config__["order"] is True
            elif (i + seed) % 3 == 1:
                ns = {"struct_config": StructConfig(kw_only=True)}
                cls = type(f"KwOnly{seed}_{i}", (Struct,), ns)
                assert cls.__struct_config__["kw_only"] is True
            else:
                cls = type(f"Plain{seed}_{i}", (Struct,), {})
                assert cls.__struct_config__["frozen"] is False

    run_threads([lambda seed=seed: worker(seed) for seed in range(8)])


def test_concurrent_nonascii_string_json_roundtrip():
    """Exercise the UTF-8 cache path from several threads (audit §2.1c/§4.1)."""
    values = [bytes(f"str-{i}-é", "utf-8").decode("utf-8") for i in range(8)]

    def worker():
        for _ in range(500):
            for value in values:
                assert _json_decode(_json_encode(value), type=str) == value

    run_threads([worker for _ in range(4)])
