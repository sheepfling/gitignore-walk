"""Host metadata shared by native traversal captures."""

import platform


def distribution() -> str:
    """Return the host distribution, falling back to the standard platform label."""
    system = platform.system()
    if system == "Linux":
        try:
            release = platform.freedesktop_os_release()
        except OSError:
            return platform.platform()
        return release.get("PRETTY_NAME") or platform.platform()
    if system == "Darwin":
        version = platform.mac_ver()[0]
        return f"macOS {version}" if version else "macOS"
    return platform.platform()
