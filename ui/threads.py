"""
threads.py - Safe communication from worker threads to tkinter.
Threads do NOT touch tkinter: they queue functions with post(),
and the main thread runs them every 30ms (start_pump).
"""
import queue
import traceback

_q = queue.SimpleQueue()


def post(fn):
    _q.put(fn)


def start_pump(root, interval=30):
    def pump():
        for _ in range(200):
            try:
                fn = _q.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                traceback.print_exc()
        root.after(interval, pump)
    root.after(interval, pump)
