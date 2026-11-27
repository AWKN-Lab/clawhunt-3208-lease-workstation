#!/usr/bin/env python3
"""变异自证：摘掉 before_flush 重叠监听器的注册，AC1 断言必须变红。

- A 相：原代码跑全量 pytest，期望 exit 0。
- B 相：复制整仓到临时目录，只删 src/overlap.py 末尾的
  event.listen(Session, "before_flush", _validate_new_links) 注册行
  （应用层防线随之消失；assign_workstation 服务入口仍有校验，但
  直接 ORM 插入不再被拦），用复制仓跑 tests/test_ac1_overlap.py，
  期望 exit != 0，且输出须含 "DID NOT RAISE"（目标断言
  pytest.raises(OverlapError) 未触发），证明失败来自目标断言，
  不是别的环节。
- C 相：原代码重跑全量 pytest，期望 exit 0。
- 全程不改仓库内的源文件：前后各算一次 src/overlap.py 的 SHA256
  并打印。
- 本脚本只打印结果；调用方把原始 stdout 存入 evidence/mutation-check-20261127.log。
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERLAP = os.path.join(ROOT, "src", "overlap.py")

MUTATED_BEFORE = """# 注册到 Session 类：所有会话共用同一道应用层防线。
event.listen(Session, "before_flush", _validate_new_links)"""
MUTATED_AFTER = """# 变异：监听器注册被摘掉（应用层防线消失）。"""


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def run(cmd: list[str], cwd: str) -> tuple[int, str]:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    return proc.returncode, proc.stdout + proc.stderr


def main() -> int:
    before = sha256(OVERLAP)
    print(f"overlap.py sha256 before: {before}")

    print("=== PHASE A: 原代码全量 pytest ===")
    code_a, out_a = run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT)
    print(out_a, end="")
    print(f"PHASE A exit={code_a}")

    print("=== PHASE B: 变异（摘掉 before_flush 监听器注册）跑 test_ac1_overlap.py ===")
    code_b, out_b = -1, ""
    with tempfile.TemporaryDirectory(prefix="3208-mutation-") as tmp:
        copy_root = os.path.join(tmp, "repo")
        shutil.copytree(
            ROOT,
            copy_root,
            ignore=shutil.ignore_patterns(
                ".venv", ".git", "__pycache__", ".pytest_cache", "evidence"
            ),
        )
        mutated = os.path.join(copy_root, "src", "overlap.py")
        with open(mutated, encoding="utf-8") as f:
            text = f.read()
        assert MUTATED_BEFORE in text, "变异目标行在复制仓里找不到，变异未生效"
        with open(mutated, "w", encoding="utf-8") as f:
            f.write(text.replace(MUTATED_BEFORE, MUTATED_AFTER))
        code_b, out_b = run(
            [sys.executable, "-m", "pytest", "tests/test_ac1_overlap.py", "-q"],
            cwd=copy_root,
        )
        print(out_b, end="")
        print(f"PHASE B exit={code_b}")

    after = sha256(OVERLAP)
    print(f"overlap.py sha256 after: {after}")
    print(f"overlap.py unchanged: {before == after}")
    target_failed = "DID NOT RAISE" in out_b
    print(f"target assertion failed (DID NOT RAISE in output): {target_failed}")

    print("=== PHASE C: 恢复原代码，全量 pytest ===")
    code_c, out_c = run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT)
    print(out_c, end="")
    print(f"PHASE C exit={code_c}")

    ok = (
        code_a == 0
        and code_b != 0
        and target_failed
        and code_c == 0
        and before == after
    )
    print(f"MUTATION CHECK: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
