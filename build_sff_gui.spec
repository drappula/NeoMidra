# -*- mode: python ; coding: utf-8 -*-

import os
import sys
from pathlib import Path

block_cipher = None

spec_root = os.path.abspath(SPECPATH)
icon_path = os.path.join(spec_root, 'NeoMidra.ico')

def get_win10toast_data():
    try:
        import win10toast
        win10toast_dir = os.path.dirname(win10toast.__file__)
        data_dir = os.path.join(win10toast_dir, 'data')
        if os.path.exists(data_dir):
            return (data_dir, 'win10toast/data')
    except Exception as e:
        print(f"Warning: Could not find win10toast data: {e}")
    return None

datas = [
]

# Include only Windows-side third_party tools. Do not drag Linux .so folders
# into the Windows package, that made the installer fat and confusing.
third_party_dir = os.path.join(spec_root, 'third_party')
if os.path.exists(third_party_dir):
    for name in (
        'DDMod',
        'SteamAutoCrack',
        'coldloader',
        'hv',
        'steamless',
    ):
        src = os.path.join(third_party_dir, name)
        if os.path.exists(src):
            datas.append((src, f'third_party/{name}'))

# DLC unlocker bundled resources (CreamAPI, SmokeAPI, Koaloader, UplayR1/R2 DLLs)
dlc_resources_dir = os.path.join(spec_root, 'sff', 'dlc_unlockers', 'resources')
if os.path.exists(dlc_resources_dir):
    datas.append((dlc_resources_dir, 'sff/dlc_unlockers/resources'))

if os.path.exists(os.path.join(spec_root, 'NeoMidra.png')):
    datas.append(('NeoMidra.png', '.'))
if os.path.exists(os.path.join(spec_root, 'NeoMidra.ico')):
    datas.append(('NeoMidra.ico', '.'))
gui_resources = os.path.join(spec_root, 'sff', 'gui', 'resources')
if os.path.exists(gui_resources):
    datas.append((gui_resources, 'sff/gui/resources'))

# Include locale files for multi-language support
locales_dir = os.path.join(spec_root, 'sff', 'locales')
if os.path.exists(locales_dir):
    datas.append((locales_dir, 'sff/locales'))

# Include fallback depot keys/tokens from sff/lua/
lua_dir = os.path.join(spec_root, 'sff', 'lua')
if os.path.exists(lua_dir):
    datas.append((lua_dir, 'sff/lua'))

# Include the compressed fallback depot keys database
fallback_db = os.path.join(spec_root, 'sff', 'lua', 'fallback_depotkeys.json.gz')
if os.path.exists(fallback_db):
    datas.append((fallback_db, 'sff/lua'))

# Bundle the offline store catalog (SteamTools GameList + steamappidlist
# name maps). Without this a fresh install has an empty Store until the
# GitHub mirrors are fetched — "Stray" and friends would not show up.
store_metadata_dir = os.path.join(spec_root, 'store_metadata')
if os.path.isdir(store_metadata_dir):
    datas.append((store_metadata_dir, 'store_metadata'))

# Include sff/webui/ folder (HTML/CSS/JS web UI assets)
webui_dir = os.path.join(spec_root, 'sff', 'webui')
if os.path.exists(webui_dir):
    datas.append((webui_dir, 'sff/webui'))

# Include c/ folder (MIDI player library, soundfont, and MIDI files)
c_dir = os.path.join(spec_root, 'c')
if os.path.exists(c_dir):
    datas.append((c_dir, 'c'))

win10toast_data = get_win10toast_data()
if win10toast_data:
    datas.append(win10toast_data)
    print(f"Including win10toast data from: {win10toast_data[0]}")

from PyInstaller.utils.hooks import collect_data_files
datas.extend(collect_data_files("rich", include_py_files=False))


# English only: Qt/Chromium builtin chrome falls back to source English,
# and the app's own UI strings come from sff/locales, not these files.
_QT_LOCALES = frozenset({"en"})
_CHROMIUM_LOCALES = frozenset({"en-US"})

# Qt6 DLLs outside the import closure of the modules the app imports
# (PE import + delay-import analysis of the bundled pyds). Qt6Qml/Qt6Quick
# stay: Qt6WebEngineCore imports them. opengl32sw stays as the software-GL
# fallback for GPU-less machines. The qsvg/qpdf/nmea plugins that would
# import Qt6Svg/Qt6Pdf/Qt6SerialPort are dropped below.
_UNUSED_QT_BIN = frozenset({
    "qt6pdf.dll", "qt6pdfquick.dll", "qt6svg.dll", "qt6serialport.dll",
    "qt6multimedia.dll", "qt6multimediaquick.dll", "qt6sensors.dll",
    "qt6sensorsquick.dll", "qt6remoteobjects.dll", "qt6remoteobjectsqml.dll",
    "qt6spatialaudio.dll", "qt6statemachine.dll", "qt6statemachineqml.dll",
    "qt6test.dll", "qt6texttospeech.dll", "qt6websockets.dll",
    "qt6shadertools.dll", "qt6positioningquick.dll",
    "qt6quick3d.dll", "qt6quick3dassetimport.dll", "qt6quick3dassetutils.dll",
    "qt6quick3deffects.dll",
    "qt6quick3dhelpers.dll", "qt6quick3dhelpersimpl.dll",
    "qt6quick3dparticles.dll", "qt6quick3dphysics.dll",
    "qt6quick3dphysicshelpers.dll", "qt6quick3druntimerender.dll",
    "qt6quick3dspatialaudio.dll", "qt6quick3dutils.dll", "qt6quick3dxr.dll",
    "qt6quickcontrols2.dll", "qt6quickcontrols2basic.dll",
    "qt6quickcontrols2basicstyleimpl.dll", "qt6quickcontrols2fusion.dll",
    "qt6quickcontrols2fusionstyleimpl.dll", "qt6quickcontrols2imagine.dll",
    "qt6quickcontrols2impl.dll", "qt6quickcontrols2material.dll",
    "qt6quickcontrols2materialstyleimpl.dll", "qt6quickcontrols2universal.dll",
    "qt6quickcontrols2universalstyleimpl.dll", "qt6quickdialogs2.dll",
    "qt6quickdialogs2quickimpl.dll", "qt6quickdialogs2utils.dll",
    "qt6quickeffects.dll", "qt6quicklayouts.dll", "qt6quickparticles.dll",
    "qt6quickshapes.dll", "qt6quicktemplates2.dll", "qt6quicktest.dll",
    "qt6quicktimeline.dll", "qt6quicktimelineblendtrees.dll",
    "qt6quickvectorimage.dll", "qt6quickvectorimagegenerator.dll",
    "qt6webenginequick.dll", "qt6webenginequickdelegatesqml.dll",
    "qt6webchannelquick.dll",
})

_UNUSED_QT_PYDS = frozenset({
    "pyqt6/qtquick.pyd", "pyqt6/qtqml.pyd", "pyqt6/qtquickwidgets.pyd",
    "pyqt6/qtopengl.pyd", "pyqt6/qtpositioning.pyd",
})


def _drop_unused_bundle_files(toc):
    """Trim files a Windows user install cannot use.

    PyInstaller gathers every Google API schema, Qt's debug and locale
    resources, and Selenium managers for other operating systems.
    """
    docs_prefix = "googleapiclient/discovery_cache/documents/"
    kept = []
    for entry in toc:
        name = entry[0]
        if not isinstance(name, str):
            kept.append(entry)
            continue
        name = name.replace("\\", "/")
        if name == "sff/lua/fallback_depotkeys.json":
            continue
        if name.startswith("store_metadata/") and name.endswith(".json"):
            continue
        if name.startswith("third_party/gbe_fork/lobby_connect_"):
            continue
        if name.endswith(".pdb"):
            continue
        if name.startswith(docs_prefix) and not name.rsplit("/", 1)[-1].startswith("drive"):
            continue
        if name.startswith("PyQt6/Qt6/") and ".debug." in name:
            continue
        if name == "PyQt6/Qt6/resources/qtwebengine_devtools_resources.pak":
            continue
        if name.startswith("PyQt6/Qt6/translations/qtwebengine_locales/"):
            if name.rsplit("/", 1)[-1].rsplit(".", 1)[0] not in _CHROMIUM_LOCALES:
                continue
        if name.startswith("PyQt6/Qt6/translations/") and name.endswith(".qm"):
            stem = name.rsplit("/", 1)[-1][:-3]
            locale = ""
            for prefix in ("qtbase_", "qtwebengine_", "qtdeclarative_", "qtlocation_", "qt_"):
                if stem.startswith(prefix):
                    locale = stem[len(prefix):]
                    break
            if locale not in _QT_LOCALES:
                continue
        if name.startswith(("PyQt6/Qt6/qml/QtQuick/", "PyQt6/Qt6/qml/QtQuick3D/")):
            continue
        if name.startswith("PyQt6/Qt6/bin/") and name.rsplit("/", 1)[-1].lower() in _UNUSED_QT_BIN:
            continue
        if name.lower() in _UNUSED_QT_PYDS:
            continue
        if name in (
            "PyQt6/Qt6/plugins/iconengines/qsvgicon.dll",
            "PyQt6/Qt6/plugins/imageformats/qsvg.dll",
            "PyQt6/Qt6/plugins/imageformats/qpdf.dll",
            "PyQt6/Qt6/plugins/position/qtposition_nmea.dll",
        ):
            continue
        # Goldberg emulator files are downloaded on demand (fix pipeline
        # cache, and staged next to the SteamAutoCrack CLI on first use).
        if name.startswith("third_party/SteamAutoCrack/cli/Goldberg/"):
            continue
        if sys.platform == "win32" and (
            name.startswith("selenium/webdriver/common/macos/")
            or name.startswith("selenium/webdriver/common/linux/")
        ):
            continue
        kept.append(entry)
    toc[:] = kept


a = Analysis(
    ['Main_gui.py'],
    pathex=[spec_root],
    binaries=[],
    datas=datas,
    hiddenimports=[
        'PyQt6',
        'PyQt6.QtCore',
        'PyQt6.QtGui',
        'PyQt6.QtWidgets',
        'PyQt6.sip',
        'PyQt6.QtWebEngineCore',
        'PyQt6.QtWebEngineWidgets',
        'PyQt6.QtWebChannel',
        'PyQt6.QtNetwork',
        'sff.single_instance',
        'prompt_toolkit',
        'selenium',
        'selenium.webdriver',
        'selenium.webdriver.chrome',
        'selenium.webdriver.chrome.service',
        'selenium.webdriver.chrome.options',
        'selenium.webdriver.common.by',
        'selenium.webdriver.common.keys',
        'selenium.webdriver.support',
        'selenium.webdriver.support.ui',
        'selenium.webdriver.support.expected_conditions',
        'selenium.common.exceptions',
        'steam',
        'steam.client',
        'gevent',
        'sff.manifest.collections',
        'sff.manifest.workshop_tracker',
        'psutil',
        'colorama',
        'httpx',
        'keyring',
        'keyring.backends',
        'keyring.backends.Windows',
        'keyrings',
        'keyrings.alt',
        'keyrings.alt.file',
        'nacl',
        'nacl.exceptions',
        'nacl.secret',
        'nacl.encoding',
        'pynacl',
        'cryptography',
        'win10toast',
        'sff.network.store_browser',
        'sff.image_cache',
        'sff.downloads.download_manager',

        'sff.cloud.cloud_saves',
        'sff.cloud.google_drive',
        'sff.core._gc',
        'google.auth',
        'google.auth.transport.requests',
        'google.oauth2.credentials',
        'google_auth_oauthlib',
        'google_auth_oauthlib.flow',
        'googleapiclient',
        'googleapiclient.discovery',
        'googleapiclient.http',
        'sff.ui.tray_icon',
        'sff.uri_handler',
        'sff.game.fix_game',
        'sff.game.fix_game.service',
        'sff.game.fix_game.cache',
        'sff.game.fix_game.goldberg_updater',
        'sff.game.fix_game.config_generator',
        'sff.game.fix_game.steamstub_unpacker',
        'sff.game.fix_game.goldberg_applier',
        'sff.game.fix_game.online_fix_applier',
        'sff.game.fix_game.gse_tool_updater',
        'sff.linux.steam_process',
        'sff.tools',
        'sff.tools.gbe_token_generator',
        'sff.tools.vdf_key_extractor',
        'py7zr',
        'rarfile',
        'sff.lumacore.lumacore_setup',
        'seleniumbase',
        'undetected_chromedriver',
        'zendriver',
        'zendriver.core',
        'zendriver.cdp',
        'zendriver.cdp.network',
        'bs4',
        'bs4.builder',
        'bs4.builder._html5lib',
        'bs4.builder._lxml',
        'bs4.builder._htmlparser',
        'rich._unicode_data',
        'rich.box',
        'rich.text',
    ],
    hookspath=['hooks'],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'Cryptodome',
        'tkinter',
        'matplotlib',
        'numpy',
        'pandas',
        'scipy',
        'PIL',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

_drop_unused_bundle_files(a.datas)
_drop_unused_bundle_files(a.binaries)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name='NeoMidra_GUI',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    console=False,
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=icon_path if os.path.exists(icon_path) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='NeoMidra_GUI',
)
