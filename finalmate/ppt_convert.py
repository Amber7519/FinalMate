"""PPT / PPTX 转 PDF：优先 Windows PowerPoint COM，其次 LibreOffice headless。

上传入口只把原文件交给本模块转换为 PDF 字节，后续仍走现有 PyMuPDF 管道；
不做 python-pptx 正文降级，也不提取演讲者备注。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path

PPT_EXTENSIONS = {".pptx", ".ppt"}
MACRO_EXTENSIONS = {".pptm", ".ppsm", ".potm", ".ppam"}
SUPPORTED_UPLOAD_EXTENSIONS = {".pdf", *PPT_EXTENSIONS}
MAX_PPT_BYTES = 100 * 1024 * 1024
CONVERT_TIMEOUT_SECONDS = 120
CACHE_MAX_ENTRIES = 8
NO_CONVERTER_MESSAGE = (
    "未检测到 PowerPoint / LibreOffice，请先用 Office/WPS 另存为 PDF 后上传"
)


class PPTConversionError(RuntimeError):
    pass


_MODULE_CACHE: "OrderedDict[str, bytes]" = OrderedDict()
_CACHE_LOCK = threading.Lock()
_POWERPOINT_LOCK = threading.Lock()


def source_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def clear_cache() -> None:
    with _CACHE_LOCK:
        _MODULE_CACHE.clear()


def _cache_get(cache: dict | None, digest: str) -> bytes | None:
    if cache is not None:
        try:
            if digest in cache:
                return cache[digest]
        except Exception:
            pass
    with _CACHE_LOCK:
        value = _MODULE_CACHE.get(digest)
        if value is not None:
            _MODULE_CACHE.move_to_end(digest)
        return value


def _cache_put(cache: dict | None, digest: str, data: bytes) -> None:
    if cache is not None:
        try:
            cache[digest] = data
        except Exception:
            pass
    with _CACHE_LOCK:
        _MODULE_CACHE[digest] = data
        _MODULE_CACHE.move_to_end(digest)
        while len(_MODULE_CACHE) > CACHE_MAX_ENTRIES:
            _MODULE_CACHE.popitem(last=False)


def _powerpoint_available() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import pythoncom  # noqa: F401
        import win32com.client  # noqa: F401
    except Exception:
        return False
    try:
        import winreg
    except Exception:
        return True
    try:
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"PowerPoint.Application"):
            return True
    except Exception:
        return False


def _soffice_candidates() -> list[str]:
    candidates: list[str] = []
    for name in ("soffice", "libreoffice", "soffice.exe", "soffice.com"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    program_files = [
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("ProgramW6432"),
    ]
    for base in program_files:
        if not base:
            continue
        for rel in (
            "LibreOffice/program/soffice.exe",
            "LibreOffice/program/soffice.com",
            "LibreOffice/program/soffice",
        ):
            path = Path(base) / rel
            if path.exists():
                candidates.append(str(path))
    candidates.extend(
        [
            "/Applications/LibreOffice.app/Contents/MacOS/soffice",
            "/usr/bin/soffice",
            "/usr/local/bin/soffice",
            "/opt/libreoffice/program/soffice",
        ]
    )
    seen: set[str] = set()
    unique: list[str] = []
    for item in candidates:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def _find_soffice() -> str | None:
    for candidate in _soffice_candidates():
        if Path(candidate).exists():
            return candidate
    return None


def detect_converter() -> str:
    """返回首选转换器：powerpoint / libreoffice；都没有时明确报错。"""
    if _powerpoint_available():
        return "powerpoint"
    if _find_soffice():
        return "libreoffice"
    raise PPTConversionError(NO_CONVERTER_MESSAGE)


def _validate_pdf_bytes(data: bytes) -> None:
    if not data:
        raise PPTConversionError("转换生成的 PDF 为空")
    try:
        try:
            import pymupdf
        except ImportError:
            import fitz as pymupdf
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001
        raise PPTConversionError(f"转换生成的 PDF 无法用 PyMuPDF 打开：{exc}") from exc
    try:
        if doc.page_count <= 0:
            raise PPTConversionError("转换生成的 PDF 没有页面")
    finally:
        doc.close()


def _powerpoint_com_worker(src_path: Path, pdf_path: Path, result: dict) -> None:
    pythoncom = None
    com_initialized = False
    app = None
    presentation = None
    try:
        import pythoncom as pythoncom_module  # type: ignore
        import win32com.client  # type: ignore
        pythoncom = pythoncom_module
        pythoncom.CoInitialize()
        com_initialized = True
        app = win32com.client.DispatchEx("PowerPoint.Application")
        presentation = app.Presentations.Open(
            str(src_path), ReadOnly=True, WithWindow=False
        )
        presentation.SaveAs(str(pdf_path), 32)
        result["ok"] = True
    except BaseException as exc:  # noqa: BLE001
        result["error"] = exc
    finally:
        if presentation is not None:
            try:
                presentation.Close()
            except Exception:
                pass
        if app is not None:
            try:
                # PowerPoint COM 可能复用用户的 Office 实例。
                if app.Presentations.Count == 0:
                    app.Quit()
            except Exception:
                pass
        if com_initialized and pythoncom is not None:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass


def _convert_with_powerpoint(
    src_path: Path,
    pdf_path: Path,
    *,
    timeout: int = CONVERT_TIMEOUT_SECONDS,
) -> None:
    # run 超时时先终止并回收本程序的 Python 子进程，再释放串行锁。
    # 不按进程名结束 PowerPoint，避免关闭用户的其他文稿。
    command = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
               "--powerpoint", str(src_path.resolve()), str(pdf_path.resolve())]
    with _POWERPOINT_LOCK:
        try:
            completed = subprocess.run(
                command, timeout=timeout, capture_output=True, encoding="utf-8",
                errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise PPTConversionError(f"PowerPoint 转换超时（超过 {timeout} 秒）。已回收转换子进程，"
                                     "PowerPoint 可能仍在运行。请先保存文稿，再检查残留窗口和临时文件。") from exc
        if completed.returncode:
            raise PPTConversionError(f"PowerPoint 转换失败：{completed.stderr.strip()[:300]}")
    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        raise PPTConversionError("PowerPoint 未生成有效 PDF")


def _convert_with_libreoffice(
    src_path: Path,
    pdf_path: Path,
    *,
    soffice: str | None = None,
    timeout: int = CONVERT_TIMEOUT_SECONDS,
) -> None:
    executable = soffice or _find_soffice()
    if not executable:
        raise PPTConversionError(NO_CONVERTER_MESSAGE)
    outdir = pdf_path.parent
    command = [
        executable,
        "--headless",
        "--convert-to",
        "pdf",
        "--outdir",
        str(outdir),
        str(src_path),
    ]
    try:
        completed = subprocess.run(
            command,
            timeout=timeout,
            capture_output=True,
            text=True,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise PPTConversionError(f"LibreOffice 转换超时（超过 {timeout} 秒）") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise PPTConversionError(
            f"LibreOffice 转换失败（退出码 {completed.returncode}）"
            + (f"：{detail[:300]}" if detail else "")
        )
    if not pdf_path.exists():
        produced = sorted(outdir.glob("*.pdf"))
        if produced:
            produced[0].replace(pdf_path)
    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise PPTConversionError(
            "LibreOffice 未生成有效 PDF" + (f"：{detail[:300]}" if detail else "")
        )
    data = pdf_path.read_bytes()
    _validate_pdf_bytes(data)


def convert_ppt_to_pdf(
    data: bytes,
    name: str,
    *,
    cache: dict | None = None,
    timeout: int = CONVERT_TIMEOUT_SECONDS,
    converter: str | None = None,
) -> bytes:
    """把 PPT/PPTX 字节转换为 PDF 字节；相同源字节命中缓存不重复转换。"""
    ext = Path(str(name)).suffix.lower()
    if ext in MACRO_EXTENSIONS:
        raise PPTConversionError(
            f"{name} 是宏格式（{ext}），已拒收；请另存为 .pptx 或 PDF 后上传"
        )
    if ext not in PPT_EXTENSIONS:
        raise PPTConversionError(
            f"{name} 不是支持的 PPT 文件；仅支持 .pptx 与 .ppt"
        )
    if not data:
        raise PPTConversionError(f"{name} 是空文件")
    if len(data) > MAX_PPT_BYTES:
        size_mb = len(data) / (1024 * 1024)
        raise PPTConversionError(
            f"{name} 大小 {size_mb:.1f}MB，超过单文件 100MB 上限"
        )
    digest = source_sha256(data)
    cached = _cache_get(cache, digest)
    if cached is not None:
        return cached

    if converter:
        converters = [converter]
    else:
        converters = []
        if _powerpoint_available():
            converters.append("powerpoint")
        if _find_soffice():
            converters.append("libreoffice")
    if not converters:
        raise PPTConversionError(NO_CONVERTER_MESSAGE)

    temp_dir = Path(tempfile.mkdtemp(prefix="fm_ppt_"))
    try:
        errors: list[str] = []
        for index, kind in enumerate(converters):
            try:
                work = temp_dir / str(index)
                work.mkdir()
                src_path = work / f"source{ext}"
                pdf_path = work / "source.pdf"
                src_path.write_bytes(data)
                if kind == "powerpoint":
                    _convert_with_powerpoint(src_path, pdf_path, timeout=timeout)
                elif kind == "libreoffice":
                    _convert_with_libreoffice(
                        src_path, pdf_path, timeout=timeout
                    )
                else:
                    raise PPTConversionError(f"未知转换器：{kind}")
                pdf_bytes = pdf_path.read_bytes()
                _validate_pdf_bytes(pdf_bytes)
                _cache_put(cache, digest, pdf_bytes)
                return pdf_bytes
            except Exception as exc:  # noqa: BLE001
                errors.append(str(exc))
        raise PPTConversionError("；".join(errors) if errors else NO_CONVERTER_MESSAGE)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


convert_ppt_bytes = convert_ppt_to_pdf


__all__ = [
    "PPTConversionError",
    "PPT_EXTENSIONS",
    "MACRO_EXTENSIONS",
    "SUPPORTED_UPLOAD_EXTENSIONS",
    "MAX_PPT_BYTES",
    "CONVERT_TIMEOUT_SECONDS",
    "NO_CONVERTER_MESSAGE",
    "detect_converter",
    "convert_ppt_to_pdf",
    "convert_ppt_bytes",
    "source_sha256",
    "clear_cache",
]

if __name__ == "__main__":
    if len(sys.argv) != 4 or sys.argv[1] != "--powerpoint":
        raise SystemExit(2)
    result = {}
    _powerpoint_com_worker(Path(sys.argv[2]), Path(sys.argv[3]), result)
    if not result.get("ok"):
        print(result.get("error", "PowerPoint 未生成结果"), file=sys.stderr)
        raise SystemExit(1)
