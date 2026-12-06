#!/usr/bin/env python3
"""Exercise the production HUD window before its first caption and after it hides."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_video_overlay import Bridge, QGuiApplication, QQmlApplicationEngine, QQuickItem, QQuickWindow, QUrl, ROOT, value, wait


app = QGuiApplication([])
engine = QQmlApplicationEngine()
bridge = Bridge()
bridge.caption = {}
engine.rootContext().setContextProperty('veyra', bridge)
warnings = []
engine.warnings.connect(lambda rows: warnings.extend(str(row) for row in rows))
source = (ROOT / 'qml/Veyra/Main.qml').read_text()
start = source.index('    readonly property var gameSubHudState:')
end = source.index('    // Where the picture sits', start)
harness = '''import QtQuick
Window {
    id:root; width:960; height:640; visible:true
    property string page:"min"
    property string shownPage:"min"
    property bool onboardingActive:false
    QtObject { id:toast; function show(message, persistent) {} }
    Item { id:videoHost; width:920; height:540 }
''' + source[start:end] + '\n}'
engine.loadData(harness.encode(), QUrl.fromLocalFile(str(ROOT / 'qml/Veyra/StartupTest.qml')))
assert engine.rootObjects(), warnings
owner = engine.rootObjects()[0]
surface = owner.findChild(QQuickWindow, 'videoOverlayWindow')
loader = owner.findChild(QQuickItem, 'videoHudLoader')
host = loader.parentItem()
wait(100)
assert not surface.isVisible(), 'The empty HUD must start hidden'
assert host.width() == surface.width() and host.height() == surface.height(), (
    'The hidden HUD must have its video viewport before the first caption',
    host.width(), host.height(), surface.width(), surface.height())
bridge.caption = dict(visible=True, source='radio', original='First startup caption', translation='首次启动字幕')
bridge.captionChanged.emit()
wait(100)
assert surface.isVisible() and value(host, 'hasContent'), 'First caption must appear without another enable toggle'
bridge.gameSubEnabled = False
wait()
assert not surface.isVisible()
bridge.gameSubEnabled = True
wait()
assert surface.isVisible(), 'Re-enabling must restore the current caption'
bridge.caption = {}
bridge.captionChanged.emit()
wait()
assert not surface.isVisible()
owner.setWidth(1280)
wait()
assert host.width() == surface.width() and host.height() == surface.height()
bridge.caption = dict(visible=True, source='radio', original='Next caption', translation='下一条字幕')
bridge.captionChanged.emit()
wait()
assert surface.isVisible(), 'A later caption must reopen the hidden HUD'
assert not any(bridge.obs_states), 'OBS output is off by default'
bridge.obs_enabled = True
bridge.preferencesChanged.emit()
wait()
obs_state = bridge.obs_states[-1]
assert obs_state['caption'] == bridge.caption and 'layout' not in obs_state
assert surface.isVisible() and not bridge.recorded_states, 'OBS must not change preview or recording'
local_layer = host.findChild(QQuickItem, 'videoOverlayLayer')
assert local_layer is not None
assert abs(value(local_layer, 'pixelRatio') - surface.devicePixelRatio()) < 1e-6, (
    'Local HUD must use the actual window DPI, independent of the OBS raster',
    value(local_layer, 'pixelRatio'), surface.devicePixelRatio())
bridge.source_present = False
bridge.snapshotChanged.emit()
wait()
assert bridge.obs_states[-1] == {}, 'A closed source clears the OBS output'
bridge.source_present = True
bridge.snapshotChanged.emit()
wait()
assert bridge.obs_states[-1]['caption'] == bridge.caption and surface.isVisible()
bridge.obs_enabled = False
bridge.preferencesChanged.emit()
wait()
assert bridge.obs_states[-1] == {} and surface.isVisible(), 'Disabling OBS clears it and leaves preview on'
assert not warnings, warnings
engine.deleteLater()
wait()
print('PRODUCTION_HUD_STARTUP_AND_OBS_BINDINGS_PASS')
