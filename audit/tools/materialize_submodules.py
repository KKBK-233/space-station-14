"""把已递归检出的固定版本子模块展开进父仓库索引，并核验所有源码对象。"""

import json
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BASE = "c435c2bc489a46f2a22b9017e7b72cca4bca7f48"
AUDIT_BASE = "b9029379191726dab83d5e797d4c007bed0d4992"


def git(repo, *args):
    """使用参数数组执行 Git，避免路径或内容被 shell 解释。"""
    result = subprocess.run(
        ["git", "-C", str(repo), *args], check=True, stdout=subprocess.PIPE
    )
    return result.stdout


def tree(repo, revision):
    """读取树中的文件模式和 Git 对象哈希，保留符号链接与可执行位。"""
    records = []
    for row in git(repo, "ls-tree", "-rz", revision).split(b"\0"):
        if not row:
            continue
        metadata, name = row.split(b"\t", 1)
        mode, kind, oid = metadata.decode("ascii").split()
        records.append((name.decode("utf-8"), mode, kind, oid))
    return records


def main():
    """先记录原始版本，再展开索引；任何内容不一致立即停止，避免提交错误快照。"""
    head = git(ROOT, "rev-parse", "HEAD").decode().strip()
    if head != AUDIT_BASE:
        raise RuntimeError("必须从 audit-20261206 的原始审计提交运行")
    if git(ROOT, "diff", "--name-only", BASE, head).decode().splitlines() != ["AGENTS.md"]:
        raise RuntimeError("内容基线与原始审计提交存在意外差异")
    if git(ROOT, "diff", "--cached", "--name-only").strip():
        raise RuntimeError("索引必须干净")

    modules = []
    expected = {}

    def discover(repo, prefix, revision):
        records = tree(repo, revision)
        for name, mode, kind, oid in records:
            full = f"{prefix}/{name}" if prefix else name
            if kind != "commit":
                expected[full] = (mode, oid)
                continue
            child = ROOT / full
            if git(child, "rev-parse", "HEAD").decode().strip() != oid:
                raise RuntimeError(f"子模块版本不匹配: {full}")
            if git(child, "status", "--porcelain", "--untracked-files=no").strip():
                raise RuntimeError(f"子模块有未提交修改: {full}")
            modules.append({
                "path": full,
                "commit": oid,
                "tree": git(child, "rev-parse", "HEAD^{tree}").decode().strip(),
                "origin": git(child, "config", "--get", "remote.origin.url").decode().strip(),
            })
            discover(child, full, oid)

    discover(ROOT, "", head)

    # 只操作索引和对象库；不删除子模块工作区或其 Git 元数据。
    for module in modules:
        path, revision = module["path"], module["commit"]
        git(ROOT, "fetch", "--no-tags", "--depth", "1", "--no-write-fetch-head", str(ROOT / path), revision)
        git(ROOT, "update-index", "--force-remove", path)
        git(ROOT, "read-tree", f"--prefix={path}/", revision)

    actual = {}
    for row in git(ROOT, "ls-files", "--stage", "-z").split(b"\0"):
        if not row:
            continue
        metadata, name = row.split(b"\t", 1)
        mode, oid, stage = metadata.decode("ascii").split()
        if mode == "160000" or stage != "0":
            raise RuntimeError("展开后仍存在子模块指针或未合并条目")
        actual[name.decode("utf-8")] = (mode, oid)
    if actual != expected:
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        changed = sorted(p for p in expected.keys() & actual.keys() if expected[p] != actual[p])
        raise RuntimeError(json.dumps({"missing": missing[:10], "extra": extra[:10], "changed": changed[:10]}))

    manifest = {
        "purpose": "同一快照中的 SS14 内容、配套引擎和全部递归子模块，供交叉安全审计",
        "content_upstream_commit": BASE,
        "audit_parent_commit": head,
        "content_baseline_only_change": "AGENTS.md",
        "modules": modules,
        "verification": {
            "method": "逐路径比较 Git 文件模式与 blob 对象哈希，未修改任何原始源码文件",
            "source_file_count": len(expected),
            "remaining_gitlinks": 0,
            "all_source_blobs_and_modes_match": True,
        },
        "metadata_note": "原始 .gitmodules 作为来源记录保留；索引已无 gitlink，无需联网初始化子模块。此后新增的审计说明和复核材料不属于原始源码。",
    }
    output = ROOT / "audit" / "source-manifest.json"
    output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
