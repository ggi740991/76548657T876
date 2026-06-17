import json
import re
from dataclasses import dataclass, field
from pathlib import Path


PATH_CHAR_TO_ANGLE: dict[str, float] = {
    "R": 0,
    "p": 15,
    "J": 30,
    "E": 45,
    "T": 60,
    "o": 75,
    "U": 90,
    "q": 105,
    "G": 120,
    "Q": 135,
    "H": 150,
    "W": 165,
    "L": 180,
    "x": 195,
    "N": 210,
    "Z": 225,
    "F": 240,
    "V": 255,
    "D": 270,
    "Y": 285,
    "B": 300,
    "C": 315,
    "M": 330,
    "A": 345,
    "!": 999,
}


@dataclass
class TileHit:
    index: int
    time_ms: float
    bpm: float
    angle: float
    is_midspin: bool = False
    auto: bool = False
    hold_ms: float = 0.0
    hold_covered: bool = False
    is_move_tile: bool = False  # 이동 타일 (MoveCamera/MoveTrack)
    is_pentagon: bool = False  # 5각형 타일 (탭으로 만드는 타일, 한 번만 클릭)
    pause_duration: float = 0.0

@dataclass
class LevelData:
    bpm: float = 120.0
    offset: float = 0.0
    tiles: list[TileHit] = field(default_factory=list)
    song: str = ""
    artist: str = ""
    author: str = ""


def _strip_control_chars(raw: str) -> str:
    out = []
    in_string = False
    escaped = False
    for ch in raw:
        if in_string:
            if escaped:
                escaped = False
                out.append(ch)
                continue
            if ch == "\\":
                escaped = True
                out.append(ch)
                continue
            if ch == '"':
                in_string = False
                out.append(ch)
                continue
            if ord(ch) < 0x20:
                out.append(" ")
                continue
            out.append(ch)
        else:
            if ch == '"':
                in_string = True
            out.append(ch)
    return "".join(out)


def _fix_adofai_json(raw: str) -> str:
    raw = re.sub(r',\s*([\]}])', r'\1', raw)
    raw = _strip_control_chars(raw)
    return raw


def _parse_angles(data: dict) -> list[float]:
    if "angleData" in data:
        return [float(a) for a in data["angleData"]]

    if "pathData" in data:
        angles = []
        for char in data["pathData"]:
            if char in PATH_CHAR_TO_ANGLE:
                angles.append(PATH_CHAR_TO_ANGLE[char])
        return angles

    return []


def _get_relative_angle(this_angle: float, next_angle: float, twirled: bool) -> float:
    if next_angle == 999 or this_angle == 999:
        return 0

    angle = (180 + this_angle - next_angle) % 360
    if twirled:
        angle = 360 - angle
    if angle == 0:
        angle = 360
    return angle


def _angle_to_ms(angle: float, bpm: float) -> float:
    if bpm <= 0:
        return 0
    return (1000.0 * angle) / (3.0 * bpm)


def parse_level(filepath: str) -> LevelData:
    path = Path(filepath)
    if not path.exists():
        raise FileNotFoundError(f"레벨 파일을 찾을 수 없습니다: {filepath}")

    raw = path.read_text(encoding="utf-8-sig")
    fixed = _fix_adofai_json(raw)

    try:
        data = json.loads(fixed, strict=False)
    except json.JSONDecodeError as e:
        raise ValueError(f".adofai 파일 파싱 실패: {e}")

    settings = data.get("settings", {})

    level = LevelData(
        bpm=float(settings.get("bpm", 120)),
        offset=float(settings.get("offset", 0)),
        song=settings.get("song", ""),
        artist=settings.get("artist", ""),
        author=settings.get("author", ""),
    )

    angles = _parse_angles(data)
    if not angles:
        return level

    actions = data.get("actions", [])

    speed_changes: dict[int, dict] = {}
    twirl_floors: list[int] = []
    pause_floors: dict[int, float] = {}
    autoplay_events: list[tuple[int, bool]] = []
    hold_floors: dict[int, int] = {}
    move_floors: set[int] = set()  # 이동 타일 (MoveCamera/MoveTrack)

    for action in actions:
        floor = action.get("floor", 0)
        event_type = action.get("eventType", "")

        if event_type == "SetSpeed":
            speed_changes[floor] = action
        elif event_type == "Twirl":
            twirl_floors.append(floor)
        elif event_type == "Pause":
            pause_floors[floor] = pause_floors.get(floor, 0.0) + float(action.get("duration", 0))
        elif event_type == "AutoPlayTiles":
            autoplay_events.append((floor, bool(action.get("enabled", True))))
        elif event_type == "Hold":
            dur = int(action.get("duration", 0))
            if dur > 0:
                hold_floors[floor] = hold_floors.get(floor, 0) + dur
        elif event_type == "MoveCamera":
            move_floors.add(floor)
        elif event_type == "MoveTrack":
            move_floors.add(floor)
        elif event_type == "PositionTrack":
            move_floors.add(floor)

    auto_floors: set[int] = set()
    autoplay_events.sort(key=lambda x: x[0])
    auto_on_from: int | None = None
    for floor, enabled in autoplay_events:
        if enabled and auto_on_from is None:
            auto_on_from = floor
        elif not enabled and auto_on_from is not None:
            for f in range(auto_on_from, floor):
                auto_floors.add(f)
            auto_on_from = None
    if auto_on_from is not None:
        for f in range(auto_on_from, len(angles) + 1):
            auto_floors.add(f)

    padded = list(angles)
    if padded:
        last = padded[-1]
        if last != 999:
            padded.append(last)
        else:
            padded.append((padded[-2] + 180) % 360 if len(padded) >= 2 else 0)

    abs_angles = list(padded)
    for twirl in sorted(twirl_floors, reverse=True):
        if twirl < 1 or twirl >= len(abs_angles):
            continue
        axis = abs_angles[twirl - 1]
        for k in range(twirl, len(abs_angles)):
            if abs_angles[k] != 999:
                abs_angles[k] = (2 * axis - abs_angles[k]) % 360

    midspins = [idx for idx, a in enumerate(abs_angles) if a == 999]
    for mid in sorted(midspins, reverse=True):
        for k in range(mid + 1, len(abs_angles)):
            if abs_angles[k] != 999:
                abs_angles[k] = (abs_angles[k] + 180) % 360

    def _rel_at(idx: int) -> float:
        if abs_angles[idx] == 999:
            return 0.0
        if idx == 0:
            prev = 0.0
        elif abs_angles[idx - 1] == 999:
            prev = abs_angles[idx - 2] if idx >= 2 else 0.0
        else:
            prev = abs_angles[idx - 1]
        return _get_relative_angle(prev, abs_angles[idx], False)

    current_bpm = level.bpm
    current_time_ms = level.offset

    level.tiles.append(TileHit(
        index=0,
        time_ms=current_time_ms,
        bpm=current_bpm,
        angle=0,
        is_midspin=(padded[0] == 999) if padded else False,
        auto=(0 in auto_floors),
        is_move_tile=(0 in move_floors),
    ))

    if 0 in pause_floors:
        current_time_ms += pause_floors[0] * (60000.0 / current_bpm) if current_bpm > 0 else 0

    for idx in range(1, len(abs_angles)):
        if idx in speed_changes:
            speed_event = speed_changes[idx]
            speed_type = speed_event.get("speedType", "Bpm")
            if speed_type == "Bpm":
                current_bpm = float(speed_event.get("beatsPerMinute", current_bpm))
            elif speed_type == "Multiplier":
                multiplier = float(speed_event.get("bpmMultiplier", 1.0))
                current_bpm *= multiplier

        is_midspin = (padded[idx] == 999)
        rel_angle = _rel_at(idx)

        interval_ms = _angle_to_ms(rel_angle, current_bpm)
        current_time_ms += interval_ms

        level.tiles.append(TileHit(
            index=idx,
            time_ms=current_time_ms,
            bpm=current_bpm,
            angle=rel_angle,
            is_midspin=is_midspin,
            auto=(idx in auto_floors),
            is_move_tile=(idx in move_floors),
            pause_duration=pause_floors.get(idx, 0.0),
        ))

        if idx in pause_floors and current_bpm > 0:
            current_time_ms += pause_floors[idx] * (60000.0 / current_bpm)

    last_idx = len(level.tiles) - 1
    for floor, dur in hold_floors.items():
        if floor < 0 or floor > last_idx:
            continue
        end = min(floor + dur, last_idx)
        level.tiles[floor].hold_ms = level.tiles[end].time_ms - level.tiles[floor].time_ms
        for c in range(floor + 1, end + 1):
            level.tiles[c].hold_covered = True

    # 5각형 타일 식별 (미드스핀 앞 타일 = 탭으로 만드는 타일)
    for i in range(1, len(level.tiles)):
        if level.tiles[i].is_midspin:
            level.tiles[i - 1].is_pentagon = True

    return level


def print_level_info(level: LevelData):
    print(f"  곡: {level.song}")
    print(f"  아티스트: {level.artist}")
    print(f"  제작자: {level.author}")
    print(f"  BPM: {level.bpm}")
    print(f"  오프셋: {level.offset}ms")
    print(f"  총 타일 수: {len(level.tiles)}")

    if level.tiles:
        total_time = level.tiles[-1].time_ms
        minutes = int(total_time // 60000)
        seconds = (total_time % 60000) / 1000
        print(f"  총 길이: {minutes}분 {seconds:.1f}초")

        auto_count = sum(1 for t in level.tiles if getattr(t, "auto", False))
        if auto_count:
            print(f"  자동 재생 타일(매크로 입력 제외): {auto_count}개")

        hold_count = sum(1 for t in level.tiles if getattr(t, "hold_ms", 0.0) > 0)
        if hold_count:
            print(f"  롱노트(Hold) 타일: {hold_count}개")


def _tile_marker(tile: TileHit) -> str:
    marks = []
    if tile.is_midspin:
        marks.append("미드스핀")
    if getattr(tile, "auto", False):
        marks.append("자동")
    if getattr(tile, "hold_ms", 0.0) > 0:
        marks.append(f"홀드 {tile.hold_ms:.0f}ms")
    elif getattr(tile, "hold_covered", False):
        marks.append("홀드유지")
    return (" [" + ", ".join(marks) + "]") if marks else ""


def print_timing_table(level: LevelData, start: int = 0, limit: int | None = None):
    tiles = level.tiles
    if not tiles:
        print("  (타일 없음)")
        return

    start = max(0, start)
    end = len(tiles) if limit is None else min(len(tiles), start + limit)

    print(f"  타이밍 표 (타일 {start} ~ {end - 1} / 총 {len(tiles)}개):")
    prev_ms = tiles[start].time_ms if start < len(tiles) else 0.0
    for tile in tiles[start:end]:
        delta = tile.time_ms - prev_ms
        prev_ms = tile.time_ms
        ms_str = f"{tile.time_ms:>10.1f}ms"
        delta_str = f"+{delta:>7.1f}ms"
        angle_str = f"{tile.angle:>6.1f}°"
        bpm_str = f"BPM={tile.bpm:.1f}"
        print(f"    타일 {tile.index:>5}: {ms_str} {delta_str}  {angle_str}  {bpm_str}{_tile_marker(tile)}")
