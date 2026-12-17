"""真实主机工程验收；所有变体在临时目录，不触碰固件与设备。"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills/embedded-engineering"
GATE = SKILL / "scripts/style_gate.py"
STYLE = SKILL / "assets/cpp/readable-cpp"


def run(*args, cwd=None, env=None):
    return subprocess.run([str(a) for a in args], cwd=cwd, env=env, capture_output=True,
                          text=True, check=False)


def put(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def configure(root):
    proc = run("cmake", "-S", root, "-B", root / "build", "-G", "Ninja",
               "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON")
    if proc.returncode:
        raise RuntimeError(proc.stdout + proc.stderr)


def make_mcu(root):
    # G474 风格的边界/命名工程；主机验证，不是 G474 HAL 或 MCU 运行证据。
    put(root, "board.ioc", "Mcu.Name=STM32G474RET6\n")
    for name in (".clang-format", ".clang-tidy"):
        (root / "cpp").mkdir(exist_ok=True)
        (root / "c").mkdir(exist_ok=True)
        shutil.copy(STYLE / name, root / "cpp" / name)
        shutil.copy(SKILL / "assets/barr-c" / name, root / "c" / name)
    shutil.copy(SKILL / "assets/cpp/abi/backlight.h", root / "c/backlight.h")
    shutil.copy(SKILL / "assets/cpp/abi/backlight.cpp", root / "cpp/backlight.cpp")
    shutil.copy(STYLE / "examples/brightness.hpp", root / "cpp/brightness.hpp")
    put(root, "cpp/test.cpp", '#include "brightness.hpp"\n\n'
        '/// @brief Exercise the owned C++ interface on the host. No hardware.\n'
        'void testBrightness()\n{\n    display_ui::Brightness brightness;\n'
        '    brightness.setLevel(0);\n}\n')
    put(root, "c/main.c", '#include "backlight.h"\n\n'
        '/** @brief Verify the C-to-C++ call on the host. Owns no resources. */\n'
        'int main(void)\n{\n    return (backlight_clamp(0U) == 0U) ? 0 : 1;\n}\n')
    put(root, "CMakeLists.txt", 'cmake_minimum_required(VERSION 3.20)\n'
        'project(g474_boundary LANGUAGES C CXX)\nset(CMAKE_CXX_STANDARD 17)\n'
        'add_executable(app c/main.c cpp/backlight.cpp cpp/test.cpp)\n'
        'target_include_directories(app PRIVATE c cpp)\n'
        'target_compile_options(app PRIVATE -Wall -Wextra -Werror)\n'
        'enable_testing()\nadd_test(NAME abi COMMAND app)\n')
    for path in [root / "c/main.c", root / "c/backlight.h", *root.glob("cpp/*.cpp"),
                 *root.glob("cpp/*.hpp")]:
        proc = run("clang-format", "-i", "--style=file", path)
        if proc.returncode:
            raise RuntimeError(proc.stderr)
    manifest = {"version": 1, "llvm_major": 23, "style": "project",
                "compile_commands": "build/compile_commands.json", "cpp": ["cpp/*.cpp"],
                "cpp_headers": ["cpp/*.hpp"], "c": ["c/*.c", "c/*.h"], "doxygen": True}
    put(root, "style-gate.json", json.dumps(manifest))
    configure(root)
    return manifest


@unittest.skipUnless(all(shutil.which(p) for p in ("cmake", "ninja", "clang-format", "clang-tidy",
                                                   "clang", "clang++", "gcc", "g++")),
                     "host LLVM/CMake toolchain unavailable")
class ReadableCppTest(unittest.TestCase):
    def gate(self, root):
        return run(sys.executable, GATE, "--root", root, "--manifest", root / "style-gate.json")

    def assert_ok(self, proc):
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_g474_mixed_abi_naming_documentation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_mcu(root)
            self.assert_ok(run("cmake", "--build", root / "build"))
            self.assert_ok(run("ctest", "--test-dir", root / "build", "--output-on-failure"))
            self.assert_ok(self.gate(root))
            # 两种语言独立包含同一 ABI 头。
            for compiler, lang in (("gcc", "c"), ("g++", "c++")):
                self.assert_ok(run(compiler, "-x", lang, "-fsyntax-only", root / "c/backlight.h"))
            self.assert_ok(run("g++", "-x", "c++", "-fsyntax-only", root / "cpp/brightness.hpp"))
            path = root / "cpp/brightness.hpp"
            original = path.read_text()
            path.write_text(original.replace("setLevel", "set_level"))
            caller = root / "cpp/test.cpp"
            caller_original = caller.read_text()
            caller.write_text(caller_original.replace("setLevel", "set_level"))
            proc = self.gate(root)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("[readability-identifier-naming,", proc.stdout)
            self.assertNotIn("DOC-001 cpp/", proc.stdout)
            caller.write_text(caller_original)
            path.write_text(original.replace("    /// @brief Set the requested level. Thread context only; owns no resources.\n", "")
                            .replace("    /// @param requestedLevel Desired percent; values above 100 are clamped.\n", ""))
            proc = self.gate(root)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("missing Doxygen block for setLevel", proc.stdout)
            self.assertNotIn("CPPF-002", proc.stdout)
            # 类级注释不能代替方法级；普通注释也不算 Doxygen。
            path.write_text(path.read_text().replace("class Brightness", "/// @brief A level.\nclass Brightness")
                            .replace("    void setLevel", "    // Ordinary comment is not Doxygen.\n    void setLevel"))
            self.assertIn("missing Doxygen block for setLevel", self.gate(root).stdout)

    def test_main_header_include_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_mcu(root)
            put(root, "cpp/other.hpp", "#pragma once\n")
            put(root, "cpp/include_order.hpp", "#pragma once\n")
            put(root, "cpp/include_order.cpp",
                '#include "other.hpp"\n#include "include_order.hpp"\n\n'
                '/// @brief Return a fixed value for the include-order fixture.\n'
                '/// @return Always 0.\n'
                'int includeOrderValue()\n{\n    return 0;\n}\n')
            cmake = root / "CMakeLists.txt"
            cmake.write_text(cmake.read_text().replace("cpp/test.cpp)",
                                                     "cpp/test.cpp cpp/include_order.cpp)"))
            configure(root)
            proc = self.gate(root)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("CPPF-001", proc.stdout)
            put(root, "cpp/include_order.cpp",
                '#include "include_order.hpp"\n#include "other.hpp"\n\n'
                '/// @brief Return a fixed value for the include-order fixture.\n'
                '/// @return Always 0.\n'
                'int includeOrderValue()\n{\n    return 0;\n}\n')
            self.assert_ok(self.gate(root))

    def test_layout_negative_and_project_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = make_mcu(root)
            shutil.copy(STYLE / "examples/bad_brightness.hpp", root / "cpp/brightness.hpp")
            # 使用反例的调用名，使失败不来自 C++ 语法/符号。
            path = root / "cpp/test.cpp"
            path.write_text(path.read_text().replace("setLevel", "set_level"))
            proc = self.gate(root)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("CPPF-001", proc.stdout)
            self.assertIn("[readability-identifier-naming,", proc.stdout)
            manifest["style"] = "readable-cpp"
            put(root, "style-gate.json", json.dumps(manifest))
            proc = self.gate(root)
            self.assertEqual(proc.returncode, 2, proc.stdout + proc.stderr)
            self.assertIn("project config exists", proc.stderr)

    def test_rk3588_project_style_no_mcu_constraints(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            put(root, ".clang-format", "BasedOnStyle: LLVM\nIndentWidth: 2\n")
            put(root, ".clang-tidy", "Checks: '-*,readability-identifier-naming'\n"
                "CheckOptions:\n  readability-identifier-naming.FunctionCase: lower_case\n")
            put(root, "main.cxx", '#include <linux/can.h>\n#include <linux/can/raw.h>\n'
                '#include <sys/epoll.h>\n#include <sys/socket.h>\n#include <unistd.h>\n'
                '#include <stdexcept>\n#include <typeinfo>\n'
                '/// @brief Return a fixed value for the host test.\n'
                '/// @return Always 0.\n'
                'int project_function() { return 0; }\n'
                '/// @brief Exercise the SocketCAN/epoll host path.\n'
                'int main() {\n  try { throw std::runtime_error("host"); }\n'
                '  catch (const std::exception& error) { (void)typeid(error); }\n'
                '  const int socket_fd = socket(PF_CAN, SOCK_RAW, CAN_RAW);\n'
                '  if (socket_fd < 0) { return 1; }\n'
                '  const int epoll_fd = epoll_create1(EPOLL_CLOEXEC);\n'
                '  close(socket_fd);\n'
                '  if (epoll_fd < 0) { return 1; }\n  close(epoll_fd);\n'
                '  return project_function();\n}\n')
            self.assert_ok(run("clang-format", "-i", root / "main.cxx"))
            put(root, "CMakeLists.txt", 'cmake_minimum_required(VERSION 3.20)\n'
                'project(rk3588_host LANGUAGES CXX)\nadd_executable(app main.cxx)\n'
                'enable_testing()\nadd_test(NAME posix COMMAND app)\n')
            put(root, "style-gate.json", json.dumps({"version": 1, "llvm_major": 23,
                "style": "project", "compile_commands": "build/compile_commands.json",
                "cpp": ["*.cxx"], "c": []}))
            configure(root)
            self.assert_ok(run("cmake", "--build", root / "build"))
            self.assert_ok(run("ctest", "--test-dir", root / "build", "--output-on-failure"))
            self.assert_ok(self.gate(root))
            proc = run(sys.executable, SKILL / "scripts/detect_profile.py", root)
            self.assert_ok(proc)
            report = json.loads(proc.stdout)
            self.assertEqual(report["suggested"], "linux-userspace")
            self.assertEqual(report["resource_tier"]["suggested"], "T3")
            commands = (root / "build/compile_commands.json").read_text()
            self.assertNotIn("-fno-exceptions", commands)
            self.assertNotIn("-fno-rtti", commands)
            self.assertNotIn("linker_discard", (root / "build/build.ninja").read_text())

    def test_documentation_only_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            put(root, "api.h", "#pragma once\n")
            manifest = {"version": 1, "doc_headers": ["api.h"], "compile_commands": "compile_commands.json"}
            put(root, "style-gate.json", json.dumps(manifest))
            self.assertEqual(self.gate(root).returncode, 2)
            manifest["c_doc_only"] = ["unit.c"]
            put(root, "style-gate.json", json.dumps(manifest))
            put(root, "compile_commands.json", json.dumps([
                {"directory": tmp, "file": "unit.c", "command": "clang -c unit.c"}]))
            source = put(root, "unit.c", "long value;\n")
            self.assertIn("api.h", self.gate(root).stderr)
            source.write_text('#include "api.h"\nlong value;\n')
            self.assert_ok(self.gate(root))
            source.write_text('#include "api.h"\nlong read_value(void) { return 0; }\n')
            self.assertEqual(self.gate(root).returncode, 1)
            manifest["c"] = ["unit.c"]
            put(root, "style-gate.json", json.dumps(manifest))
            self.assertIn("overlaps", self.gate(root).stderr)

    def test_special_members_and_runtime_const(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_mcu(root)
            path = root / "cpp/brightness.hpp"
            original = path.read_text()
            path.write_text(original + "\nstruct Token\n{\n    Token() = default;\n    ~Token() = default;\n"
                            "    Token(const Token&) = delete;\n    Token& operator=(const Token&) = delete;\n};\n")
            run("clang-format", "-i", path)
            self.assert_ok(self.gate(root))
            probe = put(root, "probe.cpp", "int readValue(int input) { const int localValue = input; "
                        "return localValue; }\n")
            proc = run("clang-tidy", "--config-file=" + str(STYLE / ".clang-tidy"), probe, "--")
            self.assert_ok(proc)
            probe.write_text("int readValue(int input) { return input ^ 2; }\n")
            proc = run("clang-tidy", "--config-file=" + str(STYLE / ".clang-tidy"), probe, "--")
            self.assertIn("bugprone-", proc.stdout)

    def test_barr_comments_and_line_numbers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            check = SKILL / "scripts/barrc/check.sh"
            shutil.copy(SKILL / "assets/barr-c/.clang-tidy", root)
            header = "/** @brief Read status register. */\n/** auto short\n * long exit() goto */\n"
            path = put(root, "probe.c", header + "int g_value; // register\n")
            missing_fmt = run("sh", check, "probe.c", cwd=root)
            self.assertNotEqual(missing_fmt.returncode, 0, missing_fmt.stdout + missing_fmt.stderr)
            shutil.copy(SKILL / "assets/barr-c/.clang-format", root)
            self.assert_ok(run("sh", check, "probe.c", cwd=root))
            path.write_text(header + "register int x;\nlong y;\nlong z; // barr-c:allow\n")
            self.assert_ok(run("clang-format", "-i", "--style=file", path, cwd=root))
            proc = run("sh", check, "probe.c", cwd=root)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("probe.c:4:", proc.stdout)
            self.assertIn("probe.c:5:", proc.stdout)
            self.assertNotIn("probe.c:6:", proc.stdout)

    def test_template_scope_fnptr_return_and_unnamed_param(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            put(root, "api.hpp",
                "#pragma once\n"
                "struct Alpha {\n"
                "    /// @brief Handle a value.\n"
                "    /// @param value Input.\n"
                "    template <class T> void handle(T value) { (void)value; }\n"
                "};\n"
                "struct Beta {\n"
                "    template <class T> void handle(T value) { (void)value; }\n"
                "};\n"
                "struct Runner {\n"
                "    /// @brief Run the runner.\n"
                "    int main() { return 0; }\n"
                "};\n"
                "/// @brief Return callback.\n"
                "void (*getHandler(void))(void);\n"
                "/// @brief Return callback reference.\n"
                "void (&getHandlerRef(void))(void);\n"
                "/// @brief Return member function pointer.\n"
                "void (Runner::*getMemberFn(void))(void);\n"
                "/// @brief Trailing void pointer.\n"
                "auto getRawPtr(void) -> void *;\n"
                "/// @brief Trailing pure void.\n"
                "auto doNothing(void) -> void;\n"
                "/// @brief Pure void.\n"
                "void plainVoid(void);\n"
                "/// @brief Pure void noexcept.\n"
                "void plainVoidNoexcept(void) noexcept(true);\n"
                "/// @brief Double the input.\n"
                "/// @return Doubled value.\n"
                "int doubleValue(int);\n")
            put(root, "unit.cpp",
                '#include "api.hpp"\n'
                "void plainVoid(void) {}\n"
                "void plainVoidNoexcept(void) noexcept(true) {}\n"
                "auto doNothing(void) -> void {}\n"
                "auto getRawPtr(void) -> void * { return nullptr; }\n"
                "void (*getHandler(void))(void) { return nullptr; }\n"
                "void (&getHandlerRef(void))(void) { return plainVoid; }\n"
                "void (Runner::*getMemberFn(void))(void) { return nullptr; }\n"
                "int doubleValue(int value) { return value * 2; }\n")
            put(root, "compile_commands.json", json.dumps([
                {"directory": tmp, "file": "unit.cpp", "command": "clang++ -std=c++17 -c unit.cpp"}]))
            put(root, "style-gate.json", json.dumps({
                "version": 1, "llvm_major": 23, "style": "project",
                "compile_commands": "compile_commands.json",
                "cpp": ["unit.cpp"], "doc_headers": ["api.hpp"], "doxygen": True,
            }))
            put(root, ".clang-format", "BasedOnStyle: LLVM\n")
            put(root, ".clang-tidy", "Checks: '-*,readability-identifier-naming'\n"
                "CheckOptions:\n  readability-identifier-naming.MacroDefinitionCase: UPPER_CASE\n")
            run("clang-format", "-i", root / "unit.cpp", cwd=root)
            proc = self.gate(root)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("missing Doxygen block for handle", proc.stdout)
            self.assertIn("missing @return for main", proc.stdout)
            self.assertIn("missing @return for getHandler", proc.stdout)
            self.assertIn("missing @return for getHandlerRef", proc.stdout)
            self.assertIn("missing @return for getMemberFn", proc.stdout)
            self.assertIn("missing @return for getRawPtr", proc.stdout)
            self.assertNotIn("doNothing", proc.stdout)
            self.assertNotIn("plainVoid", proc.stdout)
            self.assertNotIn("plainVoidNoexcept", proc.stdout)
            self.assertIn("missing @param value for doubleValue", proc.stdout)

    def test_doxygen_defaults_to_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = make_mcu(root)
            del manifest["doxygen"]
            put(root, "style-gate.json", json.dumps(manifest))
            path = root / "cpp/brightness.hpp"
            text = path.read_text()
            doc = ("    /// @brief Set the requested level. Thread context only; owns no resources.\n"
                   "    /// @param requestedLevel Desired percent; values above 100 are clamped.\n")
            self.assertIn(doc, text)
            path.write_text(text.replace(doc, ""))
            proc = self.gate(root)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("DOC-001 cpp/brightness.hpp", proc.stdout)
            self.assertIn("missing Doxygen block for setLevel", proc.stdout)
            path.write_text(text)
            c_main = root / "c/main.c"
            c_text = c_main.read_text()
            c_doc = "/** @brief Verify the C-to-C++ call on the host. Owns no resources. */\n"
            self.assertIn(c_doc, c_text)
            c_main.write_text(c_text.replace(c_doc, ""))
            proc = self.gate(root)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("DOC-001 c/main.c", proc.stdout)
            self.assertIn("missing Doxygen block for main", proc.stdout)
            manifest["doxygen"] = False
            put(root, "style-gate.json", json.dumps(manifest))
            self.assert_ok(self.gate(root))

    def test_internal_linkage_docs_do_not_cross_translation_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_mcu(root)
            for name, comment in (("first", "/// @brief Return a fixed level.\n/// @return Always 0."),
                                  ("second", "// Ordinary comment, not documentation.")):
                path = put(root, f"cpp/doc_{name}.cpp", f"{comment}\n"
                    "static int localValue() { return 0; }\nnamespace {\n"
                    f"{comment}\nint hiddenValue() {{ return 0; }}\n}}\n"
                    f"/// @brief Use both local helpers.\n/// @return Sum of both helpers.\n"
                    f"int {name}Value()\n"
                    "{ return localValue() + hiddenValue(); }\n")
                self.assert_ok(run("clang-format", "-i", path))
            path = root / "CMakeLists.txt"
            path.write_text(path.read_text().replace("cpp/test.cpp)",
                            "cpp/test.cpp cpp/doc_first.cpp cpp/doc_second.cpp)"))
            configure(root)
            proc = self.gate(root)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("DOC-001 cpp/doc_second.cpp", proc.stdout)
            self.assertIn("missing Doxygen block for localValue", proc.stdout)
            self.assertIn("missing Doxygen block for hiddenValue", proc.stdout)
            self.assertNotIn("CPPF-002", proc.stdout)

    def test_doxygen_tags_required(self):
        # 有文档块但缺 @brief、@param 或非 void 的 @return 均为 DOC-001；任一声明完整即可合并通过。
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make_mcu(root)
            cases = {
                "no_brief": "/// Plain text without tags.\n/// @param value Input.\n/// @return Echo.\n",
                "no_param": "/// @brief Echo the input.\n/// @return Echo.\n",
                "no_return": "/// @brief Echo the input.\n/// @param value Input.\n",
            }
            sources = []
            for name, doc in cases.items():
                path = put(root, f"cpp/tag_{name}.cpp",
                           f"{doc}int {name.split('_')[0]}{name.split('_')[1].title()}(int value)\n{{\n    return value;\n}}\n")
                sources.append(f"cpp/tag_{name}.cpp")
                self.assert_ok(run("clang-format", "-i", path))
            path = put(root, "cpp/tag_split.hpp", "#pragma once\n\n/// @brief Echo the input.\n"
                       "/// @param value Input.\n/// @return Echo.\nint splitValue(int value);\n")
            impl = put(root, "cpp/tag_split.cpp", '#include "tag_split.hpp"\n\n'
                       "int splitValue(int value)\n{\n    return value;\n}\n")
            for item in (path, impl):
                self.assert_ok(run("clang-format", "-i", item))
            cmake = root / "CMakeLists.txt"
            cmake.write_text(cmake.read_text().replace(
                "cpp/test.cpp)", "cpp/test.cpp " + " ".join(sources) + " cpp/tag_split.cpp)"))
            configure(root)
            proc = self.gate(root)
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("missing @brief for noBrief", proc.stdout)
            self.assertIn("missing @param value for noParam", proc.stdout)
            self.assertIn("missing @return for noReturn", proc.stdout)
            self.assertNotIn("splitValue", proc.stdout)
            self.assertNotIn("CPPF-002", proc.stdout)

    def test_empty_config_tool_and_database_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            put(root, "stray.cpp", "int WrongName() { return 0; }\n")
            manifest = {"version": 1, "cpp": [], "c": [], "style": "readable-cpp"}
            put(root, "style-gate.json", json.dumps(manifest))
            proc = run(sys.executable, GATE, "--root", root, "--manifest", root / "style-gate.json",
                       env=dict(os.environ, PATH=""))
            self.assert_ok(proc)
            self.assertIn("PASS EMPTY", proc.stdout)
            manifest.update(cpp=["*.cpp"], compile_commands="missing.json")
            put(root, "style-gate.json", json.dumps(manifest))
            proc = run(sys.executable, GATE, "--root", root, "--manifest", root / "style-gate.json",
                       env=dict(os.environ, PATH=""))
            self.assertEqual(proc.returncode, 3)
            self.assertIn("TOOL_MISSING", proc.stderr)
            proc = self.gate(root)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("CONFIG_ERROR", proc.stderr)
            put(root, ".clang-format", "ThisOptionDoesNotExist: true\n")
            put(root, ".clang-tidy", "Checks: '-*,readability-identifier-naming'\n")
            manifest["style"] = "project"
            put(root, "style-gate.json", json.dumps(manifest))
            proc = self.gate(root)
            self.assertEqual(proc.returncode, 2)
            self.assertIn("unknown key", proc.stderr)


class CppDetectionRegression(unittest.TestCase):
    def test_linux_suffixes_and_mixed_repository(self):
        for suffix in (".c", ".cpp", ".cc", ".cxx"):
            for include in ("sys/epoll.h", "linux/can.h", "linux/can/raw.h"):
                with self.subTest(suffix=suffix, include=include), tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    put(root, "app" + suffix, f"#include <{include}>\n")
                    proc = run(sys.executable, SKILL / "scripts/detect_profile.py", root)
                    report = json.loads(proc.stdout)
                    self.assertEqual(report["suggested"], "linux-userspace")
                    put(root, "firmware/startup_stm32g474.s", "")
                    put(root, "firmware/core_cm4.h", "")
                    report = json.loads(run(sys.executable, SKILL / "scripts/detect_profile.py", root).stdout)
                    self.assertIn("linux-userspace", {p["profile"] for p in report["candidates"]})


if __name__ == "__main__":
    unittest.main()
