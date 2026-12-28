"""Flags shared by the native Win32 and Qt popup menus."""
from typing import List, Tuple

MF_CHECKED = 8
MF_GRAYED = 1
MenuItem = Tuple[int, str, int]


def menu_items(entries: List[Tuple[int, str, bool, bool]]) -> List[MenuItem]:
    """[(id, label, checked, enabled)] -> items for popup_menu."""
    out: List[MenuItem] = []
    for item_id, label, checked, enabled in entries:
        flags = (MF_CHECKED if checked else 0) | (0 if enabled else MF_GRAYED)
        out.append((item_id, label, flags))
    return out
