#include "backlight.h"

#include <cstdint>

// C ABI function name follows the platform C convention.
// NOLINTNEXTLINE(readability-identifier-naming)
extern "C" std::uint32_t backlight_clamp(std::uint32_t requestedPercent)
{
    constexpr std::uint32_t kMaxPercent = 100U;
    if (requestedPercent > kMaxPercent) {
        return kMaxPercent;
    }
    return requestedPercent;
}
