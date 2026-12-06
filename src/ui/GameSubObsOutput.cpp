#include "GameSubObsOutput.h"

#include <QBuffer>
#include <QImage>
#include <QImageWriter>
#include <QRandomGenerator>
#include <QThreadPool>
#include <chrono>

namespace veyra::ui {
namespace {
constexpr int idleMs=1500;
bool watching(const QElapsedTimer& demand) {return demand.isValid() && demand.elapsed()<idleMs;}

QByteArray encodeHud(const engine::RecordingHudImage& image) {
    const auto width=int(image.extent>>32), height=int(uint32_t(image.extent));
    const QImage surface(image.rgba.data(), width, height, width*4, QImage::Format_RGBA8888_Premultiplied);
    QByteArray bytes;
    QBuffer buffer(&bytes);
    if (!buffer.open(QIODevice::WriteOnly)) return {};
    QImageWriter writer(&buffer, "png");
    writer.setCompression(20); // fast, lossless compression for mostly transparent frames
    if (!writer.write(surface)) return {};
    return bytes;
}
}

GameSubObsOutput::GameSubObsOutput()
    : revision_(QRandomGenerator::global()->generate64()) {
    idle_.setSingleShot(true);
    idle_.setInterval(idleMs);
    QObject::connect(&idle_, &QTimer::timeout, &idle_, [this]{stopRendering();});
}

void GameSubObsOutput::clearFrame() {
    encodingImage_.reset(); // a pending result must not revive cleared content
    ready_={};
}

void GameSubObsOutput::stopRendering() {
    idle_.stop();
    recent1440_.invalidate();
    recent2160_.invalidate();
    renderer_.reset();
    pixels_.reset();
    clearFrame();
}

void GameSubObsOutput::setState(bool enabled, const QVariantMap& state) {
    enabled_=enabled;
    state_=enabled ? state : QVariantMap{};
    if (!enabled_ || !state_.value("active").toBool()) {
        stopRendering();
    } else if (renderer_) {
        renderer_->setState(state_);
    }
}

GameSubHudFrame GameSubObsOutput::frame(int requestedHeight, const std::function<QUrl()>& entry) {
    if (!enabled_ || !state_.value("active").toBool()) return {};
    if (!renderer_) {
        const auto url=entry();
        if (url.isEmpty()) return {};
        pixels_=std::make_shared<engine::RecordingHud>();
        renderer_=std::make_unique<RecordingHudRenderer>(pixels_,url);
        renderer_->setState(state_);
    }
    idle_.start();
    if (requestedHeight==2160) recent2160_.start();
    if (requestedHeight==1440) recent1440_.start();
    // A smaller preview must not resize the scene out from under a 4K OBS
    // source. Keep the largest recently requested canvas for both clients.
    const auto height=watching(recent2160_) ? 2160u : watching(recent1440_) ? 1440u : 1080u;
    const auto extent=engine::RecordingHud::pack(height*16/9,height);
    if (pixels_->extent.exchange(extent)!=extent) encodingImage_.reset();
    auto image=pixels_->snapshot();
    if (!image) clearFrame();
    else if (image->extent!=extent) image.reset(); // hold the prior PNG until the resized scene paints
    if (encoding_.valid() && encoding_.wait_for(std::chrono::seconds(0))==std::future_status::ready) {
        auto png=encoding_.get();
        if (encodingImage_ && !png.isEmpty() && png!=ready_.png) ready_={++revision_,std::move(png)};
    }
    if (image && !encoding_.valid() && image!=encodingImage_) {
        encodingImage_=image;
        std::packaged_task<QByteArray()> task([image=std::move(image)] {return encodeHud(*image);});
        encoding_=task.get_future();
        QThreadPool::globalInstance()->start([task=std::move(task)]() mutable { task(); });
    }
    return ready_;
}

} // namespace veyra::ui
