import hmac
import html
import inspect
import json
from datetime import date, datetime

import pandas as pd
import streamlit as st
from streamlit_gsheets import GSheetsConnection

st.set_page_config(
    page_title="카메라 세팅 기록지",
    page_icon="🚘",
    layout="wide",
)

st.markdown(
    """
<style>
.app-title{font-size:1.2rem;font-weight:700;line-height:1.5;margin:0 0 .6rem}
.sec{font-size:1.05rem;font-weight:700;line-height:1.4;margin:.5rem 0 .1rem}
.chips{display:flex;flex-wrap:wrap;gap:.2rem .9rem;font-size:.85rem;margin:.1rem 0 .3rem}
.chips b{font-weight:600}
.c-top{display:flex;justify-content:space-between;gap:.5rem;font-size:.8rem;opacity:.75}
.c-title{font-weight:600;line-height:1.4;margin:.15rem 0 .3rem}
[data-testid="stDivider"] hr{margin:.5rem 0 !important}
@media (max-width:640px){
  .block-container{padding:4.5rem .9rem 3rem !important}
}
</style>
""",
    unsafe_allow_html=True,
)

# =========================================================
# 기본 설정
# =========================================================
WORKSHEET_NAME = "logs"
BACKUP_WORKSHEET_NAME = "logs_backup"  # 직전 저장 '이전 상태' 스냅샷
TRASH_WORKSHEET_NAME = "logs_trash"  # 삭제한 기록 보관(복구 가능)

COLUMNS = [
    "id",
    "촬영일",
    "영상제목",
    "유튜브_링크",
    "경로_구간",
    "도로_환경",
    "카메라_모델",
    "해상도_프레임",
    "가변조리개",
    "셔터속도",
    "ISO_최소_최대",
    "노출_EV",
    "화이트밸런스",
    "컬러모드",
    "텍스쳐_조정",
    "노이즈_조정",
    "화각_FOV",
    "손떨림보정",
    "필터_마운트",
    "반사_대시보드",
    "오디오_BGM",
    "날씨",
    "시간대",
    "기온",
    "도로_상태",
    "창문_선팅",
    "특이사항",
    "화질_만족도",
    "아쉬웠던_점",
    "다음에_바꿔볼_설정",
    "등록일시",
]
TRASH_COLUMNS = COLUMNS + ["삭제일시"]

ROAD_ENV_OPTIONS = ["고속도로/도시고속", "도심/일반도로", "해안/교량", "야간/터널", "혼합"]
GLARE_OPTIONS = [
    "저반사 패브릭/무광 커버 사용",
    "기본 대시보드 (커버 미사용)",
    "전면유리 클리닝 직후",
]
AUDIO_OPTIONS = [
    "유튜브 오디오 보관함 BGM 위주 (엔진음 배제)",
    "주행 원음(앰비언트)만",
    "주행 원음(앰비언트) + BGM 믹스",
    "외장 마이크 녹음",
]
WEATHER_PILLS = ["맑음", "구름 조금", "흐림", "비", "안개", "눈"]
TIME_SLOT_PILLS = ["이른 아침", "아침", "낮", "해질녘", "야간", "터널 구간"]
SATISFACTION_PILLS = ["1점", "2점", "3점", "4점", "5점"]
DEFAULT_FILTER_MOUNT = "필터 없음 (전면 30% 틴팅 간섭 방지) / 실내 유리 마운트"

# Streamlit 버전에 따라 use_container_width / width="stretch" 중 맞는 쪽을 사용
_stretch_ok = all(
    "width" in inspect.signature(fn).parameters
    for fn in (st.button, st.dataframe, st.download_button)
)
STRETCH = {"width": "stretch"} if _stretch_ok else {"use_container_width": True}

def section(title: str) -> None:
    """모바일에서도 과하게 크지 않은 소제목"""
    st.markdown(f"<div class='sec'>{html.escape(title)}</div>", unsafe_allow_html=True)


PAGES = ["목록", "새기록", "수정", "통계", "백업"]


# =========================================================
# 입력 항목 정의 (새 기록 / 수정 화면이 같은 정의를 공유)
# =========================================================
def _text(label, ph="", default=""):
    return {"kind": "text", "label": label, "ph": ph, "default": default}


def _area(label, ph=""):
    return {"kind": "area", "label": label, "ph": ph, "default": ""}


def _select(label, options, default):
    return {"kind": "select", "label": label, "options": options, "default": default}


def _pill(label, options, default):
    return {"kind": "pill", "label": label, "options": options, "default": default}


FIELDS = {
    "영상제목": _text(
        "영상 제목 (영문/국문) *",
        "예: [4K 60fps] Seoul Gangbyeon Expressway POV Drive to Incheon",
    ),
    "촬영일": {"kind": "date", "label": "촬영일", "default": ""},
    "도로_환경": _select("주행 환경", ROAD_ENV_OPTIONS, ROAD_ENV_OPTIONS[0]),
    "유튜브_링크": _text("YouTube 동영상 링크", "예: https://youtu.be/..."),
    "경로_구간": _text("주행 경로 / 상세 구간", "예: 계양IC → 김포아라대교 → 올림픽대로"),
    "카메라_모델": _text("카메라 모델", default="DJI Osmo Action 6"),
    "해상도_프레임": _text("해상도 / 프레임", default="4K 60fps"),
    "가변조리개": _text("가변조리개", "예: f/2.0, Auto"),
    "셔터속도": _text("셔터 속도", "예: 1/120s, 1/240s, Auto", "1/60s"),
    "ISO_최소_최대": _text("ISO (고정 또는 최소~최대)", "예: 100-1600", "100-1600"),
    "노출_EV": _text("EV (노출 보정)", "예: -0.3, 0.0, +0.3"),
    "화이트밸런스": _text("화이트 밸런스 (WB)", "예: 5200K, Auto", "5200K"),
    "컬러모드": _text("컬러 모드 / 비트심도", default="보통 10-bit"),
    "화각_FOV": _text("화각 (FOV)", default="표준(왜곡보정)"),
    "손떨림보정": _text("손떨림 보정 (EIS)", default="RockSteady"),
    "텍스쳐_조정": _text("텍스쳐 (Texture)", "예: 0, -1, +1, Low, Standard"),
    "노이즈_조정": _text("노이즈 (Noise Reduction)", "예: 0, -1, +1, Low, High"),
    "필터_마운트": _text("필터 / 마운트 조건", default=DEFAULT_FILTER_MOUNT),
    "반사_대시보드": _select("대시보드 반사 억제", GLARE_OPTIONS, GLARE_OPTIONS[0]),
    "오디오_BGM": _select("오디오 / BGM 방향", AUDIO_OPTIONS, AUDIO_OPTIONS[0]),
    "날씨": _pill("날씨", WEATHER_PILLS, "맑음"),
    "시간대": _pill("시간대", TIME_SLOT_PILLS, "낮"),
    "기온": _text("기온", "예: 12°C"),
    "도로_상태": _text("도로 상태", "마른 노면, 젖음 등"),
    "창문_선팅": _text("창문 / 선팅", "선팅 30%, 닦음 등", "선팅 30%"),
    "특이사항": _area("특이사항", "터널 출구 과노출, 빛 반사, 앞차 간격 등 그날 있었던 일"),
    "화질_만족도": _pill("화질 만족도", SATISFACTION_PILLS, "4점"),
    "아쉬웠던_점": _area("아쉬웠던 점", "어두움, 흔들림, 눈부심 등"),
    "다음에_바꿔볼_설정": _area("다음에 바꿔볼 설정", "예: EV를 낮춰서 다시 해보기"),
}
FORM_COLS = [c for c in COLUMNS if c in FIELDS]

# (섹션 제목, [(열 비율, [항목들]), ...])
LAYOUT = [
    (
        "1. 영상 및 주행 기본 정보",
        [
            ([2, 1, 1], ["영상제목", "촬영일", "도로_환경"]),
            ([1], ["유튜브_링크"]),
            ([1], ["경로_구간"]),
        ],
    ),
    (
        "2. 카메라 세팅값 (실내 전면유리 뷰 기준)",
        [
            ([1, 1, 1], ["카메라_모델", "해상도_프레임", "가변조리개"]),
            ([1, 1, 1], ["셔터속도", "ISO_최소_최대", "노출_EV"]),
            ([1, 1, 1], ["화이트밸런스", "컬러모드", "화각_FOV"]),
            ([1, 1, 1], ["손떨림보정", "텍스쳐_조정", "노이즈_조정"]),
            ([1, 1, 1], ["필터_마운트", "반사_대시보드", "오디오_BGM"]),
        ],
    ),
    (
        "3. 그날의 환경",
        [
            ([1], ["날씨"]),
            ([1], ["시간대"]),
            ([1, 1, 1], ["기온", "도로_상태", "창문_선팅"]),
            ([1], ["특이사항"]),
        ],
    ),
    (
        "4. 결과 평가",
        [([1], ["화질_만족도"]), ([1], ["아쉬웠던_점"]), ([1], ["다음에_바꿔볼_설정"])],
    ),
]

# '이 세팅으로 새 기록 만들기' 때 복사해 올 카메라 세팅 항목
SETTING_COLS = [
    "카메라_모델",
    "해상도_프레임",
    "가변조리개",
    "셔터속도",
    "ISO_최소_최대",
    "노출_EV",
    "화이트밸런스",
    "컬러모드",
    "텍스쳐_조정",
    "노이즈_조정",
    "화각_FOV",
    "손떨림보정",
    "필터_마운트",
    "반사_대시보드",
    "오디오_BGM",
]
def label_of(col: str) -> str:
    if col in FIELDS:
        return FIELDS[col]["label"].replace(" *", "")
    return col


# =========================================================
# 공통 유틸
# =========================================================
def render_pill_selector(label, options, key, multi=False):
    """Streamlit 버전에 따라 st.pills 또는 st.segmented_control을 사용합니다."""
    mode = "multi" if multi else "single"
    if hasattr(st, "pills"):
        return st.pills(label, options=options, selection_mode=mode, key=key)
    if hasattr(st, "segmented_control"):
        return st.segmented_control(label, options=options, selection_mode=mode, key=key)
    if multi:
        return st.multiselect(label, options=options, key=key)
    return st.radio(label, options=options, horizontal=True, key=key)


def format_pill_value(val) -> str:
    if isinstance(val, list):
        return ", ".join(str(x) for x in val if x)
    return str(val) if val else ""


def clean_cell(v) -> str:
    """시트에서 읽은 값을 안전한 문자열로 바꿉니다. (빈 칸이 'nan'으로 저장되는 문제 방지)"""
    if v is None:
        return ""
    try:
        if pd.isna(v):
            return ""
    except (TypeError, ValueError):
        pass
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    s = str(v).strip()
    if s.lower() in ("nan", "none", "nat"):
        return ""
    return s


def format_ev(s: str) -> str:
    """구글 시트가 '+0.3'을 숫자 0.3으로 바꿔 돌려줘도 '+0.3'으로 보이게 합니다."""
    if not s:
        return s
    try:
        v = float(s)
    except ValueError:
        return s  # 'Auto' 같은 글자는 그대로
    if v == 0:
        return "0.0"
    txt = f"{abs(v):g}"
    if "." not in txt and "e" not in txt:
        txt += ".0"
    return ("+" if v > 0 else "-") + txt


def normalize_date(s: str) -> str:
    if not s:
        return ""
    try:
        return pd.to_datetime(s).strftime("%Y-%m-%d")
    except Exception:
        return s


def normalize_df(df, columns=None) -> pd.DataFrame:
    columns = columns or COLUMNS
    if df is None or df.empty:
        return pd.DataFrame(columns=columns)
    out = df.copy()
    for col in columns:
        if col not in out.columns:
            out[col] = ""
    out = out[columns]
    mapper = out.map if hasattr(out, "map") else out.applymap
    out = mapper(clean_cell)
    if "촬영일" in out.columns:
        out["촬영일"] = out["촬영일"].map(normalize_date)
    if "노출_EV" in out.columns:
        out["노출_EV"] = out["노출_EV"].map(format_ev)
    out = out[~(out == "").all(axis=1)]  # 완전히 빈 줄만 제거
    return out.reset_index(drop=True)


def score_series(df: pd.DataFrame) -> pd.Series:
    return pd.to_numeric(df["화질_만족도"].str.extract(r"(\d)")[0], errors="coerce")


def next_record_id(df: pd.DataFrame) -> str:
    nums = []
    for val in df["id"]:
        try:
            nums.append(int(str(val).split("-")[-1]))
        except ValueError:
            continue
    return f"LOG-{(max(nums) + 1) if nums else len(df) + 1:04d}"


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def require_password() -> None:
    expected_pw = st.secrets.get("app_password", "")
    if not expected_pw:
        return
    if "authenticated" not in st.session_state:
        st.session_state["authenticated"] = False
    if st.session_state["authenticated"]:
        return

    st.markdown("<div class='app-title'>🔒 카메라 세팅 기록지 잠금</div>", unsafe_allow_html=True)
    st.caption("외부 접속 보호를 위해 비밀번호를 입력하세요.")
    with st.form("auth_form"):
        entered_pw = st.text_input("비밀번호", type="password")
        submit_pw = st.form_submit_button("잠금 해제", type="primary")
    if submit_pw:
        if hmac.compare_digest(str(entered_pw), str(expected_pw)):
            st.session_state["authenticated"] = True
            st.rerun()
        else:
            st.error("비밀번호가 올바르지 않습니다.")
    st.stop()


# =========================================================
# 구글 시트 입출력 (안전 저장 로직)
#  - 읽기에 실패하면 '빈 데이터'로 간주하지 않고 중단합니다.
#  - 저장 직전에 시트를 다시 읽어서 그 위에 '추가/변경'만 합니다.
#  - 저장 전 상태를 logs_backup 에 남기고, 저장 후 건수를 검증합니다.
#  - 삭제한 기록은 logs_trash 로 이동합니다.
# =========================================================
def get_conn() -> GSheetsConnection:
    return st.connection("gsheets", type=GSheetsConnection)


def load_logs(fresh: bool = False) -> pd.DataFrame:
    raw = get_conn().read(worksheet=WORKSHEET_NAME, ttl=0 if fresh else 15)
    return normalize_df(raw)


def fresh_logs_for_write(expected_min_rows: int) -> pd.DataFrame:
    old = load_logs(fresh=True)
    if len(old) < expected_min_rows:
        raise RuntimeError(
            f"시트에서 읽은 기록 수({len(old)}건)가 화면 기준({expected_min_rows}건)보다 적어 "
            "안전을 위해 저장을 중단했습니다. 페이지를 새로고침(F5)한 뒤 다시 시도해 주세요."
        )
    return old


def commit_logs(old: pd.DataFrame, new: pd.DataFrame, expected_delta: int) -> None:
    if len(new) != len(old) + expected_delta:
        raise RuntimeError("저장할 기록 수가 예상과 달라 저장을 중단했습니다. (데이터는 그대로입니다)")

    conn = get_conn()
    if not old.empty:  # 비어 있는 상태로 기존 백업을 덮어쓰지 않습니다.
        try:
            conn.update(worksheet=BACKUP_WORKSHEET_NAME, data=old)
        except Exception:
            try:
                conn.create(worksheet=BACKUP_WORKSHEET_NAME, data=old)
            except Exception as e:
                raise RuntimeError(
                    "백업 시트에 이전 상태를 남기지 못해 저장을 중단했습니다. (데이터는 그대로입니다)"
                ) from e

    conn.update(worksheet=WORKSHEET_NAME, data=normalize_df(new))
    st.cache_data.clear()

    check = load_logs(fresh=True)
    if len(check) != len(new):
        raise RuntimeError(
            f"저장 후 확인에서 건수가 맞지 않습니다 (기대 {len(new)}건 / 시트 {len(check)}건). "
            "[백업]에서 백업 시트를 확인해 주세요."
        )


def add_record(values: dict, expected_min: int) -> str:
    old = fresh_logs_for_write(expected_min)
    rec = {c: values.get(c, "") for c in FORM_COLS}
    rec["id"] = next_record_id(old)
    rec["등록일시"] = now_str()
    new = pd.concat([old, pd.DataFrame([rec])[COLUMNS]], ignore_index=True)
    commit_logs(old, new, 1)
    return rec["id"]


def update_record(rid: str, changes: dict, expected_min: int) -> None:
    old = fresh_logs_for_write(expected_min)
    matches = old.index[old["id"] == rid]
    if len(matches) != 1:
        raise RuntimeError(f"시트에서 {rid} 기록을 찾지 못했습니다. 새로고침 후 다시 시도해 주세요.")
    new = old.copy()
    for col, (_, newv) in changes.items():  # 바뀐 항목만 갱신
        new.loc[matches[0], col] = newv
    commit_logs(old, new, 0)


def append_to_trash(conn, row_dict: dict) -> None:
    row = {c: row_dict.get(c, "") for c in COLUMNS}
    row["삭제일시"] = now_str()
    new_row = pd.DataFrame([row])[TRASH_COLUMNS]
    try:
        trash = normalize_df(conn.read(worksheet=TRASH_WORKSHEET_NAME, ttl=0), TRASH_COLUMNS)
    except Exception:
        try:
            conn.create(worksheet=TRASH_WORKSHEET_NAME, data=new_row)
            return
        except Exception as e:
            raise RuntimeError("휴지통 시트를 읽거나 만들지 못해 삭제를 중단했습니다. (기록은 그대로입니다)") from e
    conn.update(
        worksheet=TRASH_WORKSHEET_NAME,
        data=pd.concat([trash, new_row], ignore_index=True)[TRASH_COLUMNS],
    )


def delete_record(rid: str, expected_min: int) -> None:
    old = fresh_logs_for_write(expected_min)
    matches = old.index[old["id"] == rid]
    if len(matches) != 1:
        raise RuntimeError(f"시트에서 {rid} 기록을 찾지 못했습니다.")
    append_to_trash(get_conn(), old.loc[matches[0]].to_dict())
    new = old.drop(index=matches[0]).reset_index(drop=True)
    commit_logs(old, new, -1)


def merge_records(rows_df: pd.DataFrame, expected_min: int) -> int:
    old = fresh_logs_for_write(expected_min)
    rows_df = rows_df[rows_df["id"] != ""]
    rows = rows_df[~rows_df["id"].isin(old["id"])]
    if rows.empty:
        raise RuntimeError("추가할 새 기록이 없습니다. (이미 있는 ID는 건너뜁니다)")
    new = pd.concat([old, rows], ignore_index=True)
    commit_logs(old, new, len(rows))
    return len(rows)


def restore_from_backup(backup_df: pd.DataFrame, expected_min: int) -> None:
    old = fresh_logs_for_write(0)
    commit_logs(old, backup_df, len(backup_df) - len(old))


def restore_from_trash(trash_idx: int, expected_min: int) -> str:
    conn = get_conn()
    trash = normalize_df(conn.read(worksheet=TRASH_WORKSHEET_NAME, ttl=0), TRASH_COLUMNS)
    row = trash.loc[trash_idx]
    old = fresh_logs_for_write(expected_min)
    rec = {c: row[c] for c in COLUMNS}
    if rec["id"] in set(old["id"]):
        rec["id"] = next_record_id(old)
    new = pd.concat([old, pd.DataFrame([rec])[COLUMNS]], ignore_index=True)
    commit_logs(old, new, 1)
    remaining = trash.drop(index=trash_idx).reset_index(drop=True)
    conn.update(worksheet=TRASH_WORKSHEET_NAME, data=remaining[TRASH_COLUMNS])
    return rec["id"]


# =========================================================
# 입력 폼 상태 관리
# =========================================================
def wkey(prefix: str, col: str) -> str:
    return f"{prefix}__{col}"


def parse_date(s: str) -> date:
    try:
        return pd.to_datetime(s).date()
    except Exception:
        return date.today()


def set_form_state(prefix: str, values: dict = None) -> None:
    """values에 없는 항목은 기본값으로 채웁니다."""
    values = values or {}
    for col in FORM_COLS:
        spec = FIELDS[col]
        kind = spec["kind"]
        raw = values.get(col)
        raw = clean_cell(raw) if raw is not None else None
        if raw is None:
            val = date.today() if kind == "date" else spec["default"]
        elif kind == "date":
            val = parse_date(raw) if raw else date.today()
        elif kind == "pill":
            val = raw or None
        else:
            val = raw
        st.session_state[wkey(prefix, col)] = val


def render_field(prefix: str, col: str) -> str:
    spec = FIELDS[col]
    kind = spec["kind"]
    key = wkey(prefix, col)
    if kind == "text":
        return st.text_input(spec["label"], key=key, placeholder=spec["ph"]).strip()
    if kind == "area":
        return st.text_area(spec["label"], key=key, height=95, placeholder=spec["ph"]).strip()
    if kind == "date":
        return st.date_input(spec["label"], key=key).isoformat()
    if kind == "select":
        opts = list(spec["options"])
        cur = st.session_state.get(key)
        if cur is not None and cur not in opts:
            opts = [cur] + opts
        return st.selectbox(spec["label"], opts, key=key, format_func=lambda x: x or "(미선택)")
    opts = list(spec["options"])
    cur = st.session_state.get(key)
    if cur and cur not in opts:
        opts.append(cur)
    return format_pill_value(render_pill_selector(spec["label"], opts, key=key))


def render_form(prefix: str) -> dict:
    values = {}
    for i, (title, rows) in enumerate(LAYOUT):
        if i:
            st.divider()
        section(title)
        for weights, cols in rows:
            if len(cols) == 1:
                values[cols[0]] = render_field(prefix, cols[0])
            else:
                for container, col in zip(st.columns(weights), cols):
                    with container:
                        values[col] = render_field(prefix, col)
    return values


def summary_df(values: dict) -> pd.DataFrame:
    rows = []
    for _, layout_rows in LAYOUT:
        for _, cols in layout_rows:
            for c in cols:
                rows.append({"항목": label_of(c), "내용": values.get(c) or "-"})
    return pd.DataFrame(rows)


# ---- 화면 이동 / 상태 콜백 ----
def goto(page: str) -> None:
    st.session_state["_goto"] = page


def go_edit(rid: str) -> None:
    st.session_state["edit__select"] = rid
    st.session_state["edit_loaded_id"] = None
    st.session_state["page"] = PAGES[2]


def copy_to_new(row: dict) -> None:
    set_form_state("new", {c: row.get(c, "") for c in SETTING_COLS})
    st.session_state["pending_new"] = None
    st.session_state["page"] = PAGES[1]
    st.toast("카메라 세팅값을 가져왔어요. 제목·날씨 등을 입력해 주세요.", icon="📋")


def reset_new() -> None:
    set_form_state("new")
    st.session_state["pending_new"] = None


def clear_state(key: str) -> None:
    st.session_state[key] = None


def reload_edit() -> None:
    st.session_state["edit_loaded_id"] = None
    st.session_state["pending_edit"] = None


def toggle_detail(rid: str) -> None:
    st.session_state["detail_id"] = None if st.session_state.get("detail_id") == rid else rid


def more_items() -> None:
    st.session_state["list_limit"] = st.session_state.get("list_limit", 20) + 20


def render_card(row: dict) -> None:
    """표 대신 카드 형태 — 가로 스크롤 없이 수치가 모두 보입니다."""
    nums = [
        ("조리개", "가변조리개"),
        ("셔터", "셔터속도"),
        ("ISO", "ISO_최소_최대"),
        ("EV", "노출_EV"),
        ("WB", "화이트밸런스"),
        ("텍스쳐", "텍스쳐_조정"),
        ("노이즈", "노이즈_조정"),
    ]
    chips = "".join(
        f"<span>{lab} <b>{html.escape(row[c])}</b></span>" for lab, c in nums if row[c]
    )
    meta = " · ".join(
        x
        for x in [row["날씨"], row["시간대"], f"⭐ {row['화질_만족도']}" if row["화질_만족도"] else ""]
        if x
    )
    st.markdown(
        f"<div class='c-top'><span>{html.escape(row['촬영일'])}</span><span>{html.escape(meta)}</span></div>"
        f"<div class='c-title'>{html.escape(row['영상제목'] or '(제목 없음)')}</div>"
        f"<div class='chips'>{chips}</div>",
        unsafe_allow_html=True,
    )


def flash(kind: str, msg: str) -> None:
    st.session_state["_flash"] = (kind, msg)


# =========================================================
# 페이지 1. 기록 목록 (첫 화면)
# =========================================================
def render_detail(row: dict) -> None:
    link = row["유튜브_링크"]
    if link.startswith("http"):
        st.markdown(f"[▶ YouTube에서 보기]({link})")
    elif link:
        st.caption(link)
    st.markdown(
        f"**{row['id']}** · 촬영일 {row['촬영일']} · {row['날씨'] or '-'} / {row['시간대'] or '-'}"
        f" · 기온 {row['기온'] or '-'} · 화질 만족도 **{row['화질_만족도'] or '-'}**"
    )
    st.caption(
        f"경로: {row['경로_구간'] or '-'} | 주행 환경: {row['도로_환경'] or '-'} | "
        f"도로 상태: {row['도로_상태'] or '-'} | 창문/선팅: {row['창문_선팅'] or '-'}"
    )
    left, right = st.columns([1, 1])
    with left:
        st.markdown("**📷 카메라 세팅**")
        st.dataframe(
            pd.DataFrame(
                {"항목": [label_of(c) for c in SETTING_COLS], "값": [row[c] or "-" for c in SETTING_COLS]}
            ),
            hide_index=True,
            **STRETCH,
        )
    with right:
        st.markdown("**📝 특이사항**")
        st.write(row["특이사항"] or "(없음)")
        st.markdown("**😕 아쉬웠던 점**")
        st.write(row["아쉬웠던_점"] or "(없음)")
        st.markdown("**🔧 다음에 바꿔볼 설정**")
        st.write(row["다음에_바꿔볼_설정"] or "(없음)")

    b1, b2, _ = st.columns([1, 1, 2])
    b1.button("✏️ 이 기록 수정하기", on_click=go_edit, args=(row["id"],), **STRETCH)
    b2.button(
        "📋 이 세팅으로 새 기록 만들기",
        on_click=copy_to_new,
        args=(row,),
        **STRETCH,
    )


def page_list(logs_df: pd.DataFrame) -> None:
    if logs_df.empty:
        st.info("아직 저장된 기록이 없습니다. [새기록]에서 첫 기록을 남겨보세요.")
        try:
            bk = normalize_df(get_conn().read(worksheet=BACKUP_WORKSHEET_NAME, ttl=0))
        except Exception:
            bk = pd.DataFrame(columns=COLUMNS)
        if not bk.empty:
            st.warning(
                f"⚠️ 백업 시트에 {len(bk)}건의 기록이 남아 있어요. "
                "[백업] 메뉴에서 되돌릴 수 있습니다."
            )
        return

    scores = score_series(logs_df)
    avg = f"{scores.mean():.1f}점" if scores.notna().any() else "-"
    latest = logs_df["촬영일"].max() or "-"
    links = int((logs_df["유튜브_링크"] != "").sum())
    st.markdown(
        f"<div class='chips'><span>📚 누적 <b>{len(logs_df)}건</b></span>"
        f"<span>🗓 최근 <b>{latest}</b></span>"
        f"<span>⭐ 평균 <b>{avg}</b></span>"
        f"<span>▶ 링크 <b>{links}건</b></span></div>",
        unsafe_allow_html=True,
    )

    keyword = st.text_input(
        "검색",
        placeholder="🔍 제목·경로·세팅값 검색 (예: 1/120s, -0.3, 올림픽대로)",
        label_visibility="collapsed",
    )
    active = bool(st.session_state.get("flt_weather") or st.session_state.get("flt_time"))
    with st.expander("⚙️ 필터 · 정렬" + (" (적용 중)" if active else "")):
        weather_filter = st.multiselect(
            "날씨", sorted(w for w in logs_df["날씨"].unique() if w), key="flt_weather"
        )
        time_filter = st.multiselect(
            "시간대", sorted(t for t in logs_df["시간대"].unique() if t), key="flt_time"
        )
        sort_opt = st.selectbox("정렬", ["최신순", "오래된순", "만족도 높은순"], key="flt_sort")

    view = logs_df.copy()
    if weather_filter:
        view = view[view["날씨"].isin(weather_filter)]
    if time_filter:
        view = view[view["시간대"].isin(time_filter)]
    if keyword.strip():
        kw = keyword.strip().lower()
        view = view[view.apply(lambda r: kw in " ".join(r.values.astype(str)).lower(), axis=1)]

    if sort_opt == "최신순":
        view = view.sort_values(["촬영일", "id"], ascending=[False, False])
    elif sort_opt == "오래된순":
        view = view.sort_values(["촬영일", "id"], ascending=[True, True])
    else:
        view = (
            view.assign(_s=score_series(view))
            .sort_values(["_s", "촬영일"], ascending=[False, False], na_position="last")
            .drop(columns="_s")
        )
    view = view.reset_index(drop=True)

    st.caption(f"{len(view)}건 표시 (전체 {len(logs_df)}건)")
    if view.empty:
        st.info("조건에 맞는 기록이 없습니다.")
        return

    limit = st.session_state.get("list_limit", 20)
    open_id = st.session_state.get("detail_id")
    for _, r in view.head(limit).iterrows():
        row = r.to_dict()
        opened = row["id"] == open_id
        with st.container(border=True):
            render_card(row)
            st.button(
                "닫기 ▲" if opened else "상세 보기 ▼",
                key=f"open_{row['id']}",
                on_click=toggle_detail,
                args=(row["id"],),
                **STRETCH,
            )
            if opened:
                st.divider()
                render_detail(row)
    if len(view) > limit:
        st.button(f"더 보기 ({len(view) - limit}건 남음)", on_click=more_items, **STRETCH)


# =========================================================
# 페이지 2. 새 기록 (입력 → 저장 전 확인 → 저장)
# =========================================================
def render_confirm_new(pending: dict, logs_df: pd.DataFrame) -> None:
    section("✅ 저장 전 확인")
    st.info("아래 내용으로 **새 기록이 추가**됩니다. 기존 기록은 절대 바뀌거나 덮어써지지 않아요.")

    c1, c2, c3 = st.columns([2, 1, 1])
    c1.markdown(f"**영상 제목**  \n{pending['영상제목']}")
    c2.markdown(f"**촬영일**  \n{pending['촬영일']}")
    c3.markdown(f"**날씨 / 시간대**  \n{pending['날씨'] or '-'} / {pending['시간대'] or '-'}")

    dup = logs_df[(logs_df["촬영일"] == pending["촬영일"]) & (logs_df["영상제목"] == pending["영상제목"])]
    if not dup.empty:
        st.warning(f"같은 날짜·제목의 기록이 이미 있어요 ({', '.join(dup['id'])}). 그래도 새 기록으로 추가할까요?")

    with st.expander("전체 입력 내용 보기", expanded=True):
        st.dataframe(summary_df(pending), hide_index=True, **STRETCH)

    b1, b2, _ = st.columns([1, 1, 2])
    if b1.button("✅ 맞아요, 저장", type="primary", **STRETCH):
        try:
            with st.spinner("구글 시트에 저장 중..."):
                rid = add_record(pending, expected_min=len(logs_df))
        except Exception as e:
            st.error(f"저장하지 못했습니다: {e}")
            st.caption("입력한 내용은 그대로 남아 있어요. 잠시 후 다시 눌러 주세요.")
        else:
            set_form_state("new")
            st.session_state["pending_new"] = None
            flash("success", f"새 기록이 저장되었습니다. (ID: {rid})")
            goto(PAGES[0])
            st.rerun()
    b2.button("← 돌아가서 수정", on_click=clear_state, args=("pending_new",), **STRETCH)


def page_new(logs_df: pd.DataFrame) -> None:
    pending = st.session_state.get("pending_new")
    if pending:
        render_confirm_new(pending, logs_df)
        return

    st.caption(
        "모든 항목을 입력한 뒤 [저장 전 확인]을 누르세요. 확인 화면에서 한 번 더 점검하고 저장합니다. "
        "작성 중인 내용은 다른 메뉴를 다녀와도 유지됩니다."
    )
    values = render_form("new")

    st.divider()
    b1, b2, _ = st.columns([1, 1, 2])
    if b1.button("📝 저장 전 확인", type="primary", **STRETCH):
        if not values["영상제목"]:
            st.error("영상 제목은 꼭 입력해 주세요.")
        else:
            st.session_state["pending_new"] = values
            st.rerun()
    b2.button("🧹 입력 초기화", on_click=reset_new, **STRETCH)


# =========================================================
# 페이지 3. 수정 / 삭제 (별도 챕터)
# =========================================================
def render_confirm_edit(pend: dict, logs_df: pd.DataFrame) -> None:
    section("✅ 변경 내용 확인")
    st.info(f"**{pend['id']}** 기록에서 아래 항목만 바뀝니다. 나머지 항목은 그대로 유지돼요.")
    st.dataframe(
        pd.DataFrame(
            [
                {"항목": label_of(c), "변경 전": o or "(비어 있음)", "변경 후": n or "(비어 있음)"}
                for c, (o, n) in pend["changes"].items()
            ]
        ),
        hide_index=True,
        **STRETCH,
    )
    b1, b2, _ = st.columns([1, 1, 2])
    if b1.button("✅ 변경 저장", type="primary", **STRETCH):
        try:
            with st.spinner("구글 시트에 저장 중..."):
                update_record(pend["id"], pend["changes"], expected_min=len(logs_df))
        except Exception as e:
            st.error(f"저장하지 못했습니다: {e}")
        else:
            st.session_state["pending_edit"] = None
            st.session_state["edit_loaded_id"] = None
            flash("success", f"{pend['id']} 기록이 수정되었습니다.")
            goto(PAGES[0])
            st.rerun()
    b2.button("← 돌아가서 계속 수정", on_click=clear_state, args=("pending_edit",), **STRETCH)


def page_edit(logs_df: pd.DataFrame) -> None:
    if logs_df.empty:
        st.info("수정하거나 삭제할 기록이 없습니다.")
        return

    ordered = logs_df.sort_values(["촬영일", "id"], ascending=[False, False])
    ids = ordered["id"].tolist()
    labels = {r["id"]: f"{r['id']} | {r['촬영일']} | {r['영상제목']}" for _, r in ordered.iterrows()}

    if st.session_state.get("edit__select") not in ids:
        st.session_state["edit__select"] = ids[0]
    sel = st.selectbox(
        "수정할 기록 선택", ids, key="edit__select", format_func=lambda r: labels.get(r, r)
    )
    orig = ordered[ordered["id"] == sel].iloc[0].to_dict()

    if st.session_state.get("edit_loaded_id") != sel:
        set_form_state("edit", orig)
        st.session_state["edit_loaded_id"] = sel
        st.session_state["pending_edit"] = None

    pend = st.session_state.get("pending_edit")
    if pend and pend["id"] == sel:
        render_confirm_edit(pend, logs_df)
        return

    st.caption("항목을 고친 뒤 [변경 내용 확인]을 누르면 바뀐 부분만 비교해서 보여주고, 확인 후에 저장됩니다.")
    values = render_form("edit")

    st.divider()
    b1, b2, _ = st.columns([1, 1, 2])
    if b1.button("🔍 변경 내용 확인", type="primary", **STRETCH):
        if not values["영상제목"]:
            st.error("영상 제목은 비워둘 수 없어요.")
        else:
            changes = {
                c: (clean_cell(orig.get(c, "")), values[c])
                for c in FORM_COLS
                if clean_cell(orig.get(c, "")) != values[c]
            }
            if not changes:
                st.info("바뀐 내용이 없습니다.")
            else:
                st.session_state["pending_edit"] = {"id": sel, "changes": changes}
                st.rerun()
    b2.button("↩️ 원래 값으로 되돌리기", on_click=reload_edit, **STRETCH)

    with st.expander("🗑️ 이 기록 삭제 (휴지통으로 이동)"):
        st.write(f"**{labels[sel]}**")
        st.caption("삭제해도 [백업]의 휴지통에서 되살릴 수 있어요.")
        agree = st.checkbox("이 기록을 삭제합니다", key=f"del_confirm_{sel}")
        if st.button("🗑️ 삭제 실행", disabled=not agree):
            try:
                with st.spinner("삭제 중..."):
                    delete_record(sel, expected_min=len(logs_df))
            except Exception as e:
                st.error(f"삭제하지 못했습니다: {e}")
            else:
                st.session_state["edit_loaded_id"] = None
                flash("warning", f"{sel} 기록을 휴지통으로 옮겼습니다.")
                goto(PAGES[0])
                st.rerun()


# =========================================================
# 페이지 4. 통계 · 조건별 세팅 찾기
# =========================================================
def page_stats(logs_df: pd.DataFrame) -> None:
    if logs_df.empty:
        st.info("기록이 쌓이면 통계가 표시됩니다.")
        return
    d = logs_df.copy()
    d["점수"] = score_series(d)
    d["월"] = d["촬영일"].str[:7]

    section("📅 월별 촬영 횟수")
    st.bar_chart(d[d["월"] != ""].groupby("월").size())

    c1, c2 = st.columns(2)
    with c1:
        section("☁️ 날씨별 평균 만족도")
        w = d[(d["날씨"] != "") & d["점수"].notna()].groupby("날씨")["점수"].mean()
        if w.empty:
            st.caption("데이터가 부족해요.")
        else:
            st.bar_chart(w)
    with c2:
        section("🕒 시간대별 평균 만족도")
        t = d[(d["시간대"] != "") & d["점수"].notna()].groupby("시간대")["점수"].mean()
        if t.empty:
            st.caption("데이터가 부족해요.")
        else:
            st.bar_chart(t)

    st.divider()
    section("🔎 오늘 조건과 비슷했던 과거 세팅 찾기")
    f1, f2, f3 = st.columns(3)
    with f1:
        w_sel = st.selectbox("날씨", ["전체"] + WEATHER_PILLS, key="finder_weather")
    with f2:
        t_sel = st.selectbox("시간대", ["전체"] + TIME_SLOT_PILLS, key="finder_time")
    with f3:
        env_sel = st.selectbox("주행 환경", ["전체"] + ROAD_ENV_OPTIONS, key="finder_env")
    res = d
    if w_sel != "전체":
        res = res[res["날씨"] == w_sel]
    if t_sel != "전체":
        res = res[res["시간대"] == t_sel]
    if env_sel != "전체":
        res = res[res["도로_환경"] == env_sel]
    res = res.sort_values(["점수", "촬영일"], ascending=[False, False], na_position="last")
    st.caption("만족도가 높았던 순서로 보여드려요.")
    st.dataframe(
        res[["id", "촬영일", "영상제목", "화질_만족도", "셔터속도", "ISO_최소_최대", "노출_EV", "화이트밸런스", "아쉬웠던_점"]],
        hide_index=True,
        **STRETCH,
    )


# =========================================================
# 페이지 5. 백업 / 복원
# =========================================================
def page_backup(logs_df: pd.DataFrame) -> None:
    section("📥 내 데이터 내려받기")
    d1, d2 = st.columns(2)
    with d1:
        st.download_button(
            "📥 CSV 다운로드",
            data=logs_df.to_csv(index=False).encode("utf-8-sig"),
            file_name="driving_camera_logs.csv",
            mime="text/csv",
            disabled=logs_df.empty,
            **STRETCH,
        )
    with d2:
        st.download_button(
            "📥 JSON 다운로드",
            data=json.dumps(logs_df.to_dict(orient="records"), ensure_ascii=False, indent=2).encode("utf-8"),
            file_name="driving_camera_logs.json",
            mime="application/json",
            disabled=logs_df.empty,
            **STRETCH,
        )
    st.caption("가끔 CSV를 내려받아 두면 구글 시트에 문제가 생겨도 안심이에요.")

    st.divider()
    section("📂 CSV 불러오기 (없는 ID만 추가)")
    up = st.file_uploader("앞에서 내려받은 CSV 파일", type="csv")
    if up is not None:
        try:
            imp = normalize_df(pd.read_csv(up, dtype=str, encoding="utf-8-sig"))
            if "id" not in imp.columns or imp.empty:
                raise ValueError("id 열이 있는 CSV가 아니에요.")
            new_rows = imp[(imp["id"] != "") & ~imp["id"].isin(logs_df["id"])]
        except Exception as e:
            st.error(f"파일을 읽지 못했습니다: {e}")
        else:
            st.write(f"파일 {len(imp)}건 중 **새로 추가될 기록: {len(new_rows)}건** (기존 기록은 건드리지 않아요)")
            if len(new_rows) and st.button("➕ 새 기록만 추가", key="import_btn"):
                try:
                    n = merge_records(new_rows, expected_min=len(logs_df))
                except Exception as e:
                    st.error(f"추가하지 못했습니다: {e}")
                else:
                    flash("success", f"CSV에서 {n}건을 추가했습니다.")
                    goto(PAGES[0])
                    st.rerun()

    st.divider()
    section("🛟 백업 시트에서 되돌리기")
    st.caption("저장·수정·삭제할 때마다 '직전 상태'가 logs_backup 시트에 남습니다.")
    try:
        bk = normalize_df(get_conn().read(worksheet=BACKUP_WORKSHEET_NAME, ttl=0))
    except Exception:
        bk = pd.DataFrame(columns=COLUMNS)
    st.write(f"현재 기록 **{len(logs_df)}건** / 백업 시트 **{len(bk)}건**")
    if bk.empty:
        st.caption("복원할 백업이 아직 없어요.")
    else:
        st.warning("복원하면 현재 기록과 백업이 서로 맞바뀝니다. (현재 기록은 백업 시트에 남아요)")
        ok = st.checkbox("백업 상태로 되돌리는 것을 확인했습니다", key="restore_ok")
        if st.button("🛟 백업으로 복원", disabled=not ok):
            try:
                restore_from_backup(bk, expected_min=0)
            except Exception as e:
                st.error(f"복원하지 못했습니다: {e}")
            else:
                flash("success", f"백업 {len(bk)}건으로 복원했습니다.")
                goto(PAGES[0])
                st.rerun()

    st.divider()
    section("🗑️ 휴지통 (삭제한 기록 되살리기)")
    try:
        trash = normalize_df(get_conn().read(worksheet=TRASH_WORKSHEET_NAME, ttl=0), TRASH_COLUMNS)
    except Exception:
        trash = pd.DataFrame(columns=TRASH_COLUMNS)
    if trash.empty:
        st.caption("휴지통이 비어 있어요.")
    else:
        t_labels = {
            i: f"{r['id']} | {r['촬영일']} | {r['영상제목']} (삭제 {r['삭제일시']})" for i, r in trash.iterrows()
        }
        pick = st.selectbox("되살릴 기록", list(t_labels.keys()), format_func=lambda i: t_labels[i])
        if st.button("♻️ 이 기록 복구"):
            try:
                rid = restore_from_trash(pick, expected_min=len(logs_df))
            except Exception as e:
                st.error(f"복구하지 못했습니다: {e}")
            else:
                flash("success", f"기록을 복구했습니다. (ID: {rid})")
                goto(PAGES[0])
                st.rerun()


# =========================================================
# 앱 실행
# =========================================================
require_password()

# 화면 이동 요청 처리 (메뉴 위젯이 만들어지기 전에 반영해야 합니다)
if "_goto" in st.session_state:
    st.session_state["page"] = st.session_state.pop("_goto")
if "page" not in st.session_state:
    st.session_state["page"] = PAGES[0]
if "new_inited" not in st.session_state:
    set_form_state("new")
    st.session_state["new_inited"] = True
    st.session_state["pending_new"] = None
    st.session_state["pending_edit"] = None
    st.session_state["edit_loaded_id"] = None

# 다른 메뉴로 이동해도 작성 중인 입력값이 사라지지 않게 유지
for _k in list(st.session_state.keys()):
    if isinstance(_k, str) and _k.startswith(("new__", "edit__")):
        st.session_state[_k] = st.session_state[_k]


st.markdown("<div class='app-title'>🚘 카메라 세팅 기록지</div>", unsafe_allow_html=True)

try:
    logs_df = load_logs()
except Exception as e:
    st.error(
        "구글 스프레드시트에서 기록을 읽지 못했습니다. "
        "데이터 보호를 위해 이 상태에서는 아무것도 저장하지 않습니다."
    )
    st.exception(e)
    st.caption("`.streamlit/secrets.toml` 설정과 시트 공유 권한을 확인하고, 잠시 후 페이지를 새로고침(F5)해 주세요.")
    with st.expander("처음 사용하는 경우에만: logs 시트 만들기"):
        st.caption("시트에 이미 기록이 있다면 누르지 마세요.")
        if st.button("logs 시트 새로 만들기"):
            try:
                get_conn().create(worksheet=WORKSHEET_NAME, data=pd.DataFrame(columns=COLUMNS))
                st.cache_data.clear()
                st.rerun()
            except Exception as create_err:
                st.error(f"만들지 못했습니다: {create_err}")
    st.stop()

if "_flash" in st.session_state:
    _kind, _msg = st.session_state.pop("_flash")
    getattr(st, _kind)(_msg)

if st.session_state.get("page") not in PAGES:  # 같은 메뉴를 다시 눌러 선택이 풀려도 현재 화면 유지
    st.session_state["page"] = st.session_state.get("_last_page", PAGES[0])
if hasattr(st, "segmented_control"):
    page = st.segmented_control(
        "메뉴", PAGES, key="page", selection_mode="single", label_visibility="collapsed"
    )
else:
    page = st.radio("메뉴", PAGES, key="page", horizontal=True, label_visibility="collapsed")
page = page or st.session_state["page"]
st.session_state["_last_page"] = page

if page == PAGES[0]:
    page_list(logs_df)
elif page == PAGES[1]:
    page_new(logs_df)
elif page == PAGES[2]:
    page_edit(logs_df)
elif page == PAGES[3]:
    page_stats(logs_df)
else:
    page_backup(logs_df)
