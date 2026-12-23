import json
import sys
from pathlib import Path
from book_paths import contained_path

WORKSPACE = Path(__file__).resolve().parents[1]
REGISTRY = WORKSPACE / "library" / "books.json"


def fail(message):
    print("FAIL:", message)
    return False


def ok(message):
    print("OK  :", message)


def validate_book(book_id):

    registry = json.loads(
        REGISTRY.read_text(encoding="utf-8-sig")
    )

    entry = next(
        (
            b for b in registry["books"]
            if b["book_id"] == book_id
        ),
        None
    )

    if entry is None:
        raise SystemExit(
            f"Registry 中不存在：{book_id}"
        )

    try:
        manifest_path = contained_path(WORKSPACE, entry["manifest"])
    except ValueError as error:
        return fail(str(error))

    if not manifest_path.exists():
        return fail("book.json 不存在")

    manifest = json.loads(
        manifest_path.read_text(encoding="utf-8-sig")
    )

    try:
        root = contained_path(WORKSPACE, manifest["root_path"])
        # Validate every declared path before reading any index; a forged path
        # must not cause the validator to inspect files outside this book.
        index_paths = {name: contained_path(root, relative)
                       for name, relative in manifest["indexes"].items()}
    except ValueError as error:
        return fail(str(error))

    success = True

    if root.exists():
        ok("Book 根目录存在")
    else:
        success = fail("Book 根目录不存在")

    for name, path in index_paths.items():

        if path.exists():
            ok(f"{name} 存在")
        else:
            success = fail(
                f"{name} 缺失：{manifest['indexes'][name]}"
            )

    if not success:
        return False

    page_index = json.loads(
        (
            index_paths["page_index"]
        ).read_text(encoding="utf-8-sig")
    )

    image_index = json.loads(
        (
            index_paths["image_index"]
        ).read_text(encoding="utf-8-sig")
    )

    printed = json.loads(
        (
            index_paths["printed_page_index"]
        ).read_text(encoding="utf-8-sig")
    )

    pages = len(page_index["pages"])
    images = len(image_index["images"])

    if pages == manifest["statistics"]["parsed_pages"]:
        ok(f"页面数量一致：{pages}")
    else:
        success = fail(
            f"页面数量不一致：{pages}"
        )

    if images == manifest["statistics"]["images"]:
        ok(f"图片数量一致：{images}")
    else:
        success = fail(
            f"图片数量不一致：{images}"
        )

    unresolved = [
        x for x in image_index["images"]
        if x.get("mapping_status") !=
        "located_in_layout"
    ]

    if not unresolved:
        ok("所有图片均已完成页面定位")
    else:
        success = fail(
            f"仍有 {len(unresolved)} 张图片未定位"
        )

    verified = printed["verification"][
        "pages_matching_dominant_offset"
    ]

    # The original producer already records this per-book validation target.
    # Missing/invalid metadata is unknown, never a successful 255-page default.
    expected = manifest.get("validation", {}).get("printed_page_ocr_verified")
    if type(expected) is not int or not 0 < expected <= pages:
        success = fail("缺少有效的本书印刷页码核验数量")
    elif type(verified) is int and verified == expected:
        ok(f"印刷页码映射验证：{verified}页")
    else:
        success = fail(
            f"印刷页码验证数量异常：{verified}"
        )

    print()

    if success:
        print(
            "RESULT: PASS — "
            f"{manifest['title']} "
            "符合 LocalMM-RAG V2 Book 标准"
        )
        return True

    print("RESULT: FAIL")
    return False


if __name__ == "__main__":

    if len(sys.argv) != 2:
        raise SystemExit(
            "用法：python validate_book.py <book_id>"
        )

    valid = validate_book(sys.argv[1])

    raise SystemExit(0 if valid else 1)
