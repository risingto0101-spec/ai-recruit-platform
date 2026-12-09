# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置：AI 招聘平台 V7.4（Windows 7 SP1 兼容）
# 构建环境：Python 3.8.10 / PyInstaller 5.13.2
# 产物：AI-Recruit-V7.4.exe（单文件，控制台窗口显示服务状态）

block_cipher = None

a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=[('static', 'static')],
    hiddenimports=[
        'flask', 'werkzeug', 'jinja2', 'click', 'itsdangerous', 'markupsafe',
        'requests', 'urllib3', 'charset_normalizer', 'idna', 'certifi',
        'openpyxl', 'et_xmlfile',
        'pypdf', 'docx',
        # V7.4：AI 招聘助手
        'ai_assistant_core', 'ai_assistant_api', 'csv', 'io',
        # V7.4：只读守卫 / 岗位同步 / 渠道 / 恢复
        'boss_guard_core', 'boss_v732_repo', 'boss_v732_api',
        'boss_repository', 'boss_screening', 'boss_flow', 'boss_report',
        'ai_client', 'local_parser', 'database', 'config', 'matcher',
        'math', 'random', 're', 'datetime',
        'sqlite3', 'json', 'threading', 'webbrowser', 'subprocess',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'matplotlib', 'numpy', 'pandas', 'scipy',
              'PyQt5', 'PySide2', 'PIL'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='AI-Recruit-V7.4',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='assets/app.ico',
    version='assets/version_info.txt',
)
