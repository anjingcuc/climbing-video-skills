# -*- coding: utf-8 -*-
"""write_principle.py — 校验原理草稿，落盘为 principle.json 与固定顺序的口播稿 script.json。

  python scripts/write_principle.py <草稿.json> --out-dir <项目>/narration

文案由智能体写；这个脚本只做三件事：
  1. 核引用：basis = book 时，每条 citations 的原文引文必须真的在缓存里那一页（page..page_to）上，
     书必须在书源清单里登记过且 license 有依据——这是「每条引用能回溯到书页」的机检；
  2. 对契约：用 contracts/principle.schema.json 校验整份原理，按 citations 生成 citation（来源串）；
  3. 组装口播稿：hook → step1 → step2 → zoom（有 coach.cue 才有）→ step3（有三步才有）→ principle，
     再用 contracts/script.schema.json 校验后落盘。
任何一步不过就不落盘。退出码：0 成功；2 草稿不合规、引用回溯不了、书没登记；3 引用的书还没建缓存。
校验要用 jsonschema。字段含义见 references/knowledge-schema.md。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterable

import book_cache as bc

CONTRACTS = Path(__file__).resolve().parent.parent / "contracts"
PRINCIPLE_SCHEMA = "principle.schema.json"
SCRIPT_SCHEMA = "script.schema.json"
PRINCIPLE_CONTRACT = "climbing_principle_v1"
SCRIPT_CONTRACT = "climbing_narration_script_v1"
FALLBACK_CITATION = "通用生物力学"
CAMERA_FIELDS = ("focus", "zoom", "focus_at")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="write_principle.py", description="校验原理草稿并落盘为 principle.json 与口播稿 script.json。")
    parser.add_argument("draft", help="智能体写好的原理草稿（JSON 对象）")
    parser.add_argument("--out-dir", required=True, help="产物目录，一般是项目里的 narration/")
    parser.add_argument("--books-dir", help="书源目录；缺省取环境变量 CLIMBING_WORKSPACE 下的 climbing-books/")
    parser.add_argument("--cache-dir", help="缓存目录；缺省是书源目录下的 extracted/")
    parser.add_argument("--catalog", help=f"书源清单；缺省用技能自带的 {bc.CATALOG_FILE.name}")
    return parser


def load_validator(filename: str):
    """取一份契约 schema 的校验器；schema 自己坏了也算用法错误。"""
    try:
        import jsonschema
    except ImportError as error:
        raise bc.BookError("校验契约需要 jsonschema：用装了 jsonschema 的 Python 运行（pip install jsonschema）。") from error
    try:
        schema = json.loads((CONTRACTS / filename).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise bc.BookError(f"读不到契约 {filename}：{error}") from error
    return jsonschema.validators.validator_for(schema)(schema)


def schema_errors(validator: Any, document: Any) -> list[str]:
    """把校验错误写成「字段路径: 说明」，按路径排序。"""
    errors = sorted(validator.iter_errors(document), key=lambda error: [str(part) for part in error.path])
    return [f"{'/'.join(str(part) for part in error.path) or '(根)'}: {error.message}" for error in errors]


def format_pages(numbers: Iterable[int]) -> str:
    """[2, 4] → p.2、p.4；[2, 3, 5] → p.2–3、p.5。"""
    ordered = sorted(set(numbers))
    parts: list[str] = []
    start = previous = ordered[0]
    for number in ordered[1:]:
        if number == previous + 1:
            previous = number
            continue
        parts.append(f"{start}–{previous}" if previous > start else str(start))
        start = previous = number
    parts.append(f"{start}–{previous}" if previous > start else str(start))
    return "p." + "、p.".join(parts)


def derive_citation(citations: list[dict[str, Any]], catalog: dict[str, Any]) -> str:
    """按引用生成 HUD 原理来源条用的来源串：每本书一个「《书名》p.页码」，多本书用「；」隔开。"""
    grouped: dict[str, list[int]] = {}
    for citation in citations:
        last = citation.get("page_to", citation["page"])
        grouped.setdefault(citation["book"], []).extend(range(citation["page"], last + 1))
    labels = []
    for book_id, numbers in grouped.items():
        entry = catalog["books"][book_id]
        labels.append(f"《{entry.get('title_zh') or entry['title']}》" + format_pages(numbers))
    return "；".join(labels)


def _well_formed(citation: dict[str, Any]) -> bool:
    """书 id 与页码的类型对不对；对不上的交给契约校验去报。"""
    page = citation.get("page")
    return isinstance(citation.get("book"), str) and isinstance(page, int) and not isinstance(page, bool)


def check_citation(index: int, citation: dict[str, Any], catalog: dict[str, Any], cache_dir: Path | None) -> None:
    """一条引用必须回到缓存里那一页的原文上。"""
    if cache_dir is None or not _well_formed(citation):
        return                          # 结构问题交给契约校验去报
    where = f"citations[{index}]"
    book_id, page = citation["book"], citation["page"]
    page_to = citation.get("page_to", page)
    try:
        bc.require_licensed(catalog, book_id)
        rows = bc.load_pages(cache_dir, book_id)
    except bc.BookError as error:
        raise bc.BookError(f"{where}：{error}", error.exit_code) from error
    by_page = {row["page"]: row for row in rows}
    for number in (page, page_to):
        if number not in by_page:
            raise bc.BookError(f"{where}：{book_id} 共 {len(rows)} 页，没有第 {number} 页。")
    if page_to < page:
        raise bc.BookError(f"{where}：page_to（{page_to}）小于 page（{page}）。")
    on_pages = " ".join(bc.normalize(by_page[number].get("text") or "") for number in range(page, page_to + 1))
    if bc.normalize(citation.get("quote") or "") not in on_pages:
        span = f"{page}–{page_to}" if page_to != page else str(page)
        raise bc.BookError(
            f"{where}：引文在 {book_id} 第 {span} 页上找不到——「{citation.get('quote')}」。\n"
            f"    引用要逐字照录那一页的原文，不改写、不拼接；翻页核对："
            f"python scripts/book_pages.py page --book {book_id} --pages {page}")


def build_script(principle: dict[str, Any]) -> dict[str, Any]:
    """固定顺序组装口播稿；镜头元数据只跟着步骤走。"""
    steps = principle["steps"]

    def step_cue(step: dict[str, Any], role: str) -> dict[str, Any]:
        cue = {"role": role, "text": step["d"]}
        for field in CAMERA_FIELDS:
            if step.get(field) is not None:
                cue[field] = step[field]
        return cue

    cues: list[dict[str, Any]] = [{"role": "hook", "text": principle["hook"]}]
    cues += [step_cue(step, f"step{index + 1}") for index, step in enumerate(steps[:2])]
    cue_text = (principle.get("coach") or {}).get("cue")
    if cue_text:
        cues.append({"role": "zoom", "text": cue_text})
    if len(steps) == 3:
        cues.append(step_cue(steps[2], "step3"))
    cues.append({"role": "principle", "text": principle["principle"]})
    return {
        "schema": SCRIPT_CONTRACT,
        "principle_id": principle["id"],
        "citation": principle["citation"],
        "cues": cues,
    }


def write_principle(draft: Any, out_dir: Path, catalog: dict[str, Any], cache_dir: Path | None) -> tuple[dict, dict]:
    """核引用 → 对契约 → 组装口播稿；全部通过才写文件，返回 (principle, script)。"""
    principle_validator = load_validator(PRINCIPLE_SCHEMA)
    script_validator = load_validator(SCRIPT_SCHEMA)
    if not isinstance(draft, dict):
        raise bc.BookError("原理草稿必须是一个 JSON 对象。")

    if draft.get("basis") == "general_biomechanics":
        derived = FALLBACK_CITATION                      # 兜底没有引用可核；带了书页由契约拒绝
    elif not isinstance(draft.get("citations"), list):
        derived = None                                  # 结构不全，交给契约校验去报
    else:
        citations = draft["citations"]
        for index, citation in enumerate(citations):
            if isinstance(citation, dict):
                check_citation(index, citation, catalog, cache_dir)
        derived = (derive_citation(citations, catalog)
                   if citations and all(_well_formed(citation) for citation in citations) else None)

    if derived is not None:
        if "citation" in draft and draft["citation"] != derived:
            raise bc.BookError(
                f"手写的 citation「{draft['citation']}」与按 citations 生成的「{derived}」对不上："
                "删掉它让脚本生成，或改成一致。")
        draft["citation"] = derived

    errors = schema_errors(principle_validator, draft)
    if errors:
        raise bc.BookError("原理草稿不符合 principle 契约：\n  - " + "\n  - ".join(errors))
    order = list(principle_validator.schema["properties"])
    principle = {key: draft[key] for key in order if key in draft}
    script = build_script(principle)
    errors = schema_errors(script_validator, script)
    if errors:
        raise bc.BookError("组装出的口播稿不符合 script 契约（这是脚本的错，请报给维护者）：\n  - "
                           + "\n  - ".join(errors), 1)
    out_dir.mkdir(parents=True, exist_ok=True)
    bc.write_text(out_dir / "principle.json", json.dumps(principle, ensure_ascii=False, indent=2) + "\n")
    bc.write_text(out_dir / "script.json", json.dumps(script, ensure_ascii=False, indent=2) + "\n")
    return principle, script


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = build_parser().parse_args(argv)
    try:
        draft_path = Path(args.draft)
        try:
            draft = json.loads(draft_path.read_text(encoding="utf-8"))
        except OSError as error:
            raise bc.BookError(f"读不到原理草稿 {draft_path}：{error}") from error
        except ValueError as error:
            raise bc.BookError(f"原理草稿 {draft_path} 不是合法 JSON：{error}") from error
        catalog = bc.load_catalog(args.catalog)
        cache_dir = None
        if not isinstance(draft, dict) or draft.get("basis") != "general_biomechanics":
            _books_dir, cache_dir = bc.resolve_dirs(args.books_dir, args.cache_dir)
        principle, script = write_principle(draft, Path(args.out_dir), catalog, cache_dir)
        count = len(principle["citations"])
        print(f"principle.json（{count} 条引用" + ("，均已回溯到缓存页" if count else "") + "）"
              f"与 script.json（{len(script['cues'])} 句）→ {args.out_dir}")
        return 0
    except bc.BookError as error:
        print(f"错误：{error}", file=sys.stderr)
        return error.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
