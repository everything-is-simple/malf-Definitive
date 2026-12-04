"""逐段比对两个产物文件是否逐字节相同（可续比）。

用途：验证并行（--workers N）产物与顺序基线产物完全一致。
每段同时读两个文件各算 SHA256；所有段哈希全等 ⇔ 两个文件逐字节相同。
逐段落日志（flush），中断后用 --start-chunk 从未完成的段续比。

用法：
    python lab/compare_products_chunked.py <file_a> <file_b> \
        [--chunk-gb 4] [--start-chunk 0] [--log <path>]

段序号从 0 起；--start-chunk N 表示跳过前 N 段（已确认相同的段）。
"""
import argparse
import hashlib
import os
import sys
import time

BLOCK = 8 * 1024 * 1024


def hash_range(path, offset, length):
    digest = hashlib.sha256()
    remaining = length
    with open(path, "rb") as handle:
        handle.seek(offset)
        while remaining > 0:
            block = handle.read(min(BLOCK, remaining))
            if not block:
                break
            digest.update(block)
            remaining -= len(block)
    return digest.hexdigest(), length - remaining


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file_a")
    parser.add_argument("file_b")
    parser.add_argument("--chunk-gb", type=float, default=4.0)
    parser.add_argument("--start-chunk", type=int, default=0)
    parser.add_argument("--log", default=None)
    args = parser.parse_args()

    size_a = os.path.getsize(args.file_a)
    size_b = os.path.getsize(args.file_b)
    log = open(args.log, "a", encoding="utf-8") if args.log else sys.stdout

    def emit(text):
        log.write(text + "\n")
        log.flush()

    emit("size_a=%d size_b=%d equal_size=%s" % (size_a, size_b, size_a == size_b))
    if size_a != size_b:
        emit("VERDICT=MISMATCH (size differs)")
        return 1

    chunk = int(args.chunk_gb * 1024 ** 3)
    total_chunks = (size_a + chunk - 1) // chunk
    emit("chunk_bytes=%d total_chunks=%d start_chunk=%d" % (chunk, total_chunks, args.start_chunk))

    mismatches = 0
    started = time.time()
    for index in range(args.start_chunk, total_chunks):
        offset = index * chunk
        length = min(chunk, size_a - offset)
        hash_a, read_a = hash_range(args.file_a, offset, length)
        hash_b, read_b = hash_range(args.file_b, offset, length)
        same = (hash_a == hash_b) and (read_a == length) and (read_b == length)
        if not same:
            mismatches += 1
        emit("chunk=%d offset=%d bytes=%d read_a=%d read_b=%d same=%s elapsed=%.1fs"
             % (index, offset, length, read_a, read_b, same, time.time() - started))
    emit("VERDICT=%s mismatched_chunks=%d chunks_compared=%d"
         % ("IDENTICAL" if mismatches == 0 else "MISMATCH", mismatches,
            total_chunks - args.start_chunk))
    return 0 if mismatches == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
