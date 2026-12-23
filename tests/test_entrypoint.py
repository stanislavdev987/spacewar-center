import ast
import unittest
from pathlib import Path


class EntrypointTests(unittest.TestCase):
    def test_launcher_uses_installed_package(self):
        path = Path(__file__).resolve().parents[1] / "src" / "main.py"
        tree = ast.parse(path.read_text())
        self.assertTrue(any(isinstance(node, ast.ImportFrom) and node.module == "spacewar_center.app" for node in ast.walk(tree)))

    def test_declared_dependencies_and_architecture(self):
        control = (Path(__file__).resolve().parents[1] / "debian" / "control").read_text()
        self.assertIn("Architecture: all", control)
        # apt-guard accepts spacewar-* only from the signed repository.
        package = next(line.split()[1] for line in control.splitlines() if line.startswith("Package:"))
        self.assertFalse(package.startswith(("spacewar-", "linux-image-spacewar", "linux-dtb-spacewar")))
        for dependency in ("python3", "python3-gi", "gir1.2-gtk-4.0", "gir1.2-adw-1"):
            self.assertIn(dependency, control)
        for recommendation in ("spacewar-hardware", "modemmanager", "usbutils"):
            self.assertIn(recommendation, control)


if __name__ == "__main__":
    unittest.main()
