#include "app_abi.h"

#include "adapter/fake_pwm_adapter.hpp"
#include "page/brightness_page.hpp"
#include "service/backlight_service.hpp"

namespace {
constexpr auto kStatusError = 6;
constexpr auto kIoError = 5;
constexpr auto kPercentError = 4;
constexpr auto kApplyError = 3;
constexpr auto kFailedPercent = 10U;
constexpr auto kRequestedPercent = 42U;
constexpr auto kInvalidPercent = 150U;
display_ui::FakePwmAdapter g_pwm{};
display_ui::BacklightService g_service{g_pwm};
display_ui::BrightnessPage g_page{g_service};
} // namespace

// C ABI spelling follows the platform C rules.
// NOLINTBEGIN(readability-identifier-naming)
extern "C" int app_run(void)
{
    if (display_ui::Status::kOutOfRange != g_page.onUserSet(kInvalidPercent)) {
        return 1;
    }
    if (0U != g_pwm.calls()) {
        return 2;
    }
    if (display_ui::Status::kOk != g_page.onUserSet(kRequestedPercent)) {
        return kApplyError;
    }
    if (kRequestedPercent != g_pwm.percent()) {
        return kPercentError;
    }
    g_pwm.setFail(true);
    if (display_ui::Status::kIoError != g_page.onUserSet(kFailedPercent)) {
        return kIoError;
    }
    if (display_ui::Status::kIoError != g_page.lastStatus()) {
        return kStatusError;
    }
    return 0;
}
// NOLINTEND(readability-identifier-naming)
