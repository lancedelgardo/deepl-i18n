# -*- mode: python ; coding: utf-8 -*-
#
# Build:  pyinstaller deepl-i18n.spec
#
# Als .spec statt als lange Befehlszeile, weil fuer drei Plattformen gebaut wird:
# `--add-data` trennt Quelle und Ziel unter Windows mit ';', sonst mit ':' — eine
# Matrix-Zeile in der CI wuerde also fuer die anderen still das Falsche tun. Hier
# sind es Python-Tupel, das Problem entfaellt.
#
# Was mit hinein MUSS — sonst laeuft zwar die CLI, aber die Web-UI wirft auf JEDER
# Seite einen 500er (jinja2.exceptions.TemplateNotFound: dashboard.html):
#   - deepl_i18n/web/templates/*.html + static/*  Jinja/Flask finden sonst nichts.
#     `--collect-submodules` sammelt nur .py-Dateien, package-data aus der
#     pyproject.toml liest PyInstaller nicht.
#   - README.md, CHANGELOG.md  Die Doku- und Changelog-Seite lesen sie zur Laufzeit.
#     Ziel ist das Bundle-Root, weil docs.find_doc() zuerst neben dem Paket sucht.
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

datas = [
    ("README.md", "."),
    ("CHANGELOG.md", "."),
]
datas += collect_data_files("deepl_i18n", includes=["web/templates/*.html", "web/static/*"])

binaries = []
hiddenimports = ["polib"]
hiddenimports += collect_submodules("deepl_i18n")

# markdown rendert die Doku-Seite; ohne das Paket zeigt die UI nur Rohtext.
for _pkg in ("rich", "flask", "jinja2", "ruamel.yaml", "markdown"):
    _datas, _binaries, _hidden = collect_all(_pkg)
    datas += _datas
    binaries += _binaries
    hiddenimports += _hidden


a = Analysis(
    ["deepl_i18n/__main__.py"],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="deepl-i18n",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
