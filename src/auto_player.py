import sys
import time
import threading

from src.level_parser import LevelData, TileHit

SPECIAL_KEY_NAMES = {
    "space": "space",
    "enter": "enter",
    "tab": "tab",
    "shift": "shift",
    "ctrl": "ctrl",
    "alt": "alt",
    "esc": "esc",
    "up": "up",
    "down": "down",
    "left": "left",
    "right": "right",
}


class AutoPlayer:

    def __init__(self, keys="space", min_gap_ms: float = 8.0, offset_ms: float = 0.0,
                 tap_hold_ms: float = 40.0, enable_screen_detection: bool = False):
        self.keyboard = None
        self.keys = self._normalize_keys(keys)
        self._key_idx = 0

        self._running = False
        self._thread: threading.Thread | None = None
        self._level: LevelData | None = None
        self._current_tile: int = 0
        self._start_time: float = 0.0
        self._progress_callback = None
        self._held_key = None
        self._held_release_perf: float | None = None
        self._start_index: int = 0
        self._min_press_gap_s: float = max(0.0, min_gap_ms) / 1000.0
        self._last_press_perf: float = float("-inf")
        self._offset_s: float = offset_ms / 1000.0
        self._tap_hold_s: float = max(0.0, tap_hold_ms) / 1000.0
        self._pending_releases: list = []
        
        self._enable_screen_detection = enable_screen_detection
        self._screen_capture = None
        if enable_screen_detection:
            try:
                from src.screen_capture import ScreenCapture
                self._screen_capture = ScreenCapture()
            except ImportError:
                self._enable_screen_detection = False

    def set_start_index(self, idx: int):
        self._start_index = max(0, int(idx))

    def load_level(self, level: LevelData):
        self._level = level
        self._current_tile = 0

    def set_progress_callback(self, callback):
        self._progress_callback = callback

    def _normalize_keys(self, keys) -> list:
        if isinstance(keys, str):
            keys = [keys]
        normalized = []
        for k in keys:
            k = str(k).strip().lower()
            if not k:
                continue
            normalized.append(k)
        return normalized or ["space"]

    def _get_keyboard(self):
        if self.keyboard is None:
            from pynput.keyboard import Controller
            self.keyboard = Controller()
        return self.keyboard

    @staticmethod
    def _resolve_key(name):
        if name in SPECIAL_KEY_NAMES:
            from pynput.keyboard import Key
            return getattr(Key, SPECIAL_KEY_NAMES[name])
        return name

    def _next_key(self):
        name = self.keys[self._key_idx % len(self.keys)]
        self._key_idx += 1
        return self._resolve_key(name)

    def _press_key(self):
        key = self._next_key()
        kb = self._get_keyboard()
        self._release_key_now(key)
        kb.press(key)
        if self._tap_hold_s > 0:
            self._pending_releases.append((key, time.perf_counter() + self._tap_hold_s))
        else:
            kb.release(key)

    def _press_hold(self):
        key = self._next_key()
        kb = self._get_keyboard()
        self._release_key_now(key)
        kb.press(key)
        return key

    def _release_key_now(self, key):
        if not self._pending_releases:
            return
        remaining = []
        released = False
        for k, t in self._pending_releases:
            if k == key and not released:
                self._get_keyboard().release(k)
                released = True
            else:
                remaining.append((k, t))
        self._pending_releases = remaining

    def _flush_releases(self, now: float):
        if not self._pending_releases:
            return
        remaining = []
        for k, t in self._pending_releases:
            if t <= now:
                self._get_keyboard().release(k)
            else:
                remaining.append((k, t))
        self._pending_releases = remaining

    def _release_all_pending(self):
        for k, _t in self._pending_releases:
            self._get_keyboard().release(k)
        self._pending_releases = []

    def _release_hold(self):
        if self._held_key is not None:
            self._get_keyboard().release(self._held_key)
            self._held_key = None
            self._held_release_perf = None

    def _begin_high_res_timer(self):
        self._winmm = None
        if not sys.platform.startswith("win"):
            return
        try:
            import ctypes
            winmm = ctypes.WinDLL("winmm")
            winmm.timeBeginPeriod(1)
            self._winmm = winmm
        except Exception:
            self._winmm = None

    def _end_high_res_timer(self):
        if getattr(self, "_winmm", None) is not None:
            try:
                self._winmm.timeEndPeriod(1)
            except Exception:
                pass
            self._winmm = None

    def _wait_precise(self, target_time: float):
        while self._running:
            now = time.perf_counter()
            if self._pending_releases:
                self._flush_releases(now)
            remaining = target_time - now
            if remaining <= 0:
                break
            if remaining > 0.002:
                time.sleep(0.001)

    def _play_loop(self):
        if not self._level or not self._level.tiles:
            return

        tiles = self._level.tiles

        start_i = min(max(0, self._start_index), len(tiles) - 1)
        first_tile_time_ms = tiles[start_i].time_ms
        self._start_time = time.perf_counter() - (first_tile_time_ms / 1000.0)

        i = start_i + 1

        while i < len(tiles):
            if not self._running:
                break

            tile = tiles[i]
            self._current_tile = i

            # 같은 시간의 노트 개수 계산
            same = 1
            while (
                i + same < len(tiles)
                and abs(tiles[i + same].time_ms - tile.time_ms) < 0.001
            ):
                same += 1

            # 타겟 시간까지 대기
            target_perf = (
                self._start_time
                + (tile.time_ms / 1000.0)
                + self._offset_s
            )
            self._wait_precise(target_perf)

            if not self._running:
                break

            # ↓↓↓ 기존 입력 코드(_press_key, hold 처리 등)를 여기 넣는다 ↓↓↓

            # 마지막에 반드시
            i += same

            # ================== 비트 일시정지(Pause) 처리 ==================
            pause_dur = getattr(tile, "pause_duration", 0.0)
            if pause_dur > 0.0:
                pause_sec = pause_dur * (60.0 / tile.bpm)
                print(f"[Pause] {pause_dur}비트 정지 ({pause_sec:.3f}초)")
                time.sleep(pause_sec)


            # ================== 입력 스킵 ==================
            if (getattr(tile, "auto", False) or 
                getattr(tile, "hold_covered", False) or 
                getattr(tile, "is_midspin", False)):
                continue

            # ================== 일반 타일 입력 ==================
            # ===== 같은 시간의 동타 개수 계산 =====
            same = 1
            while (
                i + same < len(tiles)
                and abs(tiles[i + same].time_ms - tile.time_ms) < 0.001
            ):
                same += 1

            # ===== 동타 입력 =====
            if self._min_press_gap_s > 0:
                min_perf = self._last_press_perf + self._min_press_gap_s
                if min_perf > time.perf_counter():
                    self._wait_precise(min_perf)

            for _ in range(same):
                self._press_key()

            self._last_press_perf = time.perf_counter()

            # 이미 처리한 동타는 건너뜀
            if same > 1:
                for _ in range(same - 1):
                    next(tiles.__iter__(), None)

            if self._progress_callback:
                elapsed_ms = (time.perf_counter() - self._start_time) * 1000
                self._progress_callback(i, len(tiles), elapsed_ms)

        self._release_hold()
        self._release_all_pending()

        self._running = False

    def start(self):
        if self._running:
            return
        if not self._level:
            return

        self._running = True
        self._current_tile = 0
        self._key_idx = 0
        self._last_press_perf = float("-inf")
        self._pending_releases = []
        self._begin_high_res_timer()
        self._thread = threading.Thread(target=self._play_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=2.0)
            self._thread = None
        self._end_high_res_timer()

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def current_tile(self) -> int:
        return self._current_tile

    @property
    def total_tiles(self) -> int:
        if self._level:
            return len(self._level.tiles)
        return 0
