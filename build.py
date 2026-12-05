"""
ITGeeker Gold Widget - 打包构建脚本
功能:
  1. 打包前自动检测已有 exe，读取其版本并重命名为 `原文件名_v版本号.exe` 保留
  2. 默认使用内置最新参数调用 PyInstaller 打包（避免本地未跟踪的旧 .spec 路径过期）
"""

import argparse
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile

from config import APP_VERSION

PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_EXE_NAME = "ITGeekerGoldWidget.exe"
VERSION_MARKER_FILE = ".last_build_version"


def normalize_version(version_str: str) -> str:
    """规范化版本号字符串，去除前导 v/V 与空白。"""
    cleaned = (version_str or "").strip()
    cleaned = re.sub(r"^[vV]+", "", cleaned)
    return cleaned


def _read_pe_version_win32(exe_path: Path) -> str | None:
    """在 Windows 下通过 version.dll 读取 PE 文件内嵌版本号。"""
    if sys.platform != "win32":
        return None
    try:
        version_dll = ctypes.windll.version
        version_dll.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        version_dll.GetFileVersionInfoSizeW.restype = wintypes.DWORD
        version_dll.GetFileVersionInfoW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID
        ]
        version_dll.GetFileVersionInfoW.restype = wintypes.BOOL
        version_dll.VerQueryValueW.argtypes = [
            wintypes.LPCVOID, wintypes.LPCWSTR,
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT),
        ]
        version_dll.VerQueryValueW.restype = wintypes.BOOL

        dummy = wintypes.DWORD(0)
        size = version_dll.GetFileVersionInfoSizeW(str(exe_path), ctypes.byref(dummy))
        if not size:
            return None

        buf = ctypes.create_string_buffer(size)
        if not version_dll.GetFileVersionInfoW(str(exe_path), 0, size, buf):
            return None

        # 优先读取 StringFileInfo 中的 ProductVersion / FileVersion（可保留如 0.8.3 原格式）
        ptr = ctypes.c_void_p()
        length = wintypes.UINT(0)
        for key in (
            r"\StringFileInfo\040904B0\ProductVersion",
            r"\StringFileInfo\040904B0\FileVersion",
            r"\StringFileInfo\080404B0\ProductVersion",
            r"\StringFileInfo\080404B0\FileVersion",
        ):
            if version_dll.VerQueryValueW(buf, key, ctypes.byref(ptr), ctypes.byref(length)) and length.value > 0:
                val = ctypes.wstring_at(ptr.value, length.value).rstrip("\x00").strip()
                if val:
                    return normalize_version(val)

        # 回退到 VS_FIXEDFILEINFO
        if version_dll.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)) and length.value >= 16:
            ms, ls = struct.unpack_from("<II", (ctypes.c_char * 16).from_address(ptr.value), 8)
            major, minor = (ms >> 16) & 0xFFFF, ms & 0xFFFF
            patch, build = (ls >> 16) & 0xFFFF, ls & 0xFFFF
            return f"{major}.{minor}.{patch}.{build}"
    except Exception:
        return None
    return None


def _read_pe_version_bytes(exe_path: Path) -> str | None:
    """跨平台纯 Python 解析 PE 资源中的 ProductVersion / VS_FIXEDFILEINFO。"""
    try:
        data = exe_path.read_bytes()
    except OSError:
        return None

    # 1) 查找 StringTable 中 UTF-16LE 的 ProductVersion / FileVersion
    for field in ("ProductVersion", "FileVersion"):
        key_bytes = field.encode("utf-16-le") + b"\x00\x00"
        idx = data.find(key_bytes)
        if idx != -1:
            # 值按 4 字节对齐紧随键名之后
            val_start = (idx + len(key_bytes) + 3) & ~3
            val_chunk = data[val_start:val_start + 64]
            end_pos = -1
            for off in range(0, len(val_chunk) - 1, 2):
                if val_chunk[off:off + 2] == b"\x00\x00":
                    end_pos = off
                    break
            if end_pos > 0:
                try:
                    val = val_chunk[:end_pos].decode("utf-16-le", errors="ignore").strip()
                    if re.match(r"^[vV]?\d+(\.\d+)*$", val):
                        return normalize_version(val)
                except Exception:
                    pass

    # 2) 回退查找 VS_FIXEDFILEINFO 魔数 0xFEEF04BD
    sig = b"\xbd\x04\xef\xfe"
    sig_idx = data.find(sig)
    if sig_idx != -1 and sig_idx + 16 <= len(data):
        _, _, ms, ls = struct.unpack_from("<IIII", data, sig_idx)
        major, minor = (ms >> 16) & 0xFFFF, ms & 0xFFFF
        patch, build = (ls >> 16) & 0xFFFF, ls & 0xFFFF
        return f"{major}.{minor}.{patch}.{build}"

    return None


def read_exe_version(exe_path: Path, fallback_version: str | None = None) -> str:
    """
    读取已有 exe 的版本号：
    Win32 API -> 二进制 PE 解析 -> build/.last_build_version -> 同目录 .last_build_version -> fallback_version / APP_VERSION。
    """
    ver = _read_pe_version_win32(exe_path) or _read_pe_version_bytes(exe_path)
    if ver:
        return ver

    for marker in (PROJECT_ROOT / "build" / VERSION_MARKER_FILE, exe_path.parent / VERSION_MARKER_FILE):
        if marker.exists():
            try:
                text = normalize_version(marker.read_text(encoding="utf-8"))
                if text:
                    return text
            except OSError:
                pass

    return normalize_version(fallback_version or APP_VERSION) or "0.0.0"


def build_versioned_exe_path(exe_path: Path, version: str) -> Path:
    """生成带版本号的目标文件名（例如 ITGeekerGoldWidget_v0.8.3.exe），重名时自动追加序号防覆盖。"""
    ver = normalize_version(version) or "0.0.0"
    candidate = exe_path.with_name(f"{exe_path.stem}_v{ver}{exe_path.suffix}")
    if not candidate.exists():
        return candidate

    idx = 1
    while True:
        numbered = exe_path.with_name(f"{exe_path.stem}_v{ver}_{idx}{exe_path.suffix}")
        if not numbered.exists():
            return numbered
        idx += 1


def archive_previous_exe(exe_path: Path, fallback_version: str | None = None) -> Path | None:
    """
    若目标路径存在上一版本的 exe，则读取其版本号并重命名为 `原文件名_v版本号.exe`。
    返回重命名后的路径；若原文件不存在则返回 None。
    """
    if not exe_path.exists() or not exe_path.is_file():
        return None

    version = read_exe_version(exe_path, fallback_version=fallback_version)
    archived = build_versioned_exe_path(exe_path, version)
    exe_path.rename(archived)
    print(f"[archive] 已保留前一版本: {exe_path.name} -> {archived.name}")
    return archived


def _write_version_info_file(target_path: Path) -> None:
    """生成可供 PyInstaller --version-file 使用的文本版本信息文件。"""
    ver_str = normalize_version(APP_VERSION)
    parts = [int(p) for p in ver_str.split(".") if p.isdigit()]
    while len(parts) < 4:
        parts.append(0)
    ver_tuple = tuple(parts[:4])

    content = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={ver_tuple},
    prodvers={ver_tuple},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
        StringTable(
          u'040904B0',
          [
            StringStruct(u'CompanyName', u'技术奇客ITGeeker.net'),
            StringStruct(u'FileDescription', u'ITGeeker Gold Widget - Gold Price Desktop Widget'),
            StringStruct(u'FileVersion', u'{ver_str}'),
            StringStruct(u'InternalName', u'ITGeekerGoldWidget'),
            StringStruct(u'OriginalFilename', u'{DEFAULT_EXE_NAME}'),
            StringStruct(u'ProductName', u'ITGeeker Gold Widget'),
            StringStruct(u'ProductVersion', u'{ver_str}'),
            StringStruct(u'LegalCopyright', u'Copyright (C) 2024-2026 ITGeeker.net'),
            StringStruct(u'Comments', u'https://www.itgeeker.net')
          ]
        )
      ]
    ),
    VarFileInfo([VarStruct(u'Translation', [1033, 1200])])
  ]
)
"""
    target_path.write_text(content, encoding="utf-8")


def _find_spec_file() -> Path | None:
    spec = PROJECT_ROOT / "itgeeker_gold_widget.spec"
    return spec if spec.exists() else None


def _is_spec_compatible(spec_path: Path) -> bool:
    """检查本地 .spec 是否已同步 static/img 与新增模块。"""
    try:
        text = spec_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    has_static = "static" in text
    has_new_modules = "display_manager" in text and "ui_style" in text
    return has_static and has_new_modules


def build_executable(
    dist_dir: Path,
    onefile: bool = True,
    clean: bool = True,
    use_spec: bool = False,
) -> int:
    """执行打包流程：保留并重命名旧版 exe -> 调用 PyInstaller -> 记录本次版本号。"""
    dist_dir = dist_dir.resolve()
    dist_dir.mkdir(parents=True, exist_ok=True)

    # 先检查并归档输出目录中的前一版本 exe
    exe_name = DEFAULT_EXE_NAME
    archived_paths: list[Path] = []
    candidate_dirs = [dist_dir]
    if not onefile:
        subdir = dist_dir / Path(exe_name).stem
        if subdir.exists():
            candidate_dirs.append(subdir)

    for folder in candidate_dirs:
        old_exe = folder / exe_name
        archived = archive_previous_exe(old_exe)
        if archived is not None:
            archived_paths.append(archived)

    # 若输出目录为子目录（PyInstaller --noconfirm 会清空该子目录），打包期间先暂存历史 exe
    stash_dir: Path | None = None
    stashed_files: list[tuple[Path, Path]] = []
    target_subdir = dist_dir / Path(exe_name).stem
    if not onefile and target_subdir.exists():
        existing_archived = list(target_subdir.glob(f"{Path(exe_name).stem}_v*{Path(exe_name).suffix}"))
        if existing_archived:
            stash_dir = Path(tempfile.mkdtemp(prefix="itgeeker_exe_archive_"))
            for item in existing_archived:
                tmp_copy = stash_dir / item.name
                shutil.move(str(item), str(tmp_copy))
                stashed_files.append((tmp_copy, item))

    spec_file = _find_spec_file() if use_spec else None
    if spec_file is not None and not _is_spec_compatible(spec_file):
        print(
            f"[warn] 检测到本地 {spec_file.name} 仍使用旧路径或缺少新模块，已忽略并改用内置打包配置。"
        )
        spec_file = None
    temp_ver_file: Path | None = None

    try:
        if spec_file is not None:
            cmd = [
                sys.executable, "-m", "PyInstaller",
                str(spec_file),
                "--distpath", str(dist_dir),
                "--noconfirm",
            ]
            if clean:
                cmd.append("--clean")
        else:
            fd, tmp_name = tempfile.mkstemp(prefix="ver_", suffix=".txt")
            os.close(fd)
            temp_ver_file = Path(tmp_name)
            _write_version_info_file(temp_ver_file)

            sep = ";" if sys.platform == "win32" else ":"
            cmd = [
                sys.executable, "-m", "PyInstaller",
                str(PROJECT_ROOT / "main.py"),
                "--name", Path(exe_name).stem,
                "--noconsole",
                "--noconfirm",
                "--distpath", str(dist_dir),
                "--icon", str(PROJECT_ROOT / "static" / "img" / "gold_widget.ico"),
                "--version-file", str(temp_ver_file),
                "--add-data", f"{PROJECT_ROOT / 'static' / 'img' / 'gold_widget.ico'}{sep}static/img",
                "--add-data", f"{PROJECT_ROOT / 'static' / 'img' / 'gold_widget_310x310_Logo.png'}{sep}static/img",
            ]
            for mod in (
                "config",
                "display_manager",
                "gold_api",
                "main_window",
                "settings_dialog",
                "tray",
                "ui_style",
            ):
                cmd.extend(["--hidden-import", mod])
            cmd.append("--onefile" if onefile else "--onedir")
            if clean:
                cmd.append("--clean")

        print(f"[build] 执行命令: {' '.join(cmd)}")
        proc = subprocess.run(cmd, cwd=str(PROJECT_ROOT))
        if proc.returncode != 0:
            return proc.returncode

        # 写入版本标记到 build/ 目录（保持 dist/ 目录干净只放 exe）
        if (dist_dir / exe_name).exists() or (target_subdir / exe_name).exists():
            marker_dir = PROJECT_ROOT / "build"
            marker_dir.mkdir(parents=True, exist_ok=True)
            (marker_dir / VERSION_MARKER_FILE).write_text(normalize_version(APP_VERSION), encoding="utf-8")

        return 0
    finally:
        # 还原暂存的历史版本 exe
        for tmp_copy, orig_dest in stashed_files:
            orig_dest.parent.mkdir(parents=True, exist_ok=True)
            if tmp_copy.exists():
                shutil.move(str(tmp_copy), str(orig_dest))
        if stash_dir and stash_dir.exists():
            shutil.rmtree(stash_dir, ignore_errors=True)
        if temp_ver_file and temp_ver_file.exists():
            temp_ver_file.unlink(missing_ok=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ITGeeker Gold Widget 打包脚本（自动保留并重命名上一版本 exe）")
    parser.add_argument(
        "--distpath",
        type=Path,
        default=PROJECT_ROOT / "dist",
        help="输出目录（默认: 项目根目录/dist）",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--onefile",
        action="store_true",
        help="单文件模式 (--onefile，默认行为，直接输出到 dist/ITGeekerGoldWidget.exe)",
    )
    mode_group.add_argument(
        "--onedir",
        action="store_true",
        help="目录模式 (--onedir，输出到 dist/ITGeekerGoldWidget/)",
    )
    parser.add_argument(
        "--spec",
        action="store_true",
        help="尝试使用项目根目录下的 itgeeker_gold_widget.spec 执行打包",
    )
    parser.add_argument(
        "--no-clean",
        action="store_true",
        help="不向 PyInstaller 传入 --clean",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = parse_args()
    sys.exit(
        build_executable(
            dist_dir=args.distpath,
            onefile=not args.onedir,
            clean=not args.no_clean,
            use_spec=args.spec,
        )
    )
