import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BAZZITE = ROOT / "packaging" / "bazzite"
SCRIPT = BAZZITE / "fte4800-bazzite"


class BazzitePackagingTests(unittest.TestCase):
    def test_files_present(self):
        for name in (
            "fte4800-bazzite",
            "fte4800-kmod.service",
            "fte4800-kmod-rebuild.service",
            "00-fte4800.conf",
            "fte4800.cil",
            "config",
        ):
            self.assertTrue((BAZZITE / name).is_file(), name)
        self.assertTrue((ROOT / "docs" / "bazzite.md").is_file())

    def test_script_syntax(self):
        subprocess.run(["bash", "-n", str(SCRIPT)], check=True)

    def test_vendor_hashes_come_from_pkgbuild(self):
        # Single source of truth: the script must read the pinned URL/hashes
        # from the Arch PKGBUILD rather than duplicating them.
        text = SCRIPT.read_text()
        for var in ("_vendor_cab_url", "_vendor_cab_sha256", "_vendor_sha256", "_libfprint_version"):
            self.assertIn(f"pkgbuild_var {var}", text)
        self.assertNotIn("2af887cb0925a29757b9f217f656a9963246ba7770dcc4c68e689ccc6505f06b", text)
        self.assertIn("sha256sum -c", text)

    def test_canonical_sources_checked_against_patch(self):
        text = SCRIPT.read_text()
        self.assertIn("fte4800.c vendor-engine.c vendor-engine.h", text)
        self.assertIn("differs from canonical source", text)

    def test_libfprint_build_has_cpp_and_udev_pkgconfig(self):
        text = SCRIPT.read_text().split("build_libfprint() {", 1)[1]
        self.assertIn("gcc gcc-c++ meson", text)
        self.assertIn('"pkgconfig(udev)"', text)

    def test_paths_consistent(self):
        script = SCRIPT.read_text()
        dropin = (BAZZITE / "00-fte4800.conf").read_text()
        libdir = "/usr/local/lib/focaltech-fte4800"
        self.assertIn("PREFIX=/usr/local", script)
        self.assertIn(f"{libdir}/lib/libfprint-2.so.2.0.0:", dropin)
        self.assertIn(f"FTE4800_ENGINE_DLL={libdir}/ftWbioEngineAdapter.dll", dropin)
        # LD_LIBRARY_PATH is ignored for SELinux-confined services (AT_SECURE).
        self.assertNotIn("LD_LIBRARY_PATH", dropin.split("[Service]", 1)[1])
        for unit in ("fte4800-kmod.service", "fte4800-kmod-rebuild.service"):
            self.assertIn("ExecStart=/usr/local/sbin/fte4800-bazzite", (BAZZITE / unit).read_text())
        self.assertIn("BINPATH=${PREFIX}/sbin/fte4800-bazzite", script)

    def test_selinux_policy_matches_device_node(self):
        cil = (BAZZITE / "fte4800.cil").read_text()
        rules = (ROOT / "install" / "70-focal-spi.rules").read_text()
        node = re.search(r'KERNEL=="([^"]+)"', rules).group(1)
        self.assertIn(f'(filecon "/dev/{node}" char', cil)
        self.assertIn("(allow fprintd_t fte4800_device_t", cil)
        self.assertEqual(cil.count("("), cil.count(")"))

    def test_module_built_from_tracked_sources(self):
        text = SCRIPT.read_text()
        self.assertIn("focal_spi.c /src/Makefile /src/protocol", text)
        self.assertIn("sign-file", text)

    def test_module_context_is_narrow_and_applied_after_policy_install(self):
        cil = (BAZZITE / "fte4800.cil").read_text()
        pattern = re.search(r'\(filecon "([^"]+)" file \(system_u object_r modules_object_t ', cil).group(1)
        self.assertIsNotNone(re.fullmatch(pattern, "/var/lib/focaltech-fte4800/kmod/7.3.9/focal_spi.ko"))
        for path in (
            "/var/lib/focaltech-fte4800/kmod/7.3.9/other.ko",
            "/var/lib/focaltech-fte4800/kmod/focal_spi.ko",
            "/var/lib/focaltech-fte4800/kmod/7.3.9/nested/focal_spi.ko",
            "/var/lib/focaltech-fte4800/kmod/7.3.9/focal_spi.ko.bak",
            "/var/lib/other/kmod/7.3.9/focal_spi.ko",
        ):
            self.assertIsNone(re.fullmatch(pattern, path), path)
        self.assertNotRegex(cil, r'\(allow[^\n]*module_load')
        script = SCRIPT.read_text()
        install = script.split("install_system_files() {", 1)[1].split("cmd_load() {", 1)[0]
        self.assertLess(install.index('semodule -i "${b}/fte4800.cil"'),
                        install.index('restorecon -RF "${STATE}/kmod"'))
        self.assertIn('restorecon -RF "${STATE}"', script.split("build_kmod() {", 1)[1].split("build_libfprint() {", 1)[0])


if __name__ == "__main__":
    unittest.main()
