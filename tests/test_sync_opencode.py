"""Check that the sync publishes the OpenCode packages of a format-3 agent-skills export.

Format 3 adds opencode/<name>/ (one OpenCode 2.x package per plugin, stamped by the exporter)
and an "opencode" map, name -> opencode/<name>, beside the format-2 payload.
"""

import json
import unittest

from test_sync_export import (
    CURATED, README, TAG, VERSION, SyncExportTest, SyncWithoutExportTest,
    build_export, build_source, skill, write, write_manifest,
)


OPENCODE = {name: f"opencode/{name}" for name in CURATED}
# The skills each OpenCode package carries: wingman carries its dependencies' skills.
OPENCODE_SKILLS = {"hawkscan": ["hawkscan"], "stackhawk-api": ["api"], "wingman": ["hawkscan", "api"],
                   "extra": ["extra"]}


def write_opencode_package(export, name):
    package = export / "opencode" / name
    write(package / "package.json", {
        "name": f"@stackhawk/opencode-{name}", "version": VERSION, "type": "module",
        "exports": {".": "./server.ts"}, "files": ["server.ts", "lib", "skills", "README.md"],
    })
    write(package / "server.ts", f"export default {{ id: \"{name}\" }}\n")
    write(package / "lib/skills.ts", "export const skills = []\n")
    write(package / "README.md", README)
    for skill_name in OPENCODE_SKILLS[name]:
        write(package / f"skills/{skill_name}/SKILL.md", skill(skill_name).replace("0.0.0-dev", VERSION))


def build_format3_export(export, sha, extra_plugin=False, opencode=None, skip=()):
    """The format-2 test export plus opencode/<name>/ for each plugin and the opencode map."""
    build_export(export, sha, extra_plugin=extra_plugin)
    names = list(CURATED) + (["extra"] if extra_plugin else [])
    for name in names:
        write_opencode_package(export, name)
    for rel in skip:
        (export / rel).unlink()
    manifest = json.loads((export / "export-manifest.json").read_text())
    write_manifest(export, sha, plugins=manifest["plugins"], cursor=manifest["cursor"])
    manifest = json.loads((export / "export-manifest.json").read_text())
    manifest["format"] = 3
    manifest["opencode"] = opencode if opencode is not None else {name: f"opencode/{name}" for name in names}
    write(export / "export-manifest.json", manifest)


class SyncOpenCodeExportTest(SyncExportTest):
    """A format-3 export: the format-2 layout as before, plus opencode/<name>/."""

    def setUp(self):
        super().setUp()
        build_format3_export(self.export, self.sha)

    def test_opencode_packages_of_a_format3_export_are_published_byte_for_byte(self):
        self.run_sync()
        for name in CURATED:
            package, exported = self.root / "opencode" / name, self.export / "opencode" / name
            published = sorted(p.relative_to(package).as_posix() for p in package.rglob("*") if p.is_file())
            expected = sorted(p.relative_to(exported).as_posix() for p in exported.rglob("*") if p.is_file())
            self.assertEqual(published, expected, name)
            for rel in expected:
                self.assertEqual((package / rel).read_bytes(), (exported / rel).read_bytes(), f"{name}/{rel}")
        self.assertEqual(sorted(p.name for p in (self.root / "opencode/wingman/skills").iterdir()),
                         sorted(OPENCODE_SKILLS["wingman"]))

    def test_opencode_a_format3_sync_still_publishes_the_format2_layout(self):
        self.run_sync()
        self.assertTrue((self.root / "plugins/hawkscan/.claude-plugin/plugin.json").is_file())
        self.assertTrue((self.root / "bundles/wingman/.cursor-plugin/plugin.json").is_file())
        self.assertTrue((self.root / "cursor-plugins/hawkscan/.cursor-plugin/plugin.json").is_file())
        self.assertTrue((self.root / ".cursor-plugin/marketplace.json").is_file())
        self.assertEqual(list(self.root.glob("plugins/*/package.json")), [])

    def test_opencode_package_of_a_plugin_the_marketplace_does_not_curate_is_left_out(self):
        build_format3_export(self.export, self.sha, extra_plugin=True)
        self.run_sync()
        self.assertEqual(sorted(p.name for p in (self.root / "opencode").iterdir()), sorted(CURATED))

    def test_opencode_a_format3_export_without_a_package_json_is_refused(self):
        build_format3_export(self.export, self.sha, skip=["opencode/hawkscan/package.json"])
        self.assert_refused("the export has no opencode/hawkscan/package.json")

    def test_opencode_a_format3_export_without_a_server_ts_is_refused(self):
        build_format3_export(self.export, self.sha, skip=["opencode/wingman/server.ts"])
        self.assert_refused("the export has no opencode/wingman/server.ts")

    def test_opencode_a_format3_export_whose_opencode_map_lacks_a_curated_plugin_is_refused(self):
        build_format3_export(self.export, self.sha,
                             opencode={k: v for k, v in OPENCODE.items() if k != "stackhawk-api"})
        self.assert_refused("stackhawk-api")
        self.assertFalse((self.root / "opencode").exists())

    def test_opencode_a_format3_export_with_an_unlisted_opencode_folder_is_refused(self):
        build_format3_export(self.export, self.sha)
        manifest = json.loads((self.export / "export-manifest.json").read_text())
        write(self.export / "opencode/unlisted/server.ts", "x\n")
        write_manifest(self.export, self.sha, plugins=manifest["plugins"], cursor=manifest["cursor"])
        manifest = dict(json.loads((self.export / "export-manifest.json").read_text()), format=3,
                        opencode=OPENCODE)
        write(self.export / "export-manifest.json", manifest)
        self.assert_refused("unexpected path in the export: opencode/unlisted/server.ts")

    def test_opencode_a_second_sync_of_the_same_format3_export_changes_nothing(self):
        self.test_a_second_sync_of_the_same_export_changes_nothing()


class SyncOpenCodeFormat2Test(SyncExportTest):
    """Format 2 stays accepted, and never carries opencode/."""

    def test_opencode_a_format2_export_that_carries_opencode_is_refused(self):
        write_opencode_package(self.export, "hawkscan")
        write_manifest(self.export, self.sha)
        self.assert_refused("unexpected path in the export: opencode/hawkscan/")

    def test_opencode_a_format2_sync_removes_an_earlier_opencode_tree(self):
        # As an earlier format-3 sync left it.
        write(self.root / "opencode/hawkscan/package.json", {"name": "@stackhawk/opencode-hawkscan"})
        self.run_sync()
        self.assertTrue((self.root / ".cursor-plugin/marketplace.json").is_file())
        self.assertFalse((self.root / "opencode").exists(),
                         "a format-2 sync left opencode/ beside a sources.json pinned to another tag")


class SyncOpenCodeWithoutExportTest(SyncWithoutExportTest):
    def test_opencode_a_sync_without_the_export_removes_an_earlier_opencode_tree(self):
        build_source(self.source)
        write(self.root / "opencode/wingman/package.json", {"name": "@stackhawk/opencode-wingman"})
        self.run_sync(TAG)
        self.assertTrue((self.root / "bundles/wingman/copilot-skills/hawkscan/SKILL.md").is_file())
        self.assertFalse((self.root / "opencode").exists(),
                         "a sync without the export left opencode/ beside a sources.json pinned to another tag")


def load_tests(loader, standard_tests, pattern):
    """Only the OpenCode cases: the inherited format-2 cases already run in test_sync_export."""
    suite = unittest.TestSuite()
    for case in (SyncOpenCodeExportTest, SyncOpenCodeFormat2Test, SyncOpenCodeWithoutExportTest):
        for name in loader.getTestCaseNames(case):
            if "opencode" in name:
                suite.addTest(case(name))
    return suite


if __name__ == "__main__":
    unittest.main()
