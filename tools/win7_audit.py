# -*- coding: utf-8 -*-
"""V7.3.2 平台 EXE 的 Windows 7 SP1 兼容性静态审计。

用法：python win7_audit.py <exe路径>
依赖：pefile（构建机上有；目标机不需要）

检查三项：
  1. 外层 PE 导入表是否静态依赖 Win8+ 专用 DLL；
  2. kernel32 是否静态导入 Win8+ 专用 API；
  3. PyInstaller 内嵌清单里的 Python 运行时版本与关键 DLL。
"""
import os
import sys

BAD_DLL_PREFIX = (
    "api-ms-win-core-path-", "api-ms-win-core-winrt-", "api-ms-win-core-appmodel-",
    "pathcch.dll", "api-ms-win-power-", "api-ms-win-shcore-",
)
BAD_KERNEL_APIS = (
    "WaitOnAddress", "WakeByAddressSingle", "WakeByAddressAll",
    "SetThreadDescription", "GetThreadDescription",
    "GetSystemTimePreciseAsFileTime", "GetCurrentProcessorNumberEx",
    "CreateFile2", "GetOverlappedResultEx", "SetProcessInformation",
    "GetProcessInformation", "QueryUnbiasedInterruptTime",
    "InitializeProcThreadAttributeList", "CreateSymbolicLinkW",
)


def audit(exe_path):
    import pefile
    pe = pefile.PE(exe_path, fast_load=True)
    pe.parse_data_directories(
        directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
    imports = []
    for entry in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []):
        dll = entry.dll.decode("ascii", "replace").lower()
        names = [i.name.decode("ascii", "replace")
                 for i in entry.imports if i.name]
        imports.append((dll, names))

    lines = []
    lines.append("AI 招聘平台 V7.3.2 · Windows 7 SP1 兼容性静态审计")
    lines.append("=" * 62)
    lines.append("被审文件：%s" % exe_path)
    lines.append("文件大小：%.2f MB" % (os.path.getsize(exe_path) / 1024.0 / 1024.0))
    lines.append("PE 机器码：%s" % ("x64" if pe.FILE_HEADER.Machine == 0x8664 else "x86"))
    lines.append("导入 DLL 数：%d" % len(imports))
    lines.append("")

    hits1 = []
    for dll, _names in imports:
        if any(dll.startswith(p) or dll == p for p in BAD_DLL_PREFIX):
            hits1.append(dll)
    lines.append("[1] 高危 DLL 静态导入：%s" % ("、".join(hits1) if hits1 else "无"))

    hits2 = []
    for dll, names in imports:
        if dll.startswith("kernel32") or dll.startswith("api-ms-win-core"):
            for n in names:
                if any(n.startswith(b) for b in BAD_KERNEL_APIS):
                    hits2.append("%s!%s" % (dll, n))
    lines.append("[2] kernel32 Win8+ API 静态导入：%s" %
                 ("、".join(hits2) if hits2 else "无"))

    # PyInstaller 内嵌清单
    inner = []
    try:
        from PyInstaller.archive.readers import CArchiveReader
        reader = CArchiveReader(exe_path)
        inner = list(reader.toc.keys())
    except Exception as exc:
        lines.append("[3] 内嵌清单读取失败：%s" % exc)

    import re
    names = [str(n).lower().replace("\\", "/") for n in inner]
    py_dlls = sorted(set(n for n in names if n.startswith("python") and n.endswith(".dll")))
    lines.append("[3] 内嵌 Python 运行时：%s" % ("、".join(py_dlls) if py_dlls else "未列出"))
    for key in ("ucrtbase.dll", "vcruntime140.dll", "base_library.zip",
                "static/ai_assistant.js", "static/ai_assistant.css",
                "static/boss_v732.js", "static/boss_v732.css"):
        found = any(key in n for n in names)
        lines.append("    %-30s %s" % (key, "存在" if found else "未检出"))

    # python3.dll 是 Python 3.8 的受限 API 伴随 DLL，属于正常项；
    # 只把 python39.dll / python310.dll / ... 判为不兼容。
    bad_py = []
    for n in py_dlls:
        m = re.match(r"python(\d)(\d+)\.dll$", n)
        if m and (int(m.group(1)), int(m.group(2))) != (3, 8):
            bad_py.append(n)
    if not any(n == "python38.dll" for n in py_dlls):
        bad_py.append("缺少 python38.dll")
    missing_static = [k for k in ("static/boss_v732.js", "static/boss_v732.css")
                      if not any(k in n for n in names)]
    if missing_static:
        bad_py.extend(missing_static)
    lines.append("")
    if hits1 or hits2 or bad_py:
        lines.append("结论：不通过（存在 Win7 不兼容项）")
        ok = False
    else:
        lines.append("结论：静态审计通过 —— 无 api-ms-win-core-path-l1-1-0.dll、")
        lines.append("      无 Win8+ kernel32 API、内嵌 Python 3.8 运行时。")
        lines.append("      注意：静态审计不替代目标机实机试运行。")
        ok = True
    return "\n".join(lines), ok


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else ""
    if not os.path.isfile(target):
        print("用法：python win7_audit.py <AI-Recruit-V7.3.exe 路径>")
        sys.exit(2)
    text, passed = audit(target)
    print(text)
    sys.exit(0 if passed else 1)
