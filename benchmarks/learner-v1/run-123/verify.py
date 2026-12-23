"""Recalculate the public 123 results and optionally compare locally held PDFs."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import statistics

HERE = Path(__file__).resolve().parent


def load(name):
    return json.loads((HERE / name).read_text(encoding="utf8"))


def check(condition, message):
    if not condition:
        raise ValueError(message)


def verify_pdf(path, record):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    check(path.stat().st_size == record["bytes"] and digest.hexdigest() == record["sha256"],
          record["key"] + " 文件大小或 SHA-256 不符")
    print(record["key"], "文件一致")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pdf-a", type=Path)
    parser.add_argument("--pdf-b", type=Path)
    parser.add_argument("--export", type=Path, help="另存逐轮 JSON，不覆盖现有文件")
    args = parser.parse_args()
    html = (HERE / "index.html").read_text(encoding="utf8")
    payload = json.loads(html.split('<script type="application/json" id="dataset">', 1)[1].split("</script>", 1)[0])
    rows = payload["rows"]
    books = load("books.json")
    check(payload["books"] == books, "教材信息不一致")
    for path, book in zip((args.pdf_a, args.pdf_b), books):
        if path:
            verify_pdf(path, book)
    questions = {}
    for file in sorted((HERE.parent / "questions").glob("*.json")):
        for group in load(file):
            for i, text in enumerate(group["q"], 1):
                key = group["id"] + "-" + str(i)
                check(key not in questions, "题号重复 " + key)
                questions[key] = text
    check(len(rows) == len(questions) == 200, "轮数变化")
    check({r["id"]: r["question"] for r in rows} == questions, "题面与原题册不同")
    check(sorted(x["sequence"] for x in rows) == list(range(1, 201)), "序号重复或缺项")
    attachments = {k: a["name"] for a in load("attachments.json") for k in a["used"]}
    check({r["id"]: r["upload"] for r in rows if r["upload"]} == attachments, "附件与题号不符")
    limits = {b["key"]: b["pages"] for b in books}
    for r in rows:
        check(all(code[0] in r["scope"] and 1 <= int(code[1:]) <= limits[code[0]]
                  for code in r["pages"]), "页码或范围错误 " + r["id"])
        check(bool(r.get("issue")) != bool(r["observed"]["fully_correct"][0]), "错题标记不一致")
    metrics = runpy.run_path(str(HERE.parent / "score.py"))["score"](rows)
    check(metrics == load("metrics.json"), "复算得分与原记录不同")
    passed = [r for r in rows if r["observed"]["fully_correct"][0]]
    groups = {k[:3] for k in questions}
    complete = sum(sum(r["id"][:3] == k for r in passed) == 5 for k in groups)
    print(f"完整答对 {len(passed)}/{len(rows)}，五轮完整 {complete}/{len(groups)}")
    for label, data in (("全部", rows), ("含在线调用", [r for r in rows if r["online"]]),
                        ("未调用在线服务", [r for r in rows if not r["online"]])):
        times = sorted(r["ms"] for r in data)
        print(f"{label} {len(data)} 轮，平均 {statistics.mean(times)/1000:.3f} 秒，"
              f"P90 {times[(len(times)*9-1)//10]/1000:.3f} 秒")
    print("逐项计数与指标表一致。程序只复算统计，不能独立裁定答案。")
    if args.export:
        with args.export.open("x", encoding="utf8") as out:
            json.dump(rows, out, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
