"""启动自检：静态扫描「未定义全局名」+ 路由表完整性校验。

背景：2026-12-24 标签接口 500 的根因是 `tags.py` 用了 `view_user` 却漏写 import，
Python 只有在请求真正执行到那一行时才抛 NameError —— 启动、导入模块都不会报错。
本模块用标准库 `symtable`（与 CPython 编译器同一套作用域规则）在**启动时**把这类问题
提前拦截：任何函数体内引用了「既不是局部/闭包变量、也不是模块级名字、也不是内置名」
的标识符，都会被判定为问题并让服务拒绝启动。

用法：
    python -m app.selfcheck          # 全量检查，打印报告；有问题退出码 1
    python -m app.selfcheck --quiet  # 只在有问题时输出

检查项：
1. static   —— 所有 .py 文件中的未定义全局名（漏 import、拼写错误、删除函数后残留调用）
2. import   —— app 包下所有模块可导入（语法/循环依赖问题在启动前暴露）
3. routes   —— 路由 endpoint 可调用、同 (方法, 路径) 不重复注册
"""
from __future__ import annotations

import builtins
import importlib
import logging
import symtable
import sys
from pathlib import Path

from app.config import PROJECT_DIR

logger = logging.getLogger("crm.selfcheck")

# 由解释器/框架注入、不会出现在模块符号表里的名字
_SPECIAL_NAMES = {
    "__file__", "__name__", "__doc__", "__package__", "__loader__", "__spec__",
    "__builtins__", "__debug__", "__annotations__", "__class__", "__dict__",
    "__module__", "__qualname__", "__path__", "__cached__",
}

_BUILTIN_NAMES = set(dir(builtins)) | _SPECIAL_NAMES


def _bound_names(table: symtable.SymbolTable) -> set[str]:
    """模块作用域里「绑定过」的名字：import、赋值、def/class、for/with 目标等。"""
    out = set()
    for sym in table.get_symbols():
        if sym.is_assigned() or sym.is_imported() or sym.is_namespace():
            out.add(sym.get_name())
    return out


def _walk(table: symtable.SymbolTable, bound: set[str], hits: list[dict], filename: str) -> None:
    """递归检查函数/类/推导式作用域里对全局名的引用。"""
    for sym in table.get_symbols():
        name = sym.get_name()
        if not (sym.is_global() and sym.is_referenced()):
            continue
        if name in bound or name in _BUILTIN_NAMES:
            continue
        hits.append({
            "kind": "static",
            "file": filename,
            "line": table.get_lineno(),
            "name": name,
            "scope": table.get_name(),
        })
    for child in table.get_children():
        _walk(child, bound, hits, filename)


def check_source(source: str, filename: str = "<memory>") -> list[dict]:
    """检查一段源码，返回问题列表（静态检查的可测试入口）。"""
    try:
        top = symtable.symtable(source, filename, "exec")
    except SyntaxError as exc:  # 语法错误单独归类
        return [{"kind": "syntax", "file": filename, "line": exc.lineno or 0,
                 "name": exc.msg, "scope": ""}]
    bound = _bound_names(top)
    hits: list[dict] = []
    _walk(top, bound, hits, filename)
    return hits


def check_file(path: Path) -> list[dict]:
    try:
        source = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return []
    return check_source(source, str(path.relative_to(PROJECT_DIR)))


def _py_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py") if "__pycache__" not in p.parts)


def check_package(root: Path | None = None) -> list[dict]:
    """静态检查 app/ 与 run.py；返回问题列表。"""
    root = root or PROJECT_DIR
    files = _py_files(root / "app")
    run_py = root / "run.py"
    if run_py.exists():
        files.append(run_py)
    issues: list[dict] = []
    for path in files:
        issues.extend(check_file(path))
    return issues


def check_imports(root: Path | None = None) -> list[dict]:
    """导入 app 包下所有模块，提前暴露语法错误与循环依赖。"""
    root = root or PROJECT_DIR
    issues: list[dict] = []
    for path in _py_files(root / "app"):
        rel = path.relative_to(root).with_suffix("")
        mod = ".".join(rel.parts)
        if mod.endswith(".__init__"):
            mod = mod[: -len(".__init__")]
        if mod in ("app.main", "app.selfcheck"):  # main 由启动入口负责；selfcheck 自身无需重复导入
            continue
        try:
            importlib.import_module(mod)
        except Exception as exc:  # noqa: BLE001 - 自检需要兜住所有导入错误
            issues.append({"kind": "import", "file": str(path.relative_to(root)),
                           "line": 0, "name": f"{type(exc).__name__}: {exc}", "scope": mod})
    return issues


def check_routes(app) -> list[dict]:
    """路由表完整性：endpoint 可调用、同 (method, path) 不重复。"""
    issues: list[dict] = []
    seen: dict[tuple[str, str], str] = {}
    for route in getattr(app, "routes", []):
        path = getattr(route, "path", None)
        methods = getattr(route, "methods", None) or set()
        endpoint = getattr(route, "endpoint", None)
        if path is None:
            continue
        name = getattr(endpoint, "__qualname__", str(endpoint))
        if endpoint is not None and not callable(endpoint):
            issues.append({"kind": "route", "file": "app/main.py", "line": 0,
                           "name": f"{path} endpoint 不可调用", "scope": name})
        for method in methods:
            key = (method, path)
            if key in seen:
                issues.append({"kind": "route", "file": "app/main.py", "line": 0,
                               "name": f"{method} {path} 重复注册（另见 {seen[key]}）", "scope": name})
            else:
                seen[key] = name
    return issues


def format_issues(issues: list[dict], limit: int = 40) -> str:
    lines = [f"共 {len(issues)} 个自检问题："]
    for it in issues[:limit]:
        loc = f"{it['file']}:{it['line']}" if it.get("line") else it["file"]
        scope = f"（{it['scope']}）" if it.get("scope") else ""
        lines.append(f"  [{it['kind']}] {loc} {scope} 未定义/不可用：{it['name']}")
    if len(issues) > limit:
        lines.append(f"  … 其余 {len(issues) - limit} 项省略")
    return "\n".join(lines)


def run(quiet: bool = False) -> list[dict]:
    """执行全部检查并返回问题列表；同时输出统计日志。"""
    issues: list[dict] = []
    issues.extend(check_package())
    issues.extend(check_imports())
    issues.extend(check_routes(_app_singleton()))
    if not quiet:
        logger.info("自检完成：%d 个问题", len(issues))
    return issues


def _app_singleton():
    """取当前已构建的 FastAPI 实例（供自检与启动流程复用）。"""
    from app.main import app  # 延迟导入，避免循环依赖

    return app


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    quiet = "--quiet" in (argv if argv is not None else sys.argv[1:])
    from app.database import init_db

    init_db()  # 确保数据库结构就绪（只读检查本身不需要，但保持与运行环境一致）
    issues = run(quiet=False)
    if issues:
        print(format_issues(issues), file=sys.stderr)
        return 1
    if not quiet:
        print("自检通过：无未定义全局名 / 导入正常 / 路由完整 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
