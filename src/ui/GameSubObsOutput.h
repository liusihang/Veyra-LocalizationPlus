#pragma once

#include "RecordingHudRenderer.h"
#include "veyra/engine/RecordingHud.h"
#include "veyra/ui/PlaybackServer.h"

#include <QTimer>
#include <future>

namespace veyra::ui {

// Renders only while an OBS browser source is polling. Keep at most one PNG
// encode in flight so a slow client can never queue up old HUD frames.
class GameSubObsOutput {
public:
    GameSubObsOutput();
    void setState(bool enabled, const QVariantMap& state);
    GameSubHudFrame frame(int requestedHeight, const std::function<QUrl()>& entry);

private:
    void clearFrame();
    void stopRendering();

    QTimer idle_;
    QElapsedTimer recent1440_, recent2160_;
    QVariantMap state_;
    bool enabled_=false;
    std::shared_ptr<engine::RecordingHud> pixels_;
    std::unique_ptr<RecordingHudRenderer> renderer_;
    std::shared_ptr<const engine::RecordingHudImage> encodingImage_;
    std::future<QByteArray> encoding_;
    GameSubHudFrame ready_;
    quint64 revision_=0;
};

} // namespace veyra::ui
