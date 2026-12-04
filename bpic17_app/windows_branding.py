"""Set Traceon's icon on the native Windows window, independently of python.exe."""

from ctypes import WinDLL, c_size_t, c_ssize_t, c_void_p, create_string_buffer
from ctypes.wintypes import BOOL, DWORD, HANDLE, HWND, INT, UINT

from PySide6.QtCore import QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtWidgets import QWidget


def set_taskbar_icon(window: QWidget) -> None:
    user32 = WinDLL("user32", use_last_error=True)
    create_icon = user32.CreateIconFromResourceEx
    create_icon.argtypes = (c_void_p, DWORD, BOOL, DWORD, INT, INT, UINT)
    create_icon.restype = HANDLE
    send_message = user32.SendMessageW
    send_message.argtypes = (HWND, UINT, c_size_t, c_ssize_t)
    send_message.restype = c_ssize_t
    destroy_icon = user32.DestroyIcon
    destroy_icon.argtypes = (HANDLE,)
    destroy_icon.restype = BOOL

    hwnd = int(window.winId())
    scale = window.devicePixelRatioF()
    owned_icons = []
    for slot, logical_size in ((0, 16), (1, 32)):  # ICON_SMALL and ICON_BIG
        size = round(scale * logical_size)
        pixmap = window.windowIcon().pixmap(QSize(size, size), 1.0)
        if pixmap.isNull():
            continue
        image = QImage(size, size, QImage.Format_ARGB32)
        image.fill(Qt.transparent)
        painter = QPainter(image)
        try:
            painter.drawPixmap((size - pixmap.width()) // 2, (size - pixmap.height()) // 2, pixmap)
        finally:
            painter.end()

        buffer = QBuffer()
        if not buffer.open(QIODevice.WriteOnly) or not image.save(buffer, "PNG"):
            continue
        data = bytes(buffer.data())
        resource = create_string_buffer(data)
        handle = create_icon(resource, len(data), True, 0x00030000, size, size, 0)
        if handle:
            send_message(hwnd, 0x0080, slot, handle)  # WM_SETICON
            owned_icons.append(handle)

    def release_icons() -> None:
        for handle in owned_icons:
            destroy_icon(handle)

    window.destroyed.connect(release_icons)
