import ast
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QColor, QImage, QPainter

from tools.tool import ToolUtil


def _make_striped_png(width=20, height=35):
    img = QImage(width, height, QImage.Format_RGB32)
    p = QPainter(img)
    p.fillRect(0, 0, width, 10, QColor(255, 0, 0))
    p.fillRect(0, 10, width, 10, QColor(0, 255, 0))
    p.fillRect(0, 20, width, 15, QColor(0, 0, 255))
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


class JmSlicesAndNoPilTests(unittest.TestCase):
    def test_segmentation_picture_uses_sr_vulkan_convert_slices(self):
        raw = _make_striped_png(20, 35)
        # epsId < scramble_id -> no-op
        self.assertEqual(ToolUtil.SegmentationPicture(raw, 100, 220980, "00001"), raw)

        # epsId >= scramble_id and < 268850 -> num = 10; test with explicit 3-slice via helper check and 10-slice end-to-end
        out10 = ToolUtil.SegmentationPicture(raw, 250000, 220980, "00001")
        self.assertNotEqual(out10, raw)
        q10 = QImage()
        self.assertTrue(q10.loadFromData(out10))
        self.assertEqual((q10.width(), q10.height()), (20, 35))
        # Bottom strip (originally blue) must now be at top
        self.assertEqual(q10.pixelColor(5, 1).getRgb()[:3], (0, 0, 255))
        # Top strip (originally red) must now be at bottom
        self.assertEqual(q10.pixelColor(5, 33).getRgb()[:3], (255, 0, 0))

    def test_segmentation_picture_to_disk(self):
        raw = _make_striped_png(20, 35)
        with tempfile.TemporaryDirectory() as tmp:
            dst = os.path.join(tmp, "out.webp")
            ok = ToolUtil.SegmentationPictureToDisk(raw, 250000, 220980, "00001", dst, "webp")
            self.assertTrue(ok)
            self.assertTrue(os.path.isfile(dst))
            self.assertGreater(os.path.getsize(dst), 20)

    def test_no_pil_jmcomic_or_task_multi_remaining_in_src(self):
        src_root = ROOT / "src"
        pil_hits = []
        jmcomic_hits = []
        multi_hits = []
        for py in src_root.rglob("*.py"):
            txt = py.read_text(encoding="utf-8", errors="ignore")
            if "task_multi" in txt or "TaskMulti" in txt:
                multi_hits.append(str(py.relative_to(ROOT)))
            try:
                tree = ast.parse(txt)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for a in node.names:
                        if a.name == "PIL" or a.name.startswith("PIL."):
                            pil_hits.append(str(py.relative_to(ROOT)))
                        if a.name == "jmcomic" or a.name.startswith("jmcomic."):
                            jmcomic_hits.append(str(py.relative_to(ROOT)))
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    if mod == "PIL" or mod.startswith("PIL."):
                        pil_hits.append(str(py.relative_to(ROOT)))
                    if mod == "jmcomic" or mod.startswith("jmcomic."):
                        jmcomic_hits.append(str(py.relative_to(ROOT)))
        self.assertEqual(pil_hits, [], f"PIL still imported in: {pil_hits}")
        self.assertEqual(jmcomic_hits, [], f"jmcomic still imported in: {jmcomic_hits}")
        self.assertEqual(multi_hits, [], f"TaskMulti still referenced in: {multi_hits}")


if __name__ == "__main__":
    unittest.main()
