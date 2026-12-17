"""Runs science tools in a worker process with a hard timeout.

A thread can't be stopped, so a runaway SymPy call would keep a CPU busy forever. A process
pool can be thrown away: on timeout we kill the pool and start a new one.
"""

import asyncio
import concurrent.futures as cf
import threading

from app.sci import math as sci_math

TIMEOUT_S = 5.0
_lock = threading.Lock()
_pool: cf.ProcessPoolExecutor | None = None


def _get_pool() -> cf.ProcessPoolExecutor:
    global _pool
    with _lock:
        if _pool is None:
            _pool = cf.ProcessPoolExecutor(max_workers=2)
        return _pool


def _kill_pool() -> None:
    global _pool
    with _lock:
        pool, _pool = _pool, None
    if pool is not None:
        for proc in list(getattr(pool, "_processes", {}).values()):
            proc.kill()
        pool.shutdown(wait=False, cancel_futures=True)


def _math_job(args: dict) -> str:
    try:
        return sci_math.run(**args)
    except sci_math.MathInputError as e:
        return f"input error: {e}"
    except Exception as e:  # SymPy raises many kinds; the tutor sees the message
        return f"error: {type(e).__name__}: {e}"


async def _run(fn, args: dict, limit_s: float):
    loop = asyncio.get_running_loop()
    future = loop.run_in_executor(_get_pool(), fn, args)
    try:
        return await asyncio.wait_for(future, limit_s)
    except TimeoutError:
        _kill_pool()
        raise


async def run_math(args: dict, limit_s: float = TIMEOUT_S) -> str:
    try:
        return await _run(_math_job, args, limit_s)
    except TimeoutError:
        return f"error: the calculation took longer than {limit_s:.0f} s and was stopped"


def _grade_job(args: dict) -> dict:
    from app.learning.grading import grade

    return grade(**args)


def _generate_job(specs: list[dict]) -> list[dict]:
    from app.learning.generators import generate_many

    return generate_many(specs)


async def run_grade(args: dict, limit_s: float = TIMEOUT_S) -> dict:
    """Grade a learner's answer (untrusted input) in the worker process."""
    try:
        return await _run(_grade_job, args, limit_s)
    except TimeoutError:
        return {"status": "invalid", "feedback": "Câu trả lời này khó kiểm tra quá, bạn viết gọn hơn nhé."}


async def run_generate(specs: list[dict], limit_s: float = 20.0) -> list[dict]:
    """Build questions (and check their keys) in the worker process. Raises TimeoutError."""
    return await _run(_generate_job, specs, limit_s)


def shutdown() -> None:
    _kill_pool()
