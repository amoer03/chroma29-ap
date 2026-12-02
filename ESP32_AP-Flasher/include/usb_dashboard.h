#pragma once

#ifdef USB_DASHBOARD

/// USB-serial control task for headless/dashboard use.
///
/// The task listens on the normal debug/USB Serial stream. Commands and
/// responses are newline-delimited JSON prefixed with "C29AP1 ". Image data
/// follows an accepted image command as an exact-length binary payload.
void usbDashboardTask(void *parameter);

#endif
