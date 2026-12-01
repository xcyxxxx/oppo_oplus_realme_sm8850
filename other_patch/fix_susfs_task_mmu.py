#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0
"""把 SUSFS 补丁误插进 __show_smap() 的 SUS_MAP 代码块搬回 show_smap()。

背景
----
cctv18 的 50_add_susfs_in_gki-android16-6.12.patch 是按「show_smap() 里
既有 struct vm_area_struct *vma = v; 又有 struct mem_size_stats mss = {};」
写的。Android 6.12 把这俩拆成了两个函数：

    static void __show_smap(struct seq_file *m,
                            const struct mem_size_stats *mss, bool rollup_mode)
    static int  show_smap(struct seq_file *m, void *v)   /* 里有 vma = v; mss = {}; */

于是 `patch -F 3` 模糊匹配时把这段

    #ifdef CONFIG_KSU_SUSFS_SUS_MAP
        if (vma->vm_file) {
            if (SUSFS_IS_INODE_SUS_MAP(file_inode(vma->vm_file)))
                return 0;
        }
    #endif

插进了 __show_smap()，那里既没有 vma（undeclared identifier），函数返回
类型又是 void（void function should not return a value）。

本脚本只做两件事：
  1. 在整个文件里找到这个代码块并删除（要求有且仅有一处）；
  2. 插到 show_smap() 里 struct mem_size_stats mss 声明之后。
已经在正确位置时脚本是幂等的（不动文件）。

用法
----
    python3 fix_susfs_task_mmu.py [fs/proc/task_mmu.c]

任何一步对不上都会以非 0 退出，让 CI 在“打补丁”阶段就红，而不是等到编译。
"""

import sys
import pathlib
import difflib

BLOCK = [
    "#ifdef CONFIG_KSU_SUSFS_SUS_MAP",
    "\tif (vma->vm_file) {",
    "\t\tif (SUSFS_IS_INODE_SUS_MAP(file_inode(vma->vm_file)))",
    "\t\t\treturn 0;",
    "\t}",
]


def find_block(lines):
    """返回代码块起始下标（含 #endif 共 6 行），找不到返回 None。"""
    hits = []
    want = [b.strip() for b in BLOCK]
    for i in range(len(lines) - 5):
        if lines[i].strip() != want[0]:
            continue
        if [l.strip() for l in lines[i + 1:i + 5]] != want[1:]:
            continue
        if not lines[i + 5].strip().startswith("#endif"):
            continue
        hits.append(i)
    if len(hits) > 1:
        raise SystemExit(
            "fix_susfs_task_mmu: 找到 %d 处 SUS_MAP 代码块，预期 1 处，放弃修改" % len(hits)
        )
    return hits[0] if hits else None


def find_show_smap(lines):
    for i, line in enumerate(lines):
        if line.startswith("static int show_smap("):
            return i
    raise SystemExit("fix_susfs_task_mmu: 找不到 static int show_smap(...)，源码结构已变化")


def main():
    path = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "fs/proc/task_mmu.c")
    if not path.is_file():
        raise SystemExit("fix_susfs_task_mmu: %s 不存在" % path)

    original = path.read_text(encoding="utf-8", errors="surrogateescape").splitlines(keepends=True)
    lines = list(original)

    block_at = find_block(lines)
    if block_at is None:
        print("fix_susfs_task_mmu: 未找到 SUS_MAP 代码块（补丁可能没应用），跳过")
        return 0

    smap_at = find_show_smap(lines)
    if block_at > smap_at:
        print("fix_susfs_task_mmu: 代码块已在 show_smap() 内，无需修改")
        return 0

    # 1) 删除错位代码块（连同它后面的一行空行，避免留下双空行）
    del lines[block_at:block_at + 6]
    if block_at < len(lines) and lines[block_at].strip() == "":
        del lines[block_at]

    # 2) 在 show_smap() 的 mss 声明后重新插入
    smap_at = find_show_smap(lines)
    insert_at = None
    for i in range(smap_at, min(smap_at + 80, len(lines))):
        if "struct mem_size_stats mss" in lines[i]:
            insert_at = i + 1
            break
    if insert_at is None:
        raise SystemExit(
            "fix_susfs_task_mmu: show_smap() 里找不到 struct mem_size_stats mss 声明"
        )

    new_block = [l + "\n" for l in BLOCK] + ["#endif // #ifdef CONFIG_KSU_SUSFS_SUS_MAP\n"]
    lines[insert_at:insert_at] = new_block
    tail = insert_at + len(new_block)
    if tail < len(lines) and lines[tail].strip() != "":
        lines.insert(tail, "\n")

    path.write_text("".join(lines), encoding="utf-8", errors="surrogateescape")

    print("fix_susfs_task_mmu: 已把 SUS_MAP 代码块移入 show_smap()")
    for line in difflib.unified_diff(
        original, lines, fromfile=str(path) + " (patch 后)", tofile=str(path) + " (修正后)", n=3
    ):
        sys.stdout.write(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
