# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import threading
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class QuiesceResult:
    ready: bool
    waited_ms: int
    remaining_tasks: tuple[str, ...]


class GameplayWorkGate:
    """Keep menu background work out of a running emulator session.

    Workers register before their thread is started.  A game launch closes the
    gate and waits for registered work to finish, removing the race where a
    cover download or drive scan survives the SDL/DRM handover.
    """

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._paused = False
        self._active: dict[str, int] = {}

    @property
    def paused(self) -> bool:
        with self._condition:
            return self._paused

    def begin(self, name: str) -> bool:
        with self._condition:
            if self._paused:
                return False
            self._active[name] = self._active.get(name, 0) + 1
            return True

    def finish(self, name: str) -> None:
        with self._condition:
            count = self._active.get(name, 0)
            if count <= 1:
                self._active.pop(name, None)
            else:
                self._active[name] = count - 1
            self._condition.notify_all()

    def pause(self, timeout: float) -> QuiesceResult:
        started = time.monotonic()
        deadline = started + max(0.0, timeout)
        with self._condition:
            self._paused = True
            while self._active:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._condition.wait(remaining)
            waited_ms = round((time.monotonic() - started) * 1000)
            tasks = tuple(sorted(self._active))
            return QuiesceResult(not tasks, waited_ms, tasks)

    def resume(self) -> None:
        with self._condition:
            self._paused = False
            self._condition.notify_all()
