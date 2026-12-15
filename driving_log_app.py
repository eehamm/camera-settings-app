import hmac
import json
from datetime import date, datetime

import pandas as pd
import streamlit as st
from streamlit_gsheets import GSheetsConnection

st.set_page_config(
    page_title="주행영상 카메라 세팅 기록장 (Google Sheets)",
    page_icon="🚘",
    layout="wide",
)

WORKSHEET_NAME = "logs"
BACKUP_WORKSHEET_NAME = "logs_backup"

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

ROUTE_PRESETS = [
    "직접 입력",
    "계양IC → 김포아라대교 → 올림픽대로 → 당산역 (왕복)",
    "동서울터미널 → 강변북로 → 경인고속도로 → 인천 계양구",
    "인천국제공항 → 제2경인고속도로 → 청라하늘대교 → 청라",
    "인천 계양구 ↔ 경인아라뱃길 (왕복)",
    "인천 계양 ↔ 경기 여주 (제2경인·성남이천로·광주원주고속도로)",
]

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


def render_pill_selector(
    label: str, options: list[str], key: str, multi: bool = False
):
    """Streamlit 버전에 따라 st.pills 또는 st.segmented_control을 사용합니다."""
    if hasattr(st, "pills"):
        return st.pills(
            label,
            options=options,
            selection_mode="multi" if multi else "single",
            key=key,
        )
    if hasattr(st, "segmented_control"):
        return st.segmented_control(
            label,
            options=options,
            selection_mode="multi" if multi else "single",
            key=key,
        )
    if multi:
        return st.multiselect(label, options=options, key=key)
    return st.radio(label, options=options, horizontal=True, key=key)


def format_pill_value(val) -> str:
    if isinstance(val, list):
        return ", ".join(str(x) for x in val if x)
    return str(val) if val else ""


def require_password() -> None:
    expected_pw = st.secrets.get("app_password", "")
    if not expected_pw:
        return

    if "authenticated" not in st.session_state:
        st.session_state["authenticated"] = False

    if st.session_state["authenticated"]:
        return

    st.title("🔒 주행영상 세팅 기록장 잠금")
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


def init_form_defaults() -> None:
    defaults = {
        "form_video_title": "",
        "form_youtube_url": "",
        "form_road_env": ROAD_ENV_OPTIONS[0],
        "form_route_info": "",
        "form_camera_model": "DJI Osmo Action 6",
        "form_res_fps": "4K 60fps",
        "form_aperture_val": "",
        "form_shutter_speed": "1/120s",
        "form_iso_range": "100-800",
        "form_ev_val": "",
        "form_white_balance": "5200K",
        "form_color_mode": "10-bit H.265 (D-Log M)",
        "form_texture_val": "",
        "form_noise_val": "",
        "form_fov_mode": "Wide (Dewarped)",
        "form_eis_mode": "RockSteady",
        "form_filter_mount": "필터 없음 (전면 30% 틴팅 간섭 방지) / 실내 유리 마운트",
        "form_glare_control": GLARE_OPTIONS[0],
        "form_audio_setup": AUDIO_OPTIONS[0],
        "form_weather_pill": "맑음",
        "form_time_slot_pill": "낮",
        "form_temp": "",
        "form_road_condition": "",
        "form_window_tint": "선팅 30%",
        "form_special_notes": "",
        "form_satisfaction_pill": "4점",
        "form_regrets": "",
        "form_next_changes": "",
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def apply_record_to_form(row: pd.Series) -> None:
    st.session_state["form_camera_model"] = row.get("카메라_모델") or "DJI Osmo Action 6"
    st.session_state["form_res_fps"] = row.get("해상도_프레임") or "4K 60fps"
    st.session_state["form_aperture_val"] = row.get("가변조리개") or ""
    st.session_state["form_shutter_speed"] = row.get("셔터속도") or "1/120s"
    st.session_state["form_iso_range"] = row.get("ISO_최소_최대") or "100-800"
    st.session_state["form_ev_val"] = row.get("노출_EV") or ""
    st.session_state["form_white_balance"] = row.get("화이트밸런스") or "5200K"
    st.session_state["form_color_mode"] = row.get("컬러모드") or "10-bit H.265 (D-Log M)"
    st.session_state["form_texture_val"] = row.get("텍스쳐_조정") or ""
    st.session_state["form_noise_val"] = row.get("노이즈_조정") or ""
    st.session_state["form_fov_mode"] = row.get("화각_FOV") or "Wide (Dewarped)"
    st.session_state["form_eis_mode"] = row.get("손떨림보정") or "RockSteady"
    st.session_state["form_filter_mount"] = (
        row.get("필터_마운트")
        or "필터 없음 (전면 30% 틴팅 간섭 방지) / 실내 유리 마운트"
    )

    glare_val = row.get("반사_대시보드")
    if glare_val in GLARE_OPTIONS:
        st.session_state["form_glare_control"] = glare_val

    audio_val = row.get("오디오_BGM")
    if audio_val in AUDIO_OPTIONS:
        st.session_state["form_audio_setup"] = audio_val

    if row.get("창문_선팅"):
        st.session_state["form_window_tint"] = row.get("창문_선팅")


def get_conn() -> GSheetsConnection:
    return st.connection("gsheets", type=GSheetsConnection)


def normalize_df(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=COLUMNS)
    clean_df = df.copy().astype(str).fillna("")
    for col in COLUMNS:
        if col not in clean_df.columns:
            clean_df[col] = ""
    return clean_df[COLUMNS]


def load_logs() -> pd.DataFrame:
    conn = get_conn()
    try:
        raw_df = conn.read(worksheet=WORKSHEET_NAME, ttl=0)
        return normalize_df(raw_df)
    except Exception:
        empty_df = pd.DataFrame(columns=COLUMNS)
        try:
            conn.create(worksheet=WORKSHEET_NAME, data=empty_df)
        except Exception:
            pass
        return empty_df


def sync_backup_snapshot(conn: GSheetsConnection, prepared: pd.DataFrame) -> None:
    try:
        conn.update(worksheet=BACKUP_WORKSHEET_NAME, data=prepared)
    except Exception:
        try:
            conn.create(worksheet=BACKUP_WORKSHEET_NAME, data=prepared)
        except Exception as backup_err:
            st.toast(f"백업 시트 갱신 중 알림: {backup_err}", icon="⚠️")


def save_logs(df: pd.DataFrame) -> None:
    conn = get_conn()
    prepared = normalize_df(df)
    conn.update(worksheet=WORKSHEET_NAME, data=prepared)
    sync_backup_snapshot(conn, prepared)
    st.cache_data.clear()


def next_record_id(df: pd.DataFrame) -> str:
    if df.empty:
        return "LOG-0001"
    nums = []
    for val in df["id"]:
        try:
            nums.append(int(str(val).split("-")[-1]))
        except ValueError:
            continue
    next_num = (max(nums) + 1) if nums else len(df) + 1
    return f"LOG-{next_num:04d}"


require_password()
init_form_defaults()

st.title("🚘 4K 60fps POV 주행영상 카메라 세팅 기록장")
st.caption(
    f"저장소: Google 스프레드시트 (`{WORKSHEET_NAME}` 및 `{BACKUP_WORKSHEET_NAME}` 자동 백업)"
)

top_c1, top_c2 = st.columns([1, 1])
with top_c1:
    if st.button("🔄 최신 시트 데이터 새로고침", use_container_width=True):
        st.cache_data.clear()
        st.rerun()
with top_c2:
    if st.secrets.get("app_password", "") and st.button(
        "🔒 화면 잠그기", use_container_width=True
    ):
        st.session_state["authenticated"] = False
        st.rerun()

try:
    logs_df = load_logs()
except Exception as e:
    st.error(
        "Google 스프레드시트 연결에 실패했습니다. `.streamlit/secrets.toml` 설정과 시트 공유 권한을 확인해 주세요."
    )
    st.exception(e)
    st.stop()

tab_create, tab_history, tab_manage = st.tabs(
    ["➕ 새 세팅 기록", "📋 기록 조회 및 검색", "✏️ 수정 / 백업"]
)

# ---------------------------------------------------------
# 1. 새 세팅 기록 입력 탭
# ---------------------------------------------------------
with tab_create:
    if not logs_df.empty:
        st.markdown("**⚡ 이전 기록 세팅 원클릭 복사**")
        ordered_df = logs_df.sort_values(by=["촬영일", "id"], ascending=[False, False])
        copy_col1, copy_col2 = st.columns([3, 1])
        with copy_col1:
            copy_id = st.selectbox(
                "복사할 이전 세팅 기록 선택",
                options=ordered_df["id"].tolist(),
                format_func=lambda rid: (
                    f"{rid} | "
                    f"{ordered_df.loc[ordered_df['id'] == rid, '촬영일'].values[0]} | "
                    f"{ordered_df.loc[ordered_df['id'] == rid, '날씨'].values[0]} | "
                    f"{ordered_df.loc[ordered_df['id'] == rid, '영상제목'].values[0]}"
                ),
                key="copy_source_id",
            )
        with copy_col2:
            st.write("")
            if st.button("📋 선택한 기록 세팅 불러오기", use_container_width=True):
                src_row = ordered_df[ordered_df["id"] == copy_id].iloc[0]
                apply_record_to_form(src_row)
                st.toast(f"{copy_id} 세팅값을 불러왔습니다.", icon="📋")
                st.rerun()

    selected_preset = st.selectbox(
        "자주 가는 주행 코스 불러오기 (선택 시 아래 경로란에 자동 반영)",
        options=ROUTE_PRESETS,
    )
    if selected_preset != "직접 입력":
        st.session_state["form_route_info"] = selected_preset

    with st.form("camera_setting_form", clear_on_submit=False):
        st.subheader("1. 영상 및 주행 기본 정보")
        c1, c2, c3 = st.columns([2, 1, 1])
        with c1:
            video_title = st.text_input(
                "영상 제목 (영문/국문) *",
                key="form_video_title",
                placeholder="예: [4K 60fps] Seoul Gangbyeon Expressway POV Drive to Incheon",
            )
        with c2:
            shoot_date = st.date_input("촬영일", value=date.today())
        with c3:
            road_env = st.selectbox(
                "주행 환경",
                ROAD_ENV_OPTIONS,
                key="form_road_env",
            )

        youtube_url = st.text_input(
            "YouTube 동영상 링크",
            key="form_youtube_url",
            placeholder="예: https://youtu.be/... 또는 https://www.youtube.com/watch?v=...",
        )

        route_info = st.text_input(
            "주행 경로 / 상세 구간",
            key="form_route_info",
            placeholder="예: 계양IC → 김포아라대교 → 올림픽대로",
        )

        st.divider()
        st.subheader("2. 오즈모 액션캠 6 세팅값 (실내 전면유리 뷰 기준)")
        s1, s2, s3 = st.columns(3)
        with s1:
            camera_model = st.text_input("카메라 모델", key="form_camera_model")
        with s2:
            res_fps = st.text_input("해상도 / 프레임", key="form_res_fps")
        with s3:
            aperture_val = st.text_input(
                "가변조리개",
                key="form_aperture_val",
                placeholder="예: f/2.0, Auto",
            )

        s4, s5, s6, s7 = st.columns(4)
        with s4:
            shutter_speed = st.text_input(
                "셔터 속도",
                key="form_shutter_speed",
                placeholder="예: 1/120s, 1/240s, Auto",
            )
        with s5:
            iso_range = st.text_input(
                "ISO (고정 또는 최소~최대)",
                key="form_iso_range",
                placeholder="예: 100-800, 100-1600",
            )
        with s6:
            ev_val = st.text_input(
                "EV (노출 보정)",
                key="form_ev_val",
                placeholder="예: -0.3, 0.0, +0.3",
            )
        with s7:
            white_balance = st.text_input(
                "화이트 밸런스 (WB)",
                key="form_white_balance",
                placeholder="예: 5200K, 5600K, Auto",
            )

        s8, s9, s10 = st.columns(3)
        with s8:
            color_mode = st.text_input("컬러 모드 / 비트심도", key="form_color_mode")
        with s9:
            fov_mode = st.text_input("화각 (FOV)", key="form_fov_mode")
        with s10:
            eis_mode = st.text_input("손떨림 보정 (EIS)", key="form_eis_mode")

        st.markdown("**이미지 조정 (텍스쳐 / 노이즈)**")
        img1, img2 = st.columns(2)
        with img1:
            texture_val = st.text_input(
                "텍스쳐 (Texture)",
                key="form_texture_val",
                placeholder="예: 0, -1, +1, Low, Standard",
            )
        with img2:
            noise_val = st.text_input(
                "노이즈 (Noise Reduction)",
                key="form_noise_val",
                placeholder="예: 0, -1, +1, Low, High",
            )

        m1, m2, m3 = st.columns(3)
        with m1:
            filter_mount = st.text_input("필터 / 마운트 조건", key="form_filter_mount")
        with m2:
            glare_control = st.selectbox(
                "대시보드 반사 억제",
                GLARE_OPTIONS,
                key="form_glare_control",
            )
        with m3:
            audio_setup = st.selectbox(
                "오디오 / BGM 방향",
                AUDIO_OPTIONS,
                key="form_audio_setup",
            )

        st.divider()
        st.subheader("3. 그날의 환경")
        weather_sel = render_pill_selector(
            "날씨", WEATHER_PILLS, key="form_weather_pill", multi=False
        )
        time_slot_sel = render_pill_selector(
            "시간대", TIME_SLOT_PILLS, key="form_time_slot_pill", multi=False
        )

        e1, e2, e3 = st.columns(3)
        with e1:
            temp_val = st.text_input(
                "기온", key="form_temp", placeholder="예: 12°C"
            )
        with e2:
            road_condition = st.text_input(
                "도로 상태",
                key="form_road_condition",
                placeholder="마른 노면, 젖음 등",
            )
        with e3:
            window_tint = st.text_input(
                "창문 / 선팅",
                key="form_window_tint",
                placeholder="선팅 30%, 닦음 등",
            )

        special_notes = st.text_area(
            "특이사항",
            key="form_special_notes",
            height=100,
            placeholder="터널 출구 과노출, 빛 반사, 앞차 간격 등 그날 있었던 일",
        )

        st.divider()
        st.subheader("4. 결과 평가")
        satisfaction_sel = render_pill_selector(
            "화질 만족도",
            SATISFACTION_PILLS,
            key="form_satisfaction_pill",
            multi=False,
        )
        regrets = st.text_area(
            "아쉬웠던 점",
            key="form_regrets",
            height=95,
            placeholder="어두움, 흔들림, 눈부심 등",
        )
        next_changes = st.text_area(
            "다음에 바꿔볼 설정",
            key="form_next_changes",
            height=95,
            placeholder="예: EV를 낮춰서 다시 해보기",
        )

        submitted = st.form_submit_button("☁️ 구글 시트에 저장", type="primary")

        if submitted:
            if not video_title.strip():
                st.error("영상 제목은 꼭 입력해 주세요.")
            else:
                new_row = {
                    "id": next_record_id(logs_df),
                    "촬영일": shoot_date.isoformat(),
                    "영상제목": video_title.strip(),
                    "유튜브_링크": youtube_url.strip(),
                    "경로_구간": route_info.strip(),
                    "도로_환경": road_env,
                    "카메라_모델": camera_model.strip(),
                    "해상도_프레임": res_fps.strip(),
                    "가변조리개": aperture_val.strip(),
                    "셔터속도": shutter_speed.strip(),
                    "ISO_최소_최대": iso_range.strip(),
                    "노출_EV": ev_val.strip(),
                    "화이트밸런스": white_balance.strip(),
                    "컬러모드": color_mode.strip(),
                    "텍스쳐_조정": texture_val.strip(),
                    "노이즈_조정": noise_val.strip(),
                    "화각_FOV": fov_mode.strip(),
                    "손떨림보정": eis_mode.strip(),
                    "필터_마운트": filter_mount.strip(),
                    "반사_대시보드": glare_control,
                    "오디오_BGM": audio_setup,
                    "날씨": format_pill_value(weather_sel),
                    "시간대": format_pill_value(time_slot_sel),
                    "기온": temp_val.strip(),
                    "도로_상태": road_condition.strip(),
                    "창문_선팅": window_tint.strip(),
                    "특이사항": special_notes.strip(),
                    "화질_만족도": format_pill_value(satisfaction_sel),
                    "아쉬웠던_점": regrets.strip(),
                    "다음에_바꿔볼_설정": next_changes.strip(),
                    "등록일시": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
                updated_df = pd.concat(
                    [logs_df, pd.DataFrame([new_row])], ignore_index=True
                )
                save_logs(updated_df)
                st.success(
                    f"구글 스프레드시트(`{WORKSHEET_NAME}`, `{BACKUP_WORKSHEET_NAME}`)에 저장되었습니다! (ID: {new_row['id']})"
                )
                st.rerun()

# ---------------------------------------------------------
# 2. 기록 조회 및 검색 탭
# ---------------------------------------------------------
with tab_history:
    st.subheader("저장된 주행 세팅 기록 (현장 세팅 참고)")
    if logs_df.empty:
        st.info("아직 저장된 기록이 없습니다. [새 세팅 기록] 탭에서 첫 기록을 남겨보세요.")
    else:
        f1, f2, f3 = st.columns([2, 1, 1])
        with f1:
            keyword = st.text_input(
                "검색어 (제목, 링크, 경로, 조리개, 셔터속도, EV, 텍스쳐, 노이즈, 특이사항)",
                placeholder="예: f/2.0, 1/120s, -0.3, 흐림, 과노출",
            )
        with f2:
            weather_filter = st.multiselect(
                "날씨 필터",
                options=sorted([w for w in logs_df["날씨"].unique() if w]),
            )
        with f3:
            time_filter = st.multiselect(
                "시간대 필터",
                options=sorted([t for t in logs_df["시간대"].unique() if t]),
            )

        filtered_df = logs_df.copy()
        if weather_filter:
            filtered_df = filtered_df[filtered_df["날씨"].isin(weather_filter)]
        if time_filter:
            filtered_df = filtered_df[filtered_df["시간대"].isin(time_filter)]
        if keyword.strip():
            kw = keyword.strip().lower()
            mask = filtered_df.apply(
                lambda row: kw in " ".join(row.values.astype(str)).lower(), axis=1
            )
            filtered_df = filtered_df[mask]

        filtered_df = filtered_df.sort_values(
            by=["촬영일", "id"], ascending=[False, False]
        )
        st.write(f"총 **{len(filtered_df)}건**의 기록")
        st.dataframe(filtered_df, use_container_width=True, hide_index=True)

        selected_id = st.selectbox(
            "상세 보기할 기록 선택",
            options=filtered_df["id"].tolist() if not filtered_df.empty else [],
            format_func=lambda rid: (
                f"{rid} | "
                f"{filtered_df.loc[filtered_df['id'] == rid, '촬영일'].values[0]} | "
                f"{filtered_df.loc[filtered_df['id'] == rid, '영상제목'].values[0]}"
            ),
        )
        if selected_id:
            row = filtered_df[filtered_df["id"] == selected_id].iloc[0].to_dict()
            with st.expander("선택한 기록 상세 보기", expanded=True):
                st.markdown(f"**영상 제목:** {row['영상제목']}")
                if row["유튜브_링크"]:
                    st.markdown(f"**YouTube 링크:** [{row['유튜브_링크']}]({row['유튜브_링크']})")
                st.markdown(
                    f"**촬영일:** {row['촬영일']} | **날씨:** {row['날씨']} | **시간대:** {row['시간대']} | **기온:** {row['기온']}"
                )
                st.markdown(
                    f"**도로 상태:** {row['도로_상태']} | **창문/선팅:** {row['창문_선팅']} | **도로 환경:** {row['도로_환경']}"
                )
                if row["경로_구간"]:
                    st.markdown(f"**경로/구간:** {row['경로_구간']}")
                st.markdown("**카메라 및 촬영 조건**")
                st.write(
                    {
                        "카메라": row["카메라_모델"],
                        "해상도/프레임": row["해상도_프레임"],
                        "가변조리개": row["가변조리개"],
                        "셔터속도": row["셔터속도"],
                        "ISO": row["ISO_최소_최대"],
                        "EV": row["노출_EV"],
                        "화이트밸런스": row["화이트밸런스"],
                        "컬러모드": row["컬러모드"],
                        "텍스쳐": row["텍스쳐_조정"],
                        "노이즈": row["노이즈_조정"],
                        "화각(FOV)": row["화각_FOV"],
                        "손떨림보정": row["손떨림보정"],
                        "필터/마운트": row["필터_마운트"],
                        "대시보드 반사": row["반사_대시보드"],
                        "오디오/BGM": row["오디오_BGM"],
                    }
                )
                st.markdown("**그날의 특이사항**")
                st.write(row["특이사항"] or "(입력된 특이사항 없음)")
                st.markdown("**결과 평가**")
                st.write(
                    {
                        "화질 만족도": row["화질_만족도"],
                        "아쉬웠던 점": row["아쉬웠던_점"] or "(없음)",
                        "다음에 바꿔볼 설정": row["다음에_바꿔볼_설정"] or "(없음)",
                    }
                )

# ---------------------------------------------------------
# 3. 수정 / 삭제 / 백업 탭
# ---------------------------------------------------------
with tab_manage:
    st.subheader("기록 수정 및 삭제")
    if logs_df.empty:
        st.info("수정하거나 삭제할 기록이 없습니다.")
    else:
        edit_id = st.selectbox(
            "수정/삭제할 기록 ID 선택",
            options=logs_df["id"].tolist(),
            format_func=lambda rid: (
                f"{rid} | "
                f"{logs_df.loc[logs_df['id'] == rid, '촬영일'].values[0]} | "
                f"{logs_df.loc[logs_df['id'] == rid, '영상제목'].values[0]}"
            ),
            key="edit_selector",
        )
        target_idx = logs_df.index[logs_df["id"] == edit_id][0]
        target_row = logs_df.loc[target_idx]

        with st.form("edit_record_form"):
            e_title = st.text_input("영상 제목", value=target_row["영상제목"])
            e_yt = st.text_input("YouTube 동영상 링크", value=target_row["유튜브_링크"])
            ec1, ec2, ec3 = st.columns(3)
            with ec1:
                e_res = st.text_input("해상도 / 프레임", value=target_row["해상도_프레임"])
            with ec2:
                e_aperture = st.text_input("가변조리개", value=target_row["가변조리개"])
            with ec3:
                e_ev = st.text_input("EV (노출 보정)", value=target_row["노출_EV"])

            ec4, ec5, ec6 = st.columns(3)
            with ec4:
                e_shutter = st.text_input("셔터 속도", value=target_row["셔터속도"])
            with ec5:
                e_iso = st.text_input("ISO", value=target_row["ISO_최소_최대"])
            with ec6:
                e_wb = st.text_input("화이트 밸런스", value=target_row["화이트밸런스"])

            ec7, ec8, ec9 = st.columns(3)
            with ec7:
                e_color = st.text_input("컬러 모드", value=target_row["컬러모드"])
            with ec8:
                e_texture = st.text_input("텍스쳐", value=target_row["텍스쳐_조정"])
            with ec9:
                e_noise = st.text_input("노이즈", value=target_row["노이즈_조정"])

            ec10, ec11, ec12 = st.columns(3)
            with ec10:
                e_weather = st.text_input("날씨", value=target_row["날씨"])
            with ec11:
                e_time = st.text_input("시간대", value=target_row["시간대"])
            with ec12:
                e_sat = st.text_input("화질 만족도", value=target_row["화질_만족도"])

            ec13, ec14, ec15 = st.columns(3)
            with ec13:
                e_temp = st.text_input("기온", value=target_row["기온"])
            with ec14:
                e_road_cond = st.text_input("도로 상태", value=target_row["도로_상태"])
            with ec15:
                e_tint = st.text_input("창문 / 선팅", value=target_row["창문_선팅"])

            e_notes = st.text_area("특이사항", value=target_row["특이사항"], height=85)
            e_regrets = st.text_area("아쉬웠던 점", value=target_row["아쉬웠던_점"], height=85)
            e_next = st.text_area(
                "다음에 바꿔볼 설정", value=target_row["다음에_바꿔볼_설정"], height=85
            )

            b1, b2 = st.columns([1, 1])
            with b1:
                update_btn = st.form_submit_button("✏️ 변경 내용 저장", type="primary")
            with b2:
                delete_btn = st.form_submit_button("🗑️ 이 기록 삭제")

            if update_btn:
                logs_df.loc[target_idx, "영상제목"] = e_title.strip()
                logs_df.loc[target_idx, "유튜브_링크"] = e_yt.strip()
                logs_df.loc[target_idx, "해상도_프레임"] = e_res.strip()
                logs_df.loc[target_idx, "가변조리개"] = e_aperture.strip()
                logs_df.loc[target_idx, "셔터속도"] = e_shutter.strip()
                logs_df.loc[target_idx, "ISO_최소_최대"] = e_iso.strip()
                logs_df.loc[target_idx, "노출_EV"] = e_ev.strip()
                logs_df.loc[target_idx, "화이트밸런스"] = e_wb.strip()
                logs_df.loc[target_idx, "컬러모드"] = e_color.strip()
                logs_df.loc[target_idx, "텍스쳐_조정"] = e_texture.strip()
                logs_df.loc[target_idx, "노이즈_조정"] = e_noise.strip()
                logs_df.loc[target_idx, "날씨"] = e_weather.strip()
                logs_df.loc[target_idx, "시간대"] = e_time.strip()
                logs_df.loc[target_idx, "기온"] = e_temp.strip()
                logs_df.loc[target_idx, "도로_상태"] = e_road_cond.strip()
                logs_df.loc[target_idx, "창문_선팅"] = e_tint.strip()
                logs_df.loc[target_idx, "화질_만족도"] = e_sat.strip()
                logs_df.loc[target_idx, "특이사항"] = e_notes.strip()
                logs_df.loc[target_idx, "아쉬웠던_점"] = e_regrets.strip()
                logs_df.loc[target_idx, "다음에_바꿔볼_설정"] = e_next.strip()
                save_logs(logs_df)
                st.success(f"{edit_id} 기록이 구글 시트에 수정되었습니다.")
                st.rerun()

            if delete_btn:
                logs_df = logs_df.drop(index=target_idx).reset_index(drop=True)
                save_logs(logs_df)
                st.warning(f"{edit_id} 기록이 삭제되었습니다.")
                st.rerun()

    st.divider()
    st.subheader("데이터 백업 (CSV / JSON 다운로드)")
    d1, d2 = st.columns(2)
    with d1:
        st.download_button(
            label="📥 CSV 파일 다운로드",
            data=logs_df.to_csv(index=False, encoding="utf-8-sig").encode("utf-8-sig"),
            file_name="driving_camera_logs.csv",
            mime="text/csv",
            disabled=logs_df.empty,
        )
    with d2:
        st.download_button(
            label="📥 JSON 파일 다운로드",
            data=json.dumps(
                logs_df.to_dict(orient="records"), ensure_ascii=False, indent=2
            ).encode("utf-8"),
            file_name="driving_camera_logs.json",
            mime="application/json",
            disabled=logs_df.empty,
        )
