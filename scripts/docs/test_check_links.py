import tempfile
import unittest
from pathlib import Path

from check_links import check


class DocumentationLinks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "docs").mkdir()
        self.files = {Path("README.md"), Path("docs/report.md"), Path("docs/a b.png")}
        (self.root / "docs/a b.png").touch()
        (self.root / "docs/report.md").write_text(
            "# Pulse\n## Running `make demo`!\n## Pulse\n[Home](../README.md#hello)\n"
        )

    def errors(self, text):
        (self.root / "README.md").write_text("# Hello\n" + text)
        return check(self.root, self.files)

    def test_relative_paths_images_and_heading_suffixes(self):
        self.assertEqual(self.errors(
            "[this page](#hello) [report](docs/report.md#running-make-demo)\n"
            "![preview](docs/a%20b.png) [again](/docs/report.md#pulse-1)\n"
            "[file]: <docs/a b.png>\n"
        ), [])

    def test_broken_image_heading_and_reference(self):
        failures = self.errors(
            "![missing](docs/no.png) [report](docs/report.md#gone)\n"
            "[file]: docs/missing.md\n"
        )
        self.assertEqual(len(failures), 3)
        self.assertIn("README.md:2: docs/no.png", failures[0])
        self.assertIn("no matching heading", failures[1])
        self.assertIn("README.md:3: docs/missing.md", failures[2])

    def test_ignored_files_and_paths_outside_the_checkout_fail(self):
        (self.root / "private.mp4").touch()
        failures = self.errors("[clip](private.mp4) [escape](../outside)")
        self.assertIn("untracked", failures[0])
        self.assertIn("leaves the repository", failures[1])

    def test_skips_code_samples_and_runtime_urls(self):
        self.assertEqual(self.errors(
            "`[code](missing)` [ready](http://127.0.0.1:29090/health/ready)\n"
            "```text\n[ignore](other.md)\n```\n"
            "~~~bash\n# Fake heading\n~~~\n"
        ), [])
        self.assertEqual(len(self.errors("~~~\n# Hidden\n~~~\n[link](#hidden)")), 1)

    def test_deleted_tracked_asset_fails(self):
        (self.root / "docs/a b.png").unlink()
        self.assertEqual(len(self.errors("![preview](docs/a%20b.png)")), 1)
