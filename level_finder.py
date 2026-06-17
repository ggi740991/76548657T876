import os
import re
import sys
from pathlib import Path
from dataclasses import dataclass


ADOFAI_APP_ID = "977950"

ADOFAI_REG_PATH = r"Software\7th Beat Games\A Dance of Fire and Ice"
LAST_LEVEL_KEY_PREFIX = "lastOpenedLevel"
LAST_FOLDER_KEY_PREFIX = "lastUsedFolder"

ADOFAI_PATH_PATTERN = re.compile(r'([A-Za-z]:[\\/].*?\.adofai|/.*?\.adofai)', re.IGNORECASE)


@dataclass
class FoundLevel:
    path: Path
    mtime: float
    source: str


_META_SONG = re.compile(r'"song"\s*:\s*"((?:[^"\\]|\\.)*)"')
_META_ARTIST = re.compile(r'"artist"\s*:\s*"((?:[^"\\]|\\.)*)"')
_META_AUTHOR = re.compile(r'"author"\s*:\s*"((?:[^"\\]|\\.)*)"')
_META_SONGFILE = re.compile(r'"songFilename"\s*:\s*"((?:[^"\\]|\\.)*)"')
_META_BPM = re.compile(r'"bpm"\s*:\s*([0-9.]+)')

_GENERIC_FILENAMES = {"main.adofai", "level.adofai", "song.adofai"}


def read_level_meta(path: Path, max_bytes: int = 1_048_576) -> dict:
    meta = {"song": "", "artist": "", "bpm": None}
    try:
        with open(path, "r", encoding="utf-8-sig", errors="ignore") as fh:
            head = fh.read(max_bytes)
    except OSError:
        return meta

    m = _META_SONG.search(head)
    if m:
        meta["song"] = m.group(1).strip()
    if not meta["song"]:
        m = _META_SONGFILE.search(head)
        if m:
            name = m.group(1).strip()
            name = re.sub(r"\.(mp3|ogg|wav|flac|m4a)$", "", name, flags=re.IGNORECASE)
            meta["song"] = name.strip()
    m = _META_ARTIST.search(head)
    if m:
        meta["artist"] = m.group(1).strip()
    if not meta["artist"]:
        m = _META_AUTHOR.search(head)
        if m:
            meta["artist"] = m.group(1).strip()
    m = _META_BPM.search(head)
    if m:
        try:
            meta["bpm"] = float(m.group(1))
        except ValueError:
            pass
    return meta


def level_display_name(level: "FoundLevel", meta: dict | None = None) -> str:
    if meta is None:
        meta = read_level_meta(level.path)
    song = (meta.get("song") or "").strip()
    if song:
        # 특수문자 제거
        song = re.sub(r'[^\w\s\-\(\)\[\]]', '', song)
        return song
    if level.path.name.lower() in _GENERIC_FILENAMES:
        parent = level.path.parent.name
        if parent:
            # 특수문자 제거
            parent = re.sub(r'[^\w\s\-\(\)\[\]]', '', parent)
            return parent
    # 특수문자 제거
    stem = re.sub(r'[^\w\s\-\(\)\[\]]', '', level.path.stem)
    return stem


def find_level_from_registry() -> Path | None:
    if not sys.platform.startswith("win"):
        return None

    try:
        import winreg
    except ImportError:
        return None

    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, ADOFAI_REG_PATH)
    except OSError:
        return None

    try:
        value = _read_pref_string(key, LAST_LEVEL_KEY_PREFIX)
    finally:
        winreg.CloseKey(key)

    if not value:
        return None

    candidate = Path(value)
    if candidate.exists() and candidate.suffix.lower() == ".adofai":
        return candidate
    return None


def find_level_from_registry_folder() -> Path | None:
    if not sys.platform.startswith("win"):
        return None

    try:
        import winreg
    except ImportError:
        return None

    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, ADOFAI_REG_PATH)
    except OSError:
        return None

    try:
        folder = _read_pref_string(key, LAST_FOLDER_KEY_PREFIX)
    finally:
        winreg.CloseKey(key)

    if not folder:
        return None

    folder_path = Path(folder)
    if not folder_path.is_dir():
        return None

    levels = find_levels_in_dirs([folder_path], limit=1)
    return levels[0].path if levels else None


def _decode_pref_bytes(data) -> str:
    if isinstance(data, (bytes, bytearray)):
        return bytes(data).split(b"\x00", 1)[0].decode("utf-8", errors="ignore").strip()
    return str(data).strip()


def _read_pref_string(key, name_prefix: str) -> str | None:
    import winreg

    i = 0
    while True:
        try:
            name, data, _vtype = winreg.EnumValue(key, i)
        except OSError:
            break
        i += 1
        if not name.startswith(name_prefix):
            continue
        return _decode_pref_bytes(data)
    return None


def _read_pref_int(key, name_prefix: str) -> int | None:
    import winreg

    i = 0
    while True:
        try:
            name, data, _vtype = winreg.EnumValue(key, i)
        except OSError:
            break
        i += 1
        if not name.startswith(name_prefix):
            continue
        try:
            return int(data)
        except (TypeError, ValueError):
            return None
    return None


def get_game_framerate() -> int | None:
    if not sys.platform.startswith("win"):
        return None

    try:
        import winreg
    except ImportError:
        return None

    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, ADOFAI_REG_PATH)
    except OSError:
        return None

    try:
        target = _read_pref_int(key, "targetFramerate")
        if target and 20 <= target <= 1000:
            return target
        num = _read_pref_int(key, "Screenmanager Native RefreshRate Numerator")
        den = _read_pref_int(key, "Screenmanager Native RefreshRate Denominator")
        if num and den:
            rate = round(num / den)
            if 20 <= rate <= 1000:
                return rate
    finally:
        winreg.CloseKey(key)

    return None


def get_player_log_paths() -> list[Path]:
    home = Path.home()
    candidates = []

    if sys.platform.startswith("win"):
        localappdata_low = home / "AppData" / "LocalLow" / "7th Beat Games" / "A Dance of Fire and Ice"
        candidates.append(localappdata_low / "Player.log")
        candidates.append(localappdata_low / "output_log.txt")
    elif sys.platform == "darwin":
        candidates.append(home / "Library" / "Logs" / "7th Beat Games" / "A Dance of Fire and Ice" / "Player.log")
        candidates.append(home / "Library" / "Logs" / "Unity" / "Player.log")
    else:
        candidates.append(home / ".config" / "unity3d" / "7th Beat Games" / "A Dance of Fire and Ice" / "Player.log")

    return [c for c in candidates if c.exists()]


def find_level_from_log() -> Path | None:
    log_paths = get_player_log_paths()

    for log_path in log_paths:
        try:
            content = log_path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue

        matches = ADOFAI_PATH_PATTERN.findall(content)
        for match in reversed(matches):
            candidate = Path(match.strip().strip('"').strip("'"))
            if candidate.exists() and candidate.suffix.lower() == ".adofai":
                return candidate

    return None


def get_default_level_dirs() -> list[Path]:
    home = Path.home()
    dirs: list[Path] = []

    if sys.platform.startswith("win"):
        program_files_x86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
        dirs.append(program_files_x86 / "Steam" / "steamapps" / "workshop" / "content" / ADOFAI_APP_ID)
        dirs.append(program_files_x86 / "Steam" / "steamapps" / "common" / "A Dance of Fire and Ice")
        dirs.append(home / "A Dance of Fire and Ice" / "CustomSongs")
        dirs.append(home / "A Dance of Fire and Ice" / "CustomLevels")
        dirs.append(home / "Documents" / "A Dance of Fire and Ice")
        dirs.append(home / "Downloads")
    else:
        dirs.append(home / ".steam" / "steam" / "steamapps" / "workshop" / "content" / ADOFAI_APP_ID)
        dirs.append(home / ".local" / "share" / "Steam" / "steamapps" / "workshop" / "content" / ADOFAI_APP_ID)
        dirs.append(home / "A Dance of Fire and Ice" / "CustomSongs")
        dirs.append(home / "Downloads")

    return [d for d in dirs if d.exists()]


def find_levels_in_dirs(dirs: list[Path], limit: int | None = None) -> list[FoundLevel]:
    found: list[FoundLevel] = []
    seen: set[Path] = set()

    for directory in dirs:
        try:
            for path in directory.rglob("*.adofai"):
                resolved = path.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                try:
                    mtime = path.stat().st_mtime
                except OSError:
                    continue
                found.append(FoundLevel(path=path, mtime=mtime, source="directory"))
        except (OSError, PermissionError):
            continue

    # 파일명/곡명 기준으로 정렬 (순서대로)
    found.sort(key=lambda f: level_display_name(f).lower())
    if limit is not None:
        return found[:limit]
    return found


def find_current_level(extra_dirs: list[str] | None = None) -> Path | None:
    from_reg = find_level_from_registry()
    if from_reg:
        return from_reg

    from_reg_folder = find_level_from_registry_folder()
    if from_reg_folder:
        return from_reg_folder

    from_log = find_level_from_log()
    if from_log:
        return from_log

    dirs = get_default_level_dirs()
    if extra_dirs:
        dirs.extend(Path(d) for d in extra_dirs if Path(d).exists())

    levels = find_levels_in_dirs(dirs)
    if levels:
        return levels[0].path

    return None


def gather_candidate_levels(extra_dirs: list[str] | None = None) -> list[FoundLevel]:
    dirs = get_default_level_dirs()
    if extra_dirs:
        dirs.extend(Path(d) for d in extra_dirs if Path(d).exists())

    levels = find_levels_in_dirs(dirs)

    def _prepend(path: Path | None, source: str):
        nonlocal levels
        if not path or not path.exists():
            return
        levels = [lv for lv in levels if lv.path.resolve() != path.resolve()]
        try:
            mtime = path.stat().st_mtime
        except OSError:
            mtime = 0
        levels.insert(0, FoundLevel(path=path, mtime=mtime, source=source))

    _prepend(find_level_from_log(), "log (현재 로드됨)")
    _prepend(find_level_from_registry_folder(), "registry folder (최근 폴더)")
    _prepend(find_level_from_registry(), "registry (마지막으로 연 맵)")
    return levels


def _format_level_line(idx: int, level: FoundLevel) -> list[str]:
    marker = " *" if level.source.startswith(("registry", "log")) else "  "
    meta = read_level_meta(level.path)
    title = level_display_name(level, meta)
    artist = meta.get("artist", "")
    if artist:
        line = f"  {marker}[{idx:>2}] {title} by {artist}"
    else:
        line = f"  {marker}[{idx:>2}] {title}"
    return [line]


def list_levels(extra_dirs: list[str] | None = None) -> list[FoundLevel]:
    levels = gather_candidate_levels(extra_dirs)
    if not levels:
        print("[!] .adofai 파일을 찾을 수 없습니다.")
        print("    --dir 옵션으로 레벨 폴더를 직접 지정해보세요.")
        return []

    print("\n  탐색된 레벨 목록:")
    print("  " + "-" * 60)
    for i, level in enumerate(levels):
        for line in _format_level_line(i + 1, level):
            print(line)
    print("  " + "-" * 60)
    print("  * = 현재 게임에서 로드된 것으로 추정되는 레벨")
    return levels


def save_levels_to_txt(extra_dirs: list[str] | None = None, output_file: str = "map_list.txt") -> list[FoundLevel]:
    levels = gather_candidate_levels(extra_dirs)
    if not levels:
        print("[!] .adofai 파일을 찾을 수 없습니다.")
        print("    --dir 옵션으로 레벨 폴더를 직접 지정해보세요.")
        return []

    try:
        with open(output_file, "w", encoding="utf-8") as f:
            f.write("탐색된 레벨 목록:\n")
            f.write("=" * 60 + "\n\n")
            for i, level in enumerate(levels):
                meta = read_level_meta(level.path)
                title = level_display_name(level, meta)
                artist = meta.get("artist", "")
                if artist:
                    f.write(f"[{i + 1}] {title} by {artist}\n")
                    f.write(f"    경로: {level.path}\n")
                else:
                    f.write(f"[{i + 1}] {title}\n")
                    f.write(f"    경로: {level.path}\n")
                f.write("\n")
            f.write("=" * 60 + "\n")
            f.write(f"총 {len(levels)}개의 레벨\n")
        print(f"[*] 맵 목록을 '{output_file}'에 저장했습니다.")
    except Exception as e:
        print(f"[!] 파일 저장 실패: {e}")
        return []

    return levels


def save_selected_level_to_txt(level_path: Path, output_file: str = "selected_map.txt") -> bool:
    """선택한 맵 정보를 txt 파일로 저장 (매크로 플레이 방식 포함)"""
    try:
        from src.level_parser import parse_level

        meta = read_level_meta(level_path)
        title = level_display_name(level_path, meta)
        artist = meta.get("artist", "")
        author = meta.get("author", "")
        bpm = meta.get("bpm", "120")
        offset = meta.get("offset", "0")

        # 레벨 파싱 (타일 타이밍 정보 포함)
        level = parse_level(str(level_path))

        with open(output_file, "w", encoding="utf-8") as f:
            f.write("선택한 맵 정보:\n")
            f.write("=" * 60 + "\n\n")
            f.write(f"곡명: {title}\n")
            if artist:
                f.write(f"아티스트: {artist}\n")
            if author:
                f.write(f"제작자: {author}\n")
            f.write(f"BPM: {bpm}\n")
            f.write(f"오프셋: {offset}ms\n")
            f.write(f"경로: {level_path}\n")
            f.write(f"총 타일 수: {len(level.tiles)}\n")
            if level.tiles:
                total_time = level.tiles[-1].time_ms
                minutes = int(total_time // 60000)
                seconds = (total_time % 60000) / 1000
                f.write(f"총 길이: {minutes}분 {seconds:.1f}초\n")
            f.write("\n")
            f.write("=" * 60 + "\n\n")
            f.write("타일 타이밍 (매크로 플레이 방식):\n")
            f.write("-" * 60 + "\n")
            for tile in level.tiles:
                ms_str = f"{tile.time_ms:>10.1f}ms"
                angle_str = f"{tile.angle:>6.1f}°"
                bpm_str = f"BPM={tile.bpm:.1f}"
                marks = []
                if tile.is_midspin:
                    marks.append("미드스핀")
                if getattr(tile, "auto", False):
                    marks.append("자동")
                if getattr(tile, "hold_ms", 0.0) > 0:
                    marks.append(f"홀드 {tile.hold_ms:.0f}ms")
                if getattr(tile, "is_move_tile", False):
                    marks.append("이동")
                if getattr(tile, "is_pentagon", False):
                    marks.append("5각형")
                mark_str = (" [" + ", ".join(marks) + "]") if marks else ""
                f.write(f"타일 {tile.index:>5}: {ms_str} {angle_str} {bpm_str}{mark_str}\n")
            f.write("-" * 60 + "\n")
        print(f"[*] 선택한 맵 정보를 '{output_file}'에 저장했습니다.")
        return True
    except Exception as e:
        print(f"[!] 파일 저장 실패: {e}")
        return False


def load_level_from_txt(input_file: str = "map_list.txt") -> Path | None:
    """txt 파일에서 맵을 선택하여 경로 반환"""
    try:
        with open(input_file, "r", encoding="utf-8") as f:
            lines = f.readlines()
    except FileNotFoundError:
        print(f"[!] '{input_file}' 파일을 찾을 수 없습니다.")
        return None
    except Exception as e:
        print(f"[!] 파일 읽기 실패: {e}")
        return None

    # 맵 경로 추출
    map_paths = []
    for line in lines:
        if line.strip().startswith("경로:"):
            path = line.split("경로:", 1)[1].strip()
            if path and Path(path).exists():
                map_paths.append(Path(path))

    if not map_paths:
        print("[!] txt 파일에서 유효한 맵 경로를 찾을 수 없습니다.")
        return None

    # 맵 목록 출력
    print("\n  txt 파일에서 읽은 맵 목록:")
    print("  " + "-" * 60)
    for i, path in enumerate(map_paths):
        meta = read_level_meta(path)
        title = level_display_name(path, meta)
        artist = meta.get("artist", "")
        if artist:
            print(f"  [{i + 1}] {title} by {artist}")
        else:
            print(f"  [{i + 1}] {title}")
    print("  " + "-" * 60)

    # 맵 선택
    while True:
        try:
            choice = input("  선택할 번호 (백스페이스 = 취소): ").strip()
            if not choice:
                return None

            idx = int(choice) - 1
            if 0 <= idx < len(map_paths):
                return map_paths[idx]
            else:
                print("[!] 잘못된 번호입니다.")
        except (ValueError, EOFError, KeyboardInterrupt):
            return None


def select_level_interactive(extra_dirs: list[str] | None = None) -> Path | None:
    levels = list_levels(extra_dirs)
    if not levels:
        return None

    # 백스페이스 키 감지를 위한 함수
    def get_input_with_backspace():
        if sys.platform.startswith("win"):
            try:
                import msvcrt
                result = []
                while True:
                    ch = msvcrt.getch()
                    # 백스페이스 키 (ASCII 8)
                    if ch == b'\x08':
                        if result:
                            result.pop()
                            print("\b \b", end="", flush=True)
                        else:
                            # 입력이 없는 상태에서 백스페이스를 누르면 뒤로가기
                            print()
                            return 'BACKSPACE'
                    # 엔터 키 (ASCII 13)
                    elif ch == b'\r':
                        print()
                        return ''.join(result)
                    # 일반 문자
                    elif len(ch) == 1:
                        char = ch.decode('ascii', errors='ignore')
                        if char.isprintable():
                            result.append(char)
                            print(char, end="", flush=True)
            except (ImportError, Exception):
                # msvcrt 사용 불가능하면 일반 input 사용
                return input("  선택할 번호 (Enter = 1번, 'b' = 뒤로가기/메뉴, 'q' = 종료): ").strip()
        else:
            # Windows가 아니면 일반 input 사용
            return input("  선택할 번호 (Enter = 1번, 'b' = 뒤로가기/메뉴, 'q' = 종료): ").strip()

    while True:
        try:
            print("\n  선택할 번호 (백스페이스 = 뒤로가기/메뉴, 'b' = 뒤로가기/메뉴, 'q' = 종료): ", end="", flush=True)
            choice = get_input_with_backspace()
            if choice is None:
                choice = ""
        except (EOFError, KeyboardInterrupt):
            return None

        if choice == 'BACKSPACE' or choice.lower() == 'b':
            print("[*] 메뉴로 돌아갑니다.")
            return None
        elif choice.lower() == 'q':
            print("[*] 종료 선택됨.")
            sys.exit(0)
        elif not choice:
            return levels[0].path

        try:
            idx = int(choice) - 1
            if 0 <= idx < len(levels):
                return levels[idx].path
        except ValueError:
            pass

        print("[!] 잘못된 선택입니다. 다시 시도하세요.")
