from __future__ import annotations

import argparse
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Union

from openpyxl import load_workbook


CANONICAL_RANK_ORDER = ["DT", "GD", "RD", "ED", "DD", "SDD", "CDD", "PM", "IM"]


@dataclass
class SalesIncentiveRule:
    required_rank: str
    range_text: str
    lower: Optional[float]
    lower_inclusive: bool
    upper: Optional[float]
    upper_inclusive: bool
    payout_raw: Union[str, float, int]


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", "", str(text).strip().upper())


def parse_small_korean_number(chunk: str) -> Optional[float]:
    s = chunk.strip()
    if not s:
        return 0.0
    if re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s)

    total = 0
    remaining = s
    matched = False

    for unit, scale in (("천", 1000), ("백", 100), ("십", 10)):
        m = re.search(rf"(\d+)?{unit}", remaining)
        if m:
            n = int(m.group(1)) if m.group(1) else 1
            total += n * scale
            remaining = remaining.replace(m.group(0), "", 1)
            matched = True

    if remaining:
        if re.fullmatch(r"\d+", remaining):
            total += int(remaining)
            matched = True
        else:
            return None

    if not matched:
        return None
    return float(total)


def parse_korean_money_token(token: str) -> Optional[float]:
    s = token.strip()
    if not s:
        return None

    total = 0.0
    rest = s

    if "억" in rest:
        eok_part, rest = rest.split("억", 1)
        eok_val = parse_small_korean_number(eok_part) if eok_part else 1.0
        if eok_val is None:
            return None
        total += eok_val * 100_000_000

    if "만" in rest:
        man_part, rest = rest.split("만", 1)
        man_val = parse_small_korean_number(man_part) if man_part else 1.0
        if man_val is None:
            return None
        total += man_val * 10_000

    if rest:
        if re.fullmatch(r"\d+(?:\.\d+)?", rest):
            total += float(rest)
        else:
            return None

    if total == 0 and re.fullmatch(r"\d+(?:\.\d+)?", s):
        return float(s)
    return total if total > 0 else None


def parse_money_value(text: Union[str, float, int, None]) -> Optional[float]:
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return float(text)

    s = str(text).replace(",", "").replace("원", "")
    s = s.strip()
    if not s:
        return None

    compact = re.sub(r"\s+", "", s)
    token_match = re.search(r"[\d\.천백십억만]+", compact)
    if token_match:
        parsed_token = parse_korean_money_token(token_match.group(0))
        if parsed_token is not None:
            return parsed_token

    total = 0.0

    m_eok = re.search(r"(\d+(?:\.\d+)?)억", compact)
    if m_eok:
        total += float(m_eok.group(1)) * 100_000_000

    m_man = re.search(r"(\d+(?:\.\d+)?)만", compact)
    if m_man:
        total += float(m_man.group(1)) * 10_000

    if total > 0:
        return total

    m_num = re.search(r"\d+(?:\.\d+)?", compact)
    if m_num:
        return float(m_num.group(0))

    return None


def format_won(value: float) -> str:
    return f"{int(round(value)):,}원"


def adjust_sales_nv_to_previous_upper_bound(current_rank: str, nv: float, rules: List[SalesIncentiveRule], order: List[str]) -> float:
    """
    매출 장려금 구간 공백(예: 400만~500만 사이)에 걸린 NV는
    현재 직급에서 적용 가능한 직전 구간의 상한으로 보정한다.
    """
    direct_hit = find_applicable_sales_incentive(current_rank, nv, rules, order)
    if direct_hit is not None:
        return nv

    candidate_rules = [r for r in rules if rank_ge(current_rank, r.required_rank, order)]
    previous_uppers = [r.upper for r in candidate_rules if r.upper is not None and r.upper <= nv]
    if not previous_uppers:
        return nv

    return float(max(previous_uppers))


def parse_rank_from_cell(cell_value: Union[str, None]) -> Optional[str]:
    if cell_value is None:
        return None
    s = normalize_text(str(cell_value))
    m = re.match(r"([A-Z]+)이상", s)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Z]+", s):
        return s
    return None


def parse_nv_range(range_text: str) -> Tuple[Optional[float], bool, Optional[float], bool]:
    s = normalize_text(range_text)
    lower: Optional[float] = None
    upper: Optional[float] = None
    lower_inc = True
    upper_inc = False

    if "~" in s:
        left, right = s.split("~", 1)

        if left:
            lower_val = parse_money_value(left)
            if lower_val is not None:
                lower = lower_val
                lower_inc = "초과" not in left

        if right:
            upper_val = parse_money_value(right)
            if upper_val is not None:
                upper = upper_val
                upper_inc = "이하" in right

        return lower, lower_inc, upper, upper_inc

    # fallback: single-sided expressions
    val = parse_money_value(s)
    if val is None:
        return None, True, None, False

    if any(k in s for k in ("이상", "초과")):
        return val, "초과" not in s, None, False

    if any(k in s for k in ("미만", "이하")):
        return None, True, val, "이하" in s

    return val, True, val, True


def is_in_range(value: float, lower: Optional[float], lower_inc: bool, upper: Optional[float], upper_inc: bool) -> bool:
    if lower is not None:
        if lower_inc and value < lower:
            return False
        if not lower_inc and value <= lower:
            return False

    if upper is not None:
        if upper_inc and value > upper:
            return False
        if not upper_inc and value >= upper:
            return False

    return True


def rank_index(rank: str, order: List[str]) -> int:
    try:
        return order.index(rank)
    except ValueError:
        return -1


def rank_ge(a: str, b: str, order: List[str]) -> bool:
    ai = rank_index(a, order)
    bi = rank_index(b, order)
    if ai == -1 or bi == -1:
        return False
    return ai >= bi


def parse_sales_payout(raw: Union[str, float, int]) -> str:
    if isinstance(raw, (int, float)):
        val = float(raw)
        if val <= 1:
            return f"{val * 100:.1f}%"
        return format_won(val)

    s = str(raw).strip()
    parsed = parse_money_value(s)
    if parsed is not None and any(unit in s for unit in ("억", "만", "원")):
        return format_won(parsed)
    return s


def calculate_sales_payout_amount(nv_input: float, raw: Union[str, float, int]) -> Optional[float]:
    if isinstance(raw, (int, float)):
        val = float(raw)
        if val <= 1:
            return nv_input * val
        return val

    s = str(raw).strip()
    parsed = parse_money_value(s)
    if parsed is not None and any(unit in s for unit in ("억", "만", "원")):
        return parsed
    return None


def load_sales_rules(path: Path) -> List[SalesIncentiveRule]:
    wb = load_workbook(path, data_only=True)
    ws = wb.active

    rules: List[SalesIncentiveRule] = []
    current_rank: Optional[str] = None

    for row in ws.iter_rows(min_row=2, values_only=True):
        rank_cell, range_cell, payout_cell = row[:3]

        parsed_rank = parse_rank_from_cell(rank_cell)
        if parsed_rank:
            current_rank = parsed_rank

        if current_rank is None or range_cell is None or payout_cell is None:
            continue

        lower, lower_inc, upper, upper_inc = parse_nv_range(str(range_cell))
        rules.append(
            SalesIncentiveRule(
                required_rank=current_rank,
                range_text=str(range_cell),
                lower=lower,
                lower_inclusive=lower_inc,
                upper=upper,
                upper_inclusive=upper_inc,
                payout_raw=payout_cell,
            )
        )

    return rules


def load_rank_reward_table(path: Path, key_col: str, value_cols: Tuple[str, str]) -> Dict[str, Dict[str, str]]:
    wb = load_workbook(path, data_only=True)
    ws = wb.active

    header = [str(c.value).strip() if c.value is not None else "" for c in ws[1]]
    col_index = {name: i for i, name in enumerate(header)}

    result: Dict[str, Dict[str, str]] = {}

    for row in ws.iter_rows(min_row=2, values_only=True):
        rank = row[col_index[key_col]] if key_col in col_index else None
        if rank is None:
            continue
        rank_text = normalize_text(str(rank))

        a = row[col_index[value_cols[0]]] if value_cols[0] in col_index else None
        b = row[col_index[value_cols[1]]] if value_cols[1] in col_index else None

        result[rank_text] = {
            value_cols[0]: "" if a is None else str(a),
            value_cols[1]: "" if b is None else str(b),
        }

    return result


def load_promotion_thresholds(path: Path) -> Dict[str, float]:
    wb = load_workbook(path, data_only=True)
    ws = wb.active

    header = [str(c.value).strip() if c.value is not None else "" for c in ws[1]]
    col_index = {name: i for i, name in enumerate(header)}

    if "직급" not in col_index or "소실적 NV" not in col_index:
        return {}

    result: Dict[str, float] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        rank = row[col_index["직급"]]
        nv_cell = row[col_index["소실적 NV"]]
        if rank is None or nv_cell is None:
            continue

        rank_text = normalize_text(str(rank))
        nv_value = parse_money_value(nv_cell)
        if nv_value is None:
            continue

        result[rank_text] = float(nv_value)

    return result


def build_rank_order(*rank_sources: List[str]) -> List[str]:
    ordered = []
    for r in CANONICAL_RANK_ORDER:
        if r not in ordered:
            ordered.append(r)

    for src in rank_sources:
        for r in src:
            if r not in ordered:
                ordered.append(r)

    return ordered


def build_min_nv_by_rank(sales_rules: List[SalesIncentiveRule]) -> Dict[str, float]:
    result: Dict[str, float] = {}
    for rule in sales_rules:
        if rule.lower is None:
            continue
        if rule.required_rank not in result or rule.lower < result[rule.required_rank]:
            result[rule.required_rank] = rule.lower
    return result


def find_applicable_sales_incentive(current_rank: str, nv: float, rules: List[SalesIncentiveRule], order: List[str]) -> Optional[SalesIncentiveRule]:
    matches = [
        rule
        for rule in rules
        if rank_ge(current_rank, rule.required_rank, order)
        and is_in_range(nv, rule.lower, rule.lower_inclusive, rule.upper, rule.upper_inclusive)
    ]
    if not matches:
        return None

    matches.sort(
        key=lambda r: (
            rank_index(r.required_rank, order),
            -1 if r.lower is None else r.lower,
        ),
        reverse=True,
    )
    return matches[0]


def decide_promotion_and_maintenance(current_rank: str, nv: float, min_nv_by_rank: Dict[str, float], order: List[str]) -> Dict[str, Optional[str]]:
    current_min = min_nv_by_rank.get(current_rank)

    maintain_status: Optional[str]
    if current_min is None:
        maintain_status = None
    else:
        maintain_status = "유지 가능" if nv >= current_min else "유지 미달"

    eligible = [r for r, min_nv in min_nv_by_rank.items() if nv >= min_nv]
    eligible.sort(key=lambda x: rank_index(x, order))
    highest_eligible = eligible[-1] if eligible else None

    promotion_target: Optional[str] = None
    demotion_target: Optional[str] = None
    if highest_eligible is not None:
        if rank_index(highest_eligible, order) > rank_index(current_rank, order):
            promotion_target = highest_eligible
    if current_min is not None and nv < current_min:
        current_idx = rank_index(current_rank, order)
        if current_idx > 0:
            demotion_target = order[current_idx - 1]

    return {
        "maintain_status": maintain_status,
        "promotion_target": promotion_target,
        "demotion_target": demotion_target,
        "highest_eligible": highest_eligible,
    }


def analyze(current_rank: str, nv: float, data_dir: Path) -> str:
    sales_file = data_dir / "매출 장려금.xlsx"
    promotion_file = data_dir / "승급기준.xlsx"
    rank_bonus_file = data_dir / "직급장려금.xlsx"
    congrats_file = data_dir / "직급 승급 축하금.xlsx"

    sales_rules = load_sales_rules(sales_file)
    promotion_thresholds = load_promotion_thresholds(promotion_file) if promotion_file.exists() else {}
    rank_bonus = load_rank_reward_table(rank_bonus_file, "직급", ("신규 승급", "직급 유지"))
    congrats = load_rank_reward_table(congrats_file, "직급", ("직급 승급", "직급 유지(1회 한함)"))

    rank_list_from_data = list(
        {r.required_rank for r in sales_rules}
        | set(promotion_thresholds.keys())
        | set(rank_bonus.keys())
        | set(congrats.keys())
    )
    order = build_rank_order(rank_list_from_data)

    current_rank = normalize_text(current_rank)
    if rank_index(current_rank, order) == -1:
        return f"오류: 알 수 없는 직급입니다. 입력값={current_rank}"

    min_nv_by_rank = promotion_thresholds if promotion_thresholds else build_min_nv_by_rank(sales_rules)
    decision = decide_promotion_and_maintenance(current_rank, nv, min_nv_by_rank, order)
    sales_nv = adjust_sales_nv_to_previous_upper_bound(current_rank, nv, sales_rules, order)
    sales_hit = find_applicable_sales_incentive(current_rank, sales_nv, sales_rules, order)

    lines: List[str] = []
    def append_if_not_empty(text: str) -> None:
        cleaned = text.strip()
        if cleaned and cleaned != "데이터 없음":
            lines.append(cleaned)

    lines.append("[정산 결과]")
    lines.append(f"- 현재 직급: {current_rank}")
    lines.append(f"- 입력 NV: {format_won(nv)}")
    if sales_nv != nv:
        lines.append(f"- 매출 장려금 계산 NV(구간 보정 적용): {format_won(sales_nv)}")

    maintain_status = decision["maintain_status"]
    promotion_target = decision["promotion_target"]
    demotion_target = decision["demotion_target"]
    highest_eligible = decision["highest_eligible"]

    if promotion_target:
        lines.append(f"- 승급 판정: 승급 가능 ({current_rank} -> {promotion_target})")
    elif demotion_target:
        lines.append(f"- 강등 판정: 강등 ({current_rank} -> {demotion_target})")
    else:
        if maintain_status is None:
            lines.append("- 승급/유지 판정: 현재 데이터에서 해당 직급의 기준 NV가 없어 정확 판정 불가")
            if highest_eligible:
                lines.append(f"- 참고: 입력 NV 기준 달성 가능한 최고 직급(데이터 기준) = {highest_eligible}")
        else:
            lines.append(f"- 유지 판정: {maintain_status}")
            if highest_eligible and rank_index(highest_eligible, order) == rank_index(current_rank, order):
                lines.append(f"- 승급 판정: 현재 직급 유지 구간")
            elif highest_eligible and rank_index(highest_eligible, order) < rank_index(current_rank, order):
                lines.append(f"- 승급 판정: 승급 대상 없음")

    lines.append("")
    lines.append("[보상 안내]")

    if sales_hit:
        payout = parse_sales_payout(sales_hit.payout_raw)
        payout_amount = calculate_sales_payout_amount(nv, sales_hit.payout_raw)
        amount_text = f", 예상 지급액: {format_won(payout_amount)}" if payout_amount is not None else ""
        lines.append(
            f"- 매출 장려금: 적용 (조건: {sales_hit.required_rank}이상, 구간: {sales_hit.range_text}, 지급: {payout}{amount_text})"
        )
    else:
        lines.append("- 매출 장려금: 적용 구간 없음")

    if promotion_target:
        rb = rank_bonus.get(promotion_target, {})
        cg = congrats.get(promotion_target, {})
        new_rank_bonus = rb.get("신규 승급", "")
        new_congrats = cg.get("직급 승급", "")

        if new_rank_bonus:
            append_if_not_empty(f"- 직급장려금(신규 승급/{promotion_target}): {new_rank_bonus}")
        if new_congrats:
            append_if_not_empty(f"- 직급 승급 축하금({promotion_target}): {new_congrats}")
    elif demotion_target:
        rb = rank_bonus.get(demotion_target, {})
        cg = congrats.get(demotion_target, {})
        keep_rank_bonus = rb.get("직급 유지", "")
        keep_congrats = cg.get("직급 유지(1회 한함)", "")
        if keep_rank_bonus:
            append_if_not_empty(f"- 직급장려금(강등 후 직급 유지/{demotion_target}): {keep_rank_bonus}")
        if keep_congrats:
            append_if_not_empty(f"- 직급 유지 축하금({demotion_target}, 1회 한함): {keep_congrats}")
    else:
        rb = rank_bonus.get(current_rank, {})
        cg = congrats.get(current_rank, {})
        keep_rank_bonus = rb.get("직급 유지", "")
        keep_congrats = cg.get("직급 유지(1회 한함)", "")

        if keep_rank_bonus:
            append_if_not_empty(f"- 직급장려금(직급 유지/{current_rank}): {keep_rank_bonus}")
        if keep_congrats:
            append_if_not_empty(f"- 직급 유지 축하금({current_rank}, 1회 한함): {keep_congrats}")

    lines.append("")
    lines.append("[승급 기준 NV 테이블]")
    for r in sorted(min_nv_by_rank.keys(), key=lambda x: rank_index(x, order)):
        lines.append(f"- {r}: {format_won(min_nv_by_rank[r])} 이상")

    if any(r not in min_nv_by_rank for r in order):
        missing = [r for r in order if r not in min_nv_by_rank]
        lines.append(f"- 참고: 기준 NV 미기재 직급 = {', '.join(missing)}")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="자동 정산 시스템 (직급/NV 기반)")
    parser.add_argument("--rank", help="현재 직급 (예: RD, ED, DD)")
    parser.add_argument("--nv", type=float, help="NV 숫자값 (원 단위 숫자)")
    parser.add_argument("--data-dir", default="DATA", help="엑셀 데이터 폴더 경로")
    args = parser.parse_args()

    rank = args.rank
    nv = args.nv

    if rank is None:
        rank = input("현재 직급을 입력하세요 (예: RD): ").strip()

    if nv is None:
        nv_text = input("현재 매출액 NV를 입력하세요 (예: 2500000 또는 250만): ").strip()
        parsed = parse_money_value(nv_text)
        if parsed is None:
            print("오류: NV를 숫자 또는 금액 형식으로 입력해주세요.")
            return
        nv = parsed

    data_dir = Path(args.data_dir)
    if not data_dir.exists():
        print(f"오류: 데이터 폴더를 찾을 수 없습니다. path={data_dir}")
        return

    result = analyze(rank, float(nv), data_dir)
    print(result)


if __name__ == "__main__":
    main()
