#!/usr/bin/env python3
"""显式范围的布局/命名与默认 Doxygen 检查（块存在 + @brief/@param/@return 标签）。退出码 0/1/2/3 = PASS/违规/配置/缺工具。"""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
EXCLUDED = {"third_party", "vendor", "generated", "sdk", "platform", "middleware", ".git"}
FUNCTIONS = {"FunctionDecl", "CXXMethodDecl", "CXXConstructorDecl", "CXXDestructorDecl",
             "CXXConversionDecl"}


class ConfigError(Exception):
    pass


class MissingTool(Exception):
    pass


def parse_json(text):
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ConfigError(f"invalid JSON: {error}") from error


def run(args, **kwargs):
    return subprocess.run([str(a) for a in args], text=True, capture_output=True, check=False, **kwargs)


def tool(name, major):
    binary = shutil.which(name)
    if not binary:
        raise MissingTool(name)
    version = run([binary, "--version"])
    if version.returncode or not re.search(rf"version\s+{major}\.", version.stdout):
        raise ConfigError(f"{name}: expected LLVM major {major}: {version.stdout.strip()}")
    return binary


def files(root, patterns, suffixes):
    if not isinstance(patterns, list) or any(not isinstance(p, str) for p in patterns):
        raise ConfigError("file ranges must be arrays of relative globs")
    selected = set()
    for pattern in patterns:
        if Path(pattern).is_absolute() or ".." in Path(pattern).parts:
            raise ConfigError(f"range outside root: {pattern}")
        for path in root.glob(pattern):
            if not path.is_file():
                continue
            if not path.resolve().is_relative_to(root):
                raise ConfigError(f"symlink outside root: {path}")
            resolved = path.resolve().relative_to(root)
            if (set(path.relative_to(root).parts) | set(resolved.parts)) & EXCLUDED:
                raise ConfigError(f"excluded code selected: {path}")
            if path.suffix not in suffixes:
                raise ConfigError(f"wrong language range: {path}")
            selected.add(path.resolve())
    return sorted(selected)


def compile_entries(root, database, sources):
    if database.name != "compile_commands.json":
        raise ConfigError("compile database must be named compile_commands.json")
    entries = parse_json(database.read_text())
    found = {}
    for entry in entries:
        directory = Path(entry["directory"])
        if not directory.is_absolute():
            raise ConfigError("compile database directory must be absolute")
        path = (directory / entry["file"]).resolve()
        if path in sources:
            if path in found:
                raise ConfigError(f"ambiguous compile commands: {path}")
            args = entry.get("arguments") or shlex.split(entry["command"])
            if not args or not directory.is_dir():
                raise ConfigError(f"invalid compile command: {path}")
            found[path] = (directory, args)
    missing = set(sources) - found.keys()
    if missing:
        raise ConfigError("no compile command: " + ", ".join(str(p) for p in sorted(missing)))
    return found


def ast_args(args):
    # 沿用真实命令的语言、宏和 include；只剔除输出/依赖文件参数，不执行 shell。
    result = []
    skip = False
    for arg in args[1:]:
        if skip:
            skip = False
        elif arg in {"-o", "-MF", "-MT", "-MQ", "--serialize-diagnostics"}:
            skip = True
        elif arg not in {"-c", "-MD", "-MMD", "-MP"}:
            result.append(arg)
    return result + ["-fsyntax-only", "-Xclang", "-ast-dump=json"]


def comment_tags(full_comment):
    """返回 (有 @brief, @param 名称集合, 有 @return)。@short 等同 @brief，@returns/@retval 等同 @return。"""
    brief = False
    params = set()
    has_return = False
    stack = [full_comment]
    while stack:
        node = stack.pop()
        kind = node.get("kind")
        if kind == "BlockCommandComment":
            if node.get("name") in {"brief", "short"}:
                brief = True
            elif node.get("name") in {"return", "returns", "retval"}:
                has_return = True
        elif kind == "ParamCommandComment" and node.get("param"):
            params.add(node["param"])
        stack.extend(node.get("inner", []))
    return brief, params, has_return


def needs_return(node, scope=()):
    """构造/析构/转换函数与全局 ::main 不要求 @return；其余按 AST 函数类型的返回部分判断。"""
    if node.get("kind") in {"CXXConstructorDecl", "CXXDestructorDecl", "CXXConversionDecl"}:
        return False
    if node.get("kind") == "FunctionDecl" and node.get("name") == "main" and not scope:
        return False
    qual = node.get("type", {}).get("qualType", "").strip()
    depth = 0
    arrow = -1
    for idx in range(len(qual) - 1):
        ch = qual[idx]
        if ch in "([<":
            depth += 1
        elif ch in ")]>":
            depth = max(0, depth - 1)
        elif depth == 0 and qual[idx:idx + 2] == "->":
            arrow = idx
    if arrow != -1:
        result = qual[arrow + 2:].strip()
        return not re.fullmatch(r"(?:const\s+|volatile\s+)*void(?:\s+(?:const|volatile))*", result)
    # 返回函数指针/函数引用/成员函数指针（如 void (*())()、void (&())()、void (A::*())()）或 void* 不是 void 返回类型。
    match = re.match(r"^(?:const\s+|volatile\s+)*void\s*\(", qual)
    if not match:
        return True
    paren = 1
    pos = match.end()
    while pos < len(qual) and paren > 0:
        if qual[pos] == "(":
            paren += 1
        elif qual[pos] == ")":
            paren -= 1
        pos += 1
    return qual[pos:].lstrip().startswith("(")


def documented_functions(ast, directory, owned, translation_unit):
    records = []
    current_file = None

    def track(location):
        # Clang JSON 只在文件变化时打印 file，顺序为 loc、range.begin、range.end（含展开/拼写位置）。
        nonlocal current_file
        for sub in ("spellingLoc", "expansionLoc"):
            if sub in location:
                track(location[sub])
        if location.get("file"):
            current_file = (directory / location["file"]).resolve()

    def walk(node, scope=()):
        loc = node.get("loc", {})
        track(loc)
        path = current_file
        track(node.get("range", {}).get("begin", {}))
        track(node.get("range", {}).get("end", {}))
        kind = node.get("kind")
        children = node.get("inner", [])
        # 隐式模板实例化不是源码中的独立声明，只检查模板本体。
        if kind == "ClassTemplateSpecializationDecl" and not node.get("explicit"):
            return
        if kind == "FunctionTemplateDecl":
            docs = [c for c in children if c.get("kind") == "FullComment"]
            pattern = next((c for c in children if c.get("kind") in FUNCTIONS), None)
            for child in children:
                if child is pattern:
                    # 模板的文档块挂在 FunctionTemplateDecl 上，转交给模板本体判断。
                    if docs and not any(c.get("kind") == "FullComment" for c in child.get("inner", [])):
                        child = dict(child, inner=child.get("inner", []) + docs)
                    walk(child, scope)
                elif child.get("kind") not in FUNCTIONS:
                    walk(child, scope)
                # 其余函数节点是隐式实例化，跳过。
            return
        # 宏展开的声明不在此检查的证明范围内；人工审查。
        if (kind in FUNCTIONS and not node.get("isImplicit")
                and not node.get("explicitlyDeleted") and not node.get("explicitlyDefaulted")
                and "expansionLoc" not in loc and path in owned and "offset" in loc):
            key = node.get("mangledName") or ("scope", scope, node.get("name"),
                                              node.get("type", {}).get("qualType"))
            # 不同翻译单元的内部链接函数不是同一个接口，不能共享文档证明。
            if ((kind == "FunctionDecl" and node.get("storageClass") == "static")
                    or "_GLOBAL__N_" in str(key) or "<anon>" in scope):
                key = (translation_unit, key)
            doc = next((n for n in children if n.get("kind") == "FullComment"), None)
            param_names = [c.get("name", "") for c in children if c.get("kind") == "ParmVarDecl"]
            doc_info = comment_tags(doc) if doc is not None else None
            records.append((key, doc_info, param_names, needs_return(node, scope),
                            path, node.get("name"), loc.get("line", "?")))
        next_scope = scope
        if kind in {"NamespaceDecl", "CXXRecordDecl", "ClassTemplateDecl", "RecordDecl"}:
            next_scope = scope + (node.get("name") or "<anon>",)
        for child in children:
            walk(child, next_scope)
    walk(ast)
    return records


def check_docs(root, entries, owned, major):
    unseen = owned.difference(entries)
    records = []
    for path, (directory, args) in entries.items():
        compiler = tool("clang" if path.suffix == ".c" else "clang++", major)
        proc = run([compiler, "-H", *ast_args(args)], cwd=directory)
        if proc.returncode:
            raise ConfigError(f"DOC-AST failed for {path}:\n{proc.stderr}")
        records.extend(documented_functions(parse_json(proc.stdout), directory, owned, path))
        # 空头文件没有 AST 节点，按编译目录解析 Clang 的包含记录。
        for include in re.findall(r"^\.+ (.+)$", proc.stderr, re.MULTILINE):
            unseen.discard((directory / include).resolve())
    if unseen:
        raise ConfigError("DOC-001 headers not included by any TU: " + ", ".join(map(str, sorted(unseen))))
    # 按参数位置合并声明与定义处的具名参数：声明处已具名按其自身名字检查（兼容 C/C++ ABI 命名差异）；
    # 声明处省略形参名时回退到同位置其他声明的具名参数，防止头文件无名参数绕过 @param 检查。
    pos_params = {}
    for key, _doc_info, param_names, *_ in records:
        slot = pos_params.setdefault(key, {})
        for idx, pname in enumerate(param_names):
            if pname and idx not in slot:
                slot[idx] = pname
    evaluated = []
    for key, doc_info, param_names, req_ret, path, name, line in records:
        missing = None
        if doc_info is not None:
            brief, params, has_return = doc_info
            missing = [] if brief else ["@brief"]
            slot = pos_params.get(key, {})
            for idx, pname in enumerate(param_names):
                expected = pname or slot.get(idx, "")
                if expected and expected not in params:
                    missing.append(f"@param {expected}")
            if req_ret and not has_return:
                missing.append("@return")
        evaluated.append((key, missing, path, name, line))
    # 同一函数的声明与定义可跨 TU 合并：任一处文档块标签完整即通过。
    complete = {key for key, missing, *_ in evaluated if missing == []}
    documented = {key for key, missing, *_ in evaluated if missing is not None}
    problems = {}
    for key, missing, path, name, line in evaluated:
        if key in complete:
            continue
        rel = str(path.relative_to(root))
        if key not in documented:
            problems[key] = (rel, line, name, "missing Doxygen block")
        elif missing is not None and (key not in problems or len(missing) < problems[key][4]):
            problems[key] = (rel, line, name, "incomplete Doxygen: missing " + ", ".join(missing),
                             len(missing))
    for rel, line, name, message, *_ in sorted(problems.values(), key=lambda p: (p[0], str(p[1]))):
        print(f"DOC-001 {rel}:{line}: {message} for {name}")
    return bool(problems)


def verify_tidy(tidy, path, config):
    # 旧方案同时列新旧检查名以支持 LLVM 17..23；23 移除了 hicpp 别名。
    proc = run([tidy, "--verify-config", *config, path, "--", "-x", "c++"])
    output = proc.stdout + proc.stderr
    if not proc.returncode:
        return
    remainder = re.sub(r"[^\n]*warning: unknown check 'hicpp-signed-bitwise' \[-verify-config\]\n?",
                       "", output).strip()
    checks = run([tidy, "--list-checks", *config, path, "--", "-x", "c++"])
    if remainder or checks.returncode or "    bugprone-signed-bitwise\n" not in checks.stdout:
        raise ConfigError(output)
    print("CONFIG_COMPAT: removed hicpp-signed-bitwise alias; bugprone-signed-bitwise is enabled")


def check(root, manifest):
    if not isinstance(manifest, dict):
        raise ConfigError("manifest must be an object")
    allowed = {"version", "llvm_major", "style", "cpp", "cpp_headers", "c", "compile_commands",
               "doxygen", "doc_headers", "c_doc_only"}
    if set(manifest) - allowed or manifest.get("version") != 1:
        raise ConfigError("unknown manifest keys or version (expected 1)")
    doxygen = manifest.get("doxygen", True)
    if not isinstance(doxygen, bool):
        raise ConfigError("doxygen must be a boolean")
    major = manifest.get("llvm_major", 23)
    if not isinstance(major, int) or major < 17:
        raise ConfigError("llvm_major must be an integer >= 17")
    cpp = files(root, manifest.get("cpp", []), {".cpp", ".cc", ".cxx"})
    headers = files(root, manifest.get("cpp_headers", []), {".h", ".hpp", ".hh", ".hxx", ".ipp"})
    c_files = files(root, manifest.get("c", []), {".c", ".h"})
    doc_headers = files(root, manifest.get("doc_headers", []), {".h", ".hpp", ".hh", ".hxx", ".ipp"})
    if set(headers) & set(c_files):
        raise ConfigError("header selected for both C and C++ layout")
    doc_c = files(root, manifest.get("c_doc_only", []), {".c", ".h"})
    if set(doc_c).intersection(c_files + headers):
        raise ConfigError("c_doc_only overlaps c or cpp_headers")
    owned = set(cpp + headers + c_files + doc_c + doc_headers)
    sources = cpp + [p for p in c_files + doc_c if p.suffix == ".c"]
    if doxygen and owned and not sources:
        raise ConfigError("DOC-001 requires a translation unit including the selected headers")
    if not owned:
        print("PASS EMPTY: explicit ranges select no files; no tools invoked")
        return 0
    style = manifest.get("style", "project")
    if style == "project":
        format_style = "file"  # 从每个文件查找最近的项目配置。
        tidy_config = []
        for path in cpp + headers:
            for name in (".clang-format", ".clang-tidy"):
                if not any((p / name).is_file() for p in [path.parent, *path.parents]
                           if p == root or p.is_relative_to(root)):
                    raise ConfigError(f"missing project {name} for {path}")
    elif style in {"default-cpp", "readable-cpp"}:
        config = SKILL / "assets/cpp"
        if style == "readable-cpp":
            config /= style
        # 既有项目配置优先；显式风格仅作为无配置目录的 fallback。
        for path in cpp + headers:
            if any((p / name).exists() for p in [path.parent, *path.parents]
                   if p == root or p.is_relative_to(root)
                   for name in (".clang-format", ".clang-tidy")):
                raise ConfigError("project config exists: use style=project (no override)")
        format_style = f"file:{config / '.clang-format'}"
        tidy_config = [f"--config-file={config / '.clang-tidy'}"]
    else:
        raise ConfigError(f"unknown style: {style}")
    failed = False
    if cpp or headers:
        formatter = tool("clang-format", major)
        tidy = tool("clang-tidy", major) if cpp else None
        # 解析配置失败与代码排版不一致分开报告。
        for path in cpp + headers:
            validate = run([formatter, f"--style={format_style}", "--fallback-style=none",
                            f"--assume-filename={path}", "--dump-config"], cwd=root)
            if validate.returncode:
                raise ConfigError(validate.stderr)
        entries = compile_entries(root, root / manifest["compile_commands"], cpp) if cpp else {}
        if tidy:
            for path in cpp:
                verify_tidy(tidy, path, tidy_config)
        proc = run([formatter, f"--style={format_style}", "--fallback-style=none",
                    "--dry-run", "--Werror", *cpp, *headers], cwd=root)
        if proc.returncode:
            print("CPPF-001 layout:\n" + proc.stdout + proc.stderr)
            failed = True
        for path in cpp:
            proc = run([tidy, "--quiet", "--warnings-as-errors=*", *tidy_config,
                        "-p", (root / manifest["compile_commands"]).parent, path], cwd=root)
            output = proc.stdout + proc.stderr
            if "[clang-diagnostic-error]" in output or "Error while processing" in output:
                raise ConfigError(output)
            if proc.returncode:
                if not re.search(r"\[[a-z][a-z0-9]+-[a-z0-9_.-]+(?:,[^\]]+)?\]", output):
                    raise ConfigError(output)
                print("CPPF-002 clang-tidy:\n" + output)
                failed = True
    if c_files:
        # C 门禁不接受空参数（其原行为是全仓扫描）。.h 的语言由清单显式决定。
        formatter = tool("clang-format", major)
        tidy = tool("clang-tidy", major)
        for path in c_files:
            validate = run([formatter, "--style=file", f"--assume-filename={path}",
                            "--dump-config"], cwd=root)
            if validate.returncode:
                raise ConfigError(validate.stderr)
            verify_tidy(tidy, path, [])
        database = root / manifest["compile_commands"]
        compile_entries(root, database, [p for p in c_files if p.suffix == ".c"])
        proc = run(["sh", SKILL / "scripts/barrc/check.sh", *c_files], cwd=root,
                   env=dict(os.environ, BARRC_COMPILE_DB=str(database.parent)))
        output = proc.stdout + proc.stderr
        print(output, end="")
        if proc.returncode:
            if (proc.returncode != 1 or "[clang-diagnostic-error]" in output
                    or "Error while processing" in output):
                raise ConfigError("C gate configuration/tool failure")
            failed = True
    if doxygen:
        entries = compile_entries(root, root / manifest["compile_commands"], sources)
        failed |= check_docs(root, entries, owned, major)
        print("DOC-001: block and @brief/@param/@return presence checked; English/semantics require review")
    if not failed:
        print("PASS style gate")
    return int(failed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    try:
        return check(args.root.resolve(), parse_json(args.manifest.read_text()))
    except MissingTool as error:
        print(f"TOOL_MISSING: {error}", file=sys.stderr)
        return 3
    except (ConfigError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"CONFIG_ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
