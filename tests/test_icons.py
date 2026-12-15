import unittest
from io import BytesIO
from pathlib import Path

from PIL import Image

from build_icons import SIZES, windows_icon


class IconTest(unittest.TestCase):
    def test_full_set_of_windows_sizes(self):
        png = BytesIO()
        Image.new("RGBA", (1024, 1024), (30, 81, 146, 210)).save(png, format="PNG")
        with Image.open(BytesIO(windows_icon(png.getvalue()))) as result:
            self.assertEqual(result.ico.sizes(), {(n, n) for n in SIZES})
            for n in SIZES:
                self.assertEqual(result.ico.getimage((n, n)).getpixel((0, 0))[3], 210)

    def test_vector_is_local_and_transparent(self):
        from xml.etree import ElementTree
        path = Path(__file__).resolve().parents[1] / "web" / "icon.svg"
        root = ElementTree.parse(path).getroot()
        self.assertEqual((root.get("width"), root.get("height")), ("1024", "1024"))
        for node in root.iter():
            self.assertNotIn(node.tag.split("}")[-1], {"script", "foreignObject", "image"})
            for attr, value in node.attrib.items():
                if attr.endswith("href"):
                    self.assertTrue(value.startswith("#"))
