"""關閉視窗與背景執行: the close button and ⌘W only hide the window, so quotes, recurring entries and
notifications go on; ⌘Q quits. See DESIGN.md「關閉視窗與背景執行」.

pywebview's own `closing` event can't tell the two apart (it also fires on ⌘Q, log-out and shutdown), so this
replaces the window delegate's answer and leaves applicationShouldTerminate: alone."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

_keep: list[Any] = []  # the observer and the activity token must live as long as the app


class Keeper:
    """Hides and brings back the main window. Everything here runs on the main (Cocoa) thread, so the
    callbacks must not block."""

    def __init__(self, window: Any, on_hide: Callable[[], None], on_show: Callable[[], None]) -> None:
        self.window = window  # a webview.Window; its .native is the NSWindow once shown
        self.on_hide = on_hide
        self.on_show = on_show
        self._hide_after_full_screen = False

    def close(self, native: Any) -> bool:
        """The answer to windowShouldClose: — always no."""
        from AppKit import NSWindowStyleMaskFullScreen

        if native.styleMask() & NSWindowStyleMaskFullScreen:
            # Hidden while full screen it would leave an empty black space behind.
            if not self._hide_after_full_screen:
                self._hide_after_full_screen = True
                native.toggleFullScreen_(None)
                self._call(self.on_hide)
            return False
        native.orderOut_(None)
        self._call(self.on_hide)
        return False

    def left_full_screen(self) -> None:
        if self._hide_after_full_screen:
            self._hide_after_full_screen = False
            self.window.native.orderOut_(None)

    def reopen(self) -> None:
        native = self.window.native
        if native is None:
            return
        self._hide_after_full_screen = False
        if native.isMiniaturized():
            native.deminiaturize_(None)
        native.makeKeyAndOrderFront_(None)
        self._call(self.on_show)

    @staticmethod
    def _call(callback: Callable[[], None]) -> None:
        try:
            callback()
        except Exception:
            log.exception("window callback failed")


def install(keeper: Keeper, app_delegate: type, window_delegate: type) -> None:
    """Swaps in our answers on pywebview's delegate classes. The signatures are spelled out (Z = BOOL):
    PyObjC's default is an object, which AppKit would misread."""
    import objc

    def should_close(self: Any, window: Any) -> bool:
        return keeper.close(window)

    def should_reopen(self: Any, app: Any, has_visible_windows: bool) -> bool:
        keeper.reopen()
        return False  # handled

    objc.classAddMethods(window_delegate, [
        objc.selector(should_close, selector=b"windowShouldClose:", signature=b"Z@:@"),
    ])  # fmt: skip
    objc.classAddMethods(app_delegate, [
        objc.selector(should_reopen, selector=b"applicationShouldHandleReopen:hasVisibleWindows:", signature=b"Z@:@Z"),
    ])  # fmt: skip


def keep_running(window: Any, on_hide: Callable[[], None], on_show: Callable[[], None]) -> Callable[[], None]:
    """Call before webview.start(): NSApplication notes which methods its delegate has when it is set.
    Returns a function that brings the window back, callable from any thread."""
    try:
        from AppKit import NSApp, NSWindowDidExitFullScreenNotification
        from Foundation import (
            NSActivityUserInitiatedAllowingIdleSystemSleep,
            NSNotificationCenter,
            NSProcessInfo,
        )
        from PyObjCTools import AppHelper
        from webview.platforms.cocoa import BrowserView
    except ImportError:  # not macOS: closing quits, as before
        return lambda: None

    keeper = Keeper(window, on_hide, on_show)
    install(keeper, BrowserView.AppDelegate, BrowserView.WindowDelegate)
    _keep.append(
        NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            NSWindowDidExitFullScreenNotification, None, None,
            lambda _note: AppHelper.callAfter(keeper.left_full_screen),  # once the transition has fully ended
        )  # fmt: skip
    )
    # Without a window on screen App Nap would slow the poller down. The Mac may still sleep.
    _keep.append(
        NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
            NSActivityUserInitiatedAllowingIdleSystemSleep, "更新報價和提醒"
        )
    )

    def show() -> None:
        def bring_back() -> None:
            keeper.reopen()
            NSApp().activateIgnoringOtherApps_(True)

        AppHelper.callAfter(bring_back)

    return show
