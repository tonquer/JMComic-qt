import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication

import images_rc  # noqa: F401
from component.list.tag_list_widget import TagListWidget


class BookInfoTagsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_tag_list_widget_ignores_blank_items(self):
        w = TagListWidget(None)
        self.addCleanup(w.close)
        self.assertIsNone(w.AddItem(""))
        self.assertIsNone(w.AddItem("   "))
        self.assertEqual(w.count(), 0)
        item = w.AddItem("全彩")
        self.assertIsNotNone(item)
        self.assertEqual(w.count(), 1)


if __name__ == "__main__":
    unittest.main()
